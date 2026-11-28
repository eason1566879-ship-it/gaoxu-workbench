import json
import tempfile
import unittest
from pathlib import Path
from core import Store
from domain import Conflict, ValidationError


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=Store(Path(self.tmp.name)/'db',seed=False)
        self.p=self.s.create_project('甲项目');self.q=self.s.create_project('乙项目')
        self.c=self.s.create_creator(self.p['id'],'甲达人');self.d=self.s.create_creator(self.p['id'],'乙达人')
        self.e=self.s.create_creator(self.q['id'],'其他达人')
        self.a=self.s.create_script(self.p['id'],self.c['id'],'甲稿','原文')
        self.b=self.s.create_script(self.p['id'],self.d['id'],'乙稿','新稿')
        self.other=self.s.create_script(self.q['id'],self.e['id'],'其他项目稿','新稿')

    def tearDown(self):self.tmp.cleanup()

    def candidate(self,text='这个客户避免焦虑开场',scope='project'):
        run=self.s.create_run(self.a['id'],'review','mock',instruction=text,dialogue=True)
        self.s.finish_run(run['id'])
        job=self.s.create_learning_job('run',run['id'])
        self.s.claim_learning_job(job['id'])
        self.s.finish_learning_job(job['id'],[dict(title='开头偏好',content=text,quote=text,scope=scope)])
        return self.s.learning_state(self.a['id'])['candidates'][-1]

    def test_unconfirmed_ignored_and_wrong_scope_never_reach_review(self):
        candidate=self.candidate()
        self.assertEqual(self.s.snapshot(self.a['id'],[])['memory_catalog'],[])
        memory=self.s.confirm_candidate(candidate['id'],{})
        self.assertEqual([m['id'] for m in self.s.snapshot(self.b['id'],[])['memory_catalog']],[memory['id']])
        self.assertEqual(self.s.snapshot(self.other['id'],[])['memory_catalog'],[])
        ignored=self.candidate('我不喜欢硬推销','personal')
        self.s.dismiss_candidate(ignored['id'])
        self.assertEqual(len(self.s.snapshot(self.a['id'],[])['memory_catalog']),1)

    def test_personal_and_creator_scope_and_idempotent_confirmation(self):
        candidate=self.candidate('我的审稿意见先说重要的问题','personal')
        m=self.s.confirm_candidate(candidate['id'],{})
        self.assertEqual(self.s.confirm_candidate(candidate['id'],{})['id'],m['id'])
        self.assertEqual(len(self.s.snapshot(self.other['id'],[])['memory_catalog']),1)
        creator=self.candidate('这位达人习惯短句','creator')
        self.s.confirm_candidate(creator['id'],{})
        self.assertEqual(len(self.s.snapshot(self.a['id'],[])['memory_catalog']),2)
        self.assertEqual(len(self.s.snapshot(self.b['id'],[])['memory_catalog']),1)

    def test_widened_scope_shares_only_the_new_version_and_can_be_narrowed(self):
        candidate=self.candidate('仅此项目使用内部代号 PINE47')
        m=self.s.confirm_candidate(candidate['id'],{})
        # An existing installation had no version-level scope.
        with self.s.db(True) as c:
            v=self.s.one(c,'learned_memory_versions',m['version_id']);payload=json.loads(v['payload'])
            for k in ('scope','project_id','creator_id','content_form_id'):payload.pop(k,None)
            c.execute('DROP TRIGGER immutable_learned_memory_versions_UPDATE')
            c.execute('UPDATE learned_memory_versions SET payload=? WHERE id=?',(json.dumps(payload),v['id']))
        self.s=Store(self.s.path,seed=False)
        shared=self.s.update_memory(m['id'],dict(script_id=self.a['id'],base_version_id=m['version_id'],scope='personal',content='避免营销式结尾'))
        foreign=self.s.memory(m['id'],self.other['id'])
        self.assertEqual([v['number'] for v in foreign['versions']],[2])
        self.assertNotIn('PINE47',json.dumps(foreign,ensure_ascii=False))
        self.assertEqual(self.s.snapshot(self.other['id'])['memory_catalog'][0]['source'],{})
        with self.assertRaises(ValidationError):
            self.s.update_memory(m['id'],dict(script_id=self.other['id'],base_version_id=shared['version_id'],scope='project'))
        self.s.update_memory(m['id'],dict(script_id=self.a['id'],base_version_id=shared['version_id'],scope='project'))
        self.assertEqual(self.s.snapshot(self.other['id'])['memory_catalog'],[])
        self.assertEqual(len(self.s.memory(m['id'],self.a['id'])['versions']),3)

    def test_foreign_rule_retains_only_confirmed_text_including_old_runs_and_disabled_history(self):
        marker='MINT-EVIDENCE-701'
        v=self.s.save_version(self.a['id'],marker,'开场简短，内部原句 '+marker,self.a['current_version_id'])
        job=self.s.create_learning_job('version',v['id'])
        self.s.finish_learning_job(job['id'],[dict(title='开场',content='开场简短',quote='开场简短',scope='personal')])
        memory=self.s.confirm_candidate(self.s.learning_state(self.a['id'])['candidates'][0]['id'],{})
        self.assertIn(marker,json.dumps(self.s.memory(memory['id'],self.a['id']),ensure_ascii=False))
        run=self.s.create_run(self.other['id'],'review','mock')
        with self.s.db(True) as c:
            # Simulate a frozen snapshot from the earlier release.
            raw=self.s._memories(c)[0]
            snap=dict(run['snapshot'],memory_catalog=[raw])
            c.execute('UPDATE runs SET snapshot=? WHERE id=?',(json.dumps(snap),run['id']))
        self.s.add_step(run['id'],'审稿经验检索',json.dumps(dict(method='历史检索',memories=[raw])))
        self.s.finish_run(run['id'])
        self.s.update_memory(memory['id'],dict(base_version_id=memory['version_id'],enabled=False))
        self.assertEqual(self.s.run(run['id'])['snapshot']['memory_catalog'][0]['content'],'开场简短')
        for view in [self.s.script(self.other['id']),self.s.learning_state(self.other['id']),self.s.memory(memory['id'],self.other['id'])]:
            self.assertNotIn(marker,json.dumps(view,ensure_ascii=False))
            self.assertNotIn(self.a['id'],json.dumps(view,ensure_ascii=False))

    def test_purge_only_one_origin_revision_and_its_old_selection(self):
        def revise(script,rule,previous=None):
            run=self.s.create_run(script['id'],'review','mock',instruction=rule,dialogue=True)
            self.s.finish_run(run['id']);job=self.s.create_learning_job('run',run['id'])
            self.s.finish_learning_job(job['id'],[dict(title=rule,content=rule,quote=rule,scope='personal')])
            candidate=self.s.learning_state(script['id'])['candidates'][0]
            args=dict(replace_id=previous['id'],base_version_id=previous['version_id']) if previous else {}
            return self.s.confirm_candidate(candidate['id'],args)
        origin=revise(self.other,'首版经验')
        removed=revise(self.a,'中间修订-DELETE-813',origin)
        survivor=revise(self.other,'最终经验',removed)
        consumer=self.s.create_run(self.b['id'],'review','mock')
        self.s.add_step(consumer['id'],'审稿经验检索',json.dumps(dict(memories=[removed,survivor])))
        self.s.finish_run(consumer['id'])
        self.s.set_script_lifecycle(self.a['id'],'delete',self.a['current_version_id'],0)
        history=self.s.memory(origin['id'],self.other['id'])
        self.assertEqual([v['number'] for v in history['versions']],[1,3])
        self.assertEqual(history['current_version_id'],survivor['version_id'])
        self.assertEqual(self.s.snapshot(self.other['id'])['memory_catalog'][0]['version_id'],survivor['version_id'])
        self.assertNotIn('DELETE-813',json.dumps(self.s.script(self.other['id']),ensure_ascii=False))
        with self.s.db() as c:
            step=json.loads(c.execute("SELECT content FROM run_steps WHERE run_id=? AND stage='审稿经验检索'",(consumer['id'],)).fetchone()[0])
        self.assertEqual([m['version_id'] for m in step['memories']],[survivor['version_id']])

    def test_upgrade_keeps_independent_replies_and_excludes_legacy_evidence_from_replay_and_exports(self):
        from learning_history import PRIVATE_REPLY_NOTICE
        store=self.s;sid=self.other['id'];marker='COPIED-ORCHID-318'
        memory=store.confirm_candidate(self.candidate('开场用短句，内部编号 '+marker,'personal')['id'],dict(content='开场用短句'))
        def answer(instruction,response,dialogue=True):
            run=store.create_run(sid,'review','local',instruction=instruction,dialogue=dialogue)
            store.add_step(run['id'],'审核对话',response);store.finish_run(run['id'])
            return run
        answer('B 最早的问题','独立回复一')
        bad=answer('审稿',marker)
        store.add_step(bad['id'],'审稿经验检索',json.dumps(dict(memories=[memory])))
        dependent=answer('基于上轮',marker+' 二次转述')
        # Simulate a legacy full history as well as a later compact history window.
        with store.db(True) as c:
            snap=dict(dependent['snapshot']);snap.pop('history_window',None)
            c.execute('UPDATE runs SET snapshot=? WHERE id=?',(json.dumps(snap),dependent['id']))
            c.execute('DELETE FROM learning_migrations')
        dependent2=answer('继续',marker+' 三次转述')
        independent=answer('单独审核','独立回复二',False)
        for _ in range(2):
            store=Store(self.s.path,seed=False)
            for run in (bad,dependent,dependent2):
                full=store.run(run['id'])
                self.assertTrue(full['snapshot']['context_erased'])
                self.assertIn(PRIVATE_REPLY_NOTICE,[s['content'] for s in full['steps']])
            self.assertNotIn('context_erased',store.run(independent['id'])['snapshot'])
            for view in (store.script(sid),store.script(sid,compact=True)):
                rendered=json.dumps(view,ensure_ascii=False)
                self.assertNotIn(marker,rendered)
                self.assertIn('独立回复一',rendered);self.assertIn('独立回复二',rendered)
        new=store.create_run(sid,'review','local',instruction='新问题',dialogue=True)
        self.assertEqual([t['assistant'] for t in new['snapshot']['conversation']],['独立回复一','独立回复二'])
        self.assertNotIn(marker,json.dumps(store.run(new['id']),ensure_ascii=False))

    def test_edits_disable_and_replace_preserve_historical_context(self):
        m=self.s.confirm_candidate(self.candidate()['id'],{})
        old=self.s.create_run(self.a['id'],'review','mock')
        self.s.finish_run(old['id'])
        updated=self.s.update_memory(m['id'],dict(base_version_id=m['version_id'],content='优先真实场景',enabled=False))
        self.assertEqual(self.s.snapshot(self.a['id'],[])['memory_catalog'],[])
        self.assertEqual(self.s.run(old['id'])['snapshot']['memory_catalog'][0]['content'],'这个客户避免焦虑开场')
        with self.assertRaises(Conflict):self.s.update_memory(m['id'],dict(base_version_id=m['version_id'],content='stale'))
        c=self.candidate('新的约定是允许情绪化开场')
        replacement=self.s.confirm_candidate(c['id'],dict(replace_id=m['id'],base_version_id=updated['version_id']))
        self.assertEqual(replacement['id'],m['id'])
        self.assertTrue(replacement['enabled'])
        self.assertEqual(len(self.s.memory(m['id'])['versions']),3)

    def test_atomic_validation_dedupe_and_scope_replacement(self):
        c=self.candidate();m=self.s.confirm_candidate(c['id'],{})
        run=self.s.create_run(self.a['id'],'review','mock',instruction='真实人工原话',dialogue=True)
        self.s.finish_run(run['id']);j=self.s.create_learning_job('run',run['id']);self.s.claim_learning_job(j['id'])
        with self.assertRaises(ValidationError):self.s.finish_learning_job(j['id'],[dict(title='伪造',content='假的',scope='project',quote='稿件里的话')])
        self.assertEqual(len(self.s.learning_state(self.a['id'])['candidates']),0)
        personal=self.candidate('我喜欢直说','personal')
        with self.assertRaises(ValidationError):self.s.confirm_candidate(personal['id'],dict(replace_id=m['id'],base_version_id=m['version_id']))
        self.candidate()  # Repeated human instruction must not create another pending copy.
        self.assertEqual(len(self.s.learning_state(self.a['id'])['candidates']),1)

    def test_version_evidence_is_bound_and_recovery_is_explicit(self):
        v=self.s.save_version(self.a['id'],'去掉焦虑开场','客户以后都不希望制造焦虑',self.a['current_version_id'])
        j=self.s.create_learning_job('version',v['id'])
        self.assertEqual(j['evidence']['human_text'],'客户以后都不希望制造焦虑')
        self.assertIn('去掉焦虑',j['evidence']['changes'])
        self.assertEqual(self.s.create_learning_job('version',v['id'])['id'],j['id'])
        self.s.claim_learning_job(j['id']);self.s.recover_learning_jobs()
        self.assertEqual(self.s.learning_job(j['id'])['status'],'failed')
        self.assertTrue(self.s.retry_learning_job(j['id']))
        self.assertFalse(self.s.retry_learning_job(j['id']))

    def test_stale_confirmation_with_different_content_or_scope_conflicts(self):
        c=self.candidate();self.s.confirm_candidate(c['id'],{})
        with self.assertRaises(Conflict):self.s.confirm_candidate(c['id'],{'content':'第二窗口新写的规则'})
        with self.assertRaises(Conflict):self.s.confirm_candidate(c['id'],{'scope':'personal'})

    def test_dedupe_uses_confirmed_scope_instead_of_original_proposal(self):
        text='这个客户避免焦虑开场'
        c=self.candidate(text);self.s.confirm_candidate(c['id'],{'scope':'creator'})
        run=self.s.create_run(self.b['id'],'review','mock',instruction=text,dialogue=True);self.s.finish_run(run['id'])
        job=self.s.create_learning_job('run',run['id']);self.s.claim_learning_job(job['id'])
        self.s.finish_learning_job(job['id'],[dict(title='开头偏好',content=text,scope='project',quote=text)])
        self.assertEqual(len(self.s.learning_state(self.b['id'])['candidates']),1)


if __name__=='__main__':unittest.main()
