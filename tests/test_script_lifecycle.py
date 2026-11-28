import tempfile
import unittest
import json
import hashlib
import sqlite3
from unittest.mock import patch
from pathlib import Path
from core import Store
from domain import Conflict,ValidationError


class ScriptLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'data.db';self.s=Store(self.path,seed=False)
        self.p=self.s.create_project('Project');self.c=self.s.create_creator(self.p['id'],'Creator')
        self.script=self.s.create_script(self.p['id'],self.c['id'],'Title','Body')

    def change(self,action,revision=None,version=None):
        d=self.s.script(self.script['id'])
        return self.s.set_script_lifecycle(d['id'],action,version or d['current_version_id'],d['lifecycle_revision'] if revision is None else revision)

    def test_finalize_reopen_preserves_version_and_records_human_decision(self):
        final=self.change('finish');self.assertEqual(final['status'],'approved');self.assertTrue(final['archived_at'])
        d=self.s.script(self.script['id']);self.assertEqual(len(d['versions']),1)
        self.assertEqual(d['finalized_version_id'],d['current_version_id'])
        self.assertEqual(d['review_workflow']['queue']['code'],'approved')
        self.assertEqual(self.change('reopen')['status'],'draft')
        self.assertFalse(self.s.script(d['id'])['archived_at'])
        self.assertTrue(any(e['action']=='内部归档' for e in self.s.script(d['id'])['events']))
        self.assertEqual(self.s.state()['scripts'][0]['customer_approval_versions'], {})

    def test_delete_really_removes_rows_and_does_not_offer_restore(self):
        self.change('finish');result=self.change('delete')
        self.assertTrue(result['deleted']);self.assertTrue(result['space_reclaimed'])
        state=self.s.state();self.assertEqual(state['scripts'],[])
        self.assertNotIn('deleted_scripts',state)
        with self.assertRaises(ValidationError):self.s.script(self.script['id'])
        with self.s.db() as c:
            for table in ('scripts','versions','version_packages','events','script_lifecycle'):
                self.assertEqual(c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0 if table!='events' else 2)
            self.assertEqual(c.execute('PRAGMA freelist_count').fetchone()[0],0)
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())

    def test_worklist_uses_current_feedback_status_and_actual_approval_version(self):
        sid, v1 = self.script['id'], self.script['current_version_id']
        first = self.s.new_round(sid, 'script', source_version_id=v1)
        item = self.s.add_feedback(first['id'], {'text':'调整开场'})
        v2 = self.s.save_version(sid, 'Another draft', 'Edit', v1)['id']
        second = self.s.new_round(sid, 'script', source_version_id=v2, first_feedback={'text':'调整结尾'})
        self.s.set_feedback_status(item['id'], 'done', item['revision_id'])
        self.s.confirm_delivery(sid, 'script', v1, 'test fixture', base_version_id=v2)
        summary = self.s.state()['scripts'][0]
        self.assertEqual(summary['pending_rounds'], [dict(id=second['id'],number=2,pending=1)])
        self.assertEqual(summary['customer_approval_versions'], {'script':1})

    def test_stale_lifecycle_or_content_cannot_apply(self):
        self.change('finish')
        with self.assertRaises(Conflict):self.change('delete',revision=0)
        self.change('reopen')
        old=self.script['current_version_id']
        self.s.save_version(self.script['id'],'New body','Edit',old)
        with self.assertRaises(Conflict):self.change('finish',version=old)

    def test_active_review_blocks_archive_delete_and_finalize(self):
        self.s.create_run(self.script['id'],'review','test')
        for action in ('finish','delete'):
            with self.subTest(action=action),self.assertRaises(Conflict):self.change(action)

    def test_archived_manuscripts_reject_new_runs_and_versions(self):
        self.change('finish')
        with self.assertRaises(Conflict):self.s.create_run(self.script['id'],'review','test')
        with self.assertRaises(Conflict):self.s.save_version(self.script['id'],'Oops','Edit',self.script['current_version_id'])
        self.assertEqual(len(self.s.script(self.script['id'])['versions']),1)

    def test_legacy_finalized_manuscript_is_readonly_until_reopened(self):
        self.s.set_status(self.script['id'],'approved',self.script['current_version_id'])
        with self.assertRaises(Conflict):self.s.create_run(self.script['id'],'review','test')
        with self.assertRaises(Conflict):self.s.save_version(self.script['id'],'Oops','Edit',self.script['current_version_id'])
        self.change('reopen')
        self.s.save_version(self.script['id'],'New body','Edit',self.script['current_version_id'])

    def test_other_script_unaffected(self):
        other=self.s.create_script(self.p['id'],self.c['id'],'Other','Body')
        self.change('delete')
        self.assertEqual([s['id'] for s in self.s.state()['scripts']],[other['id']])

    def test_archive_rejects_feedback_and_remote_results_in_the_write_transaction(self):
        s = self.s
        sid, base = self.script['id'], self.script['current_version_id']
        r = s.new_round(sid, 'script', base)
        item = s.add_feedback(r['id'], dict(text='原反馈'))
        evidence = s.add_evidence(r['id'], 'note.txt', b'evidence', 'text/plain')
        source = s.add_source(sid, 'https://test.feishu.cn/docx/test', 'ours', 'user')
        package = dict(body='新稿', source=dict(kind='paste'))
        read = s.capture_review_read(sid, package, base)
        self.change('finish')
        writes = [
            lambda: s.add_feedback(r['id'], dict(text='新反馈')),
            lambda: s.edit_feedback(item['id'], item['revision_id'], dict(text='改')),
            lambda: s.set_feedback_status(item['id'], 'done', item['revision_id']),
            lambda: s.add_evidence(r['id'], 'late.txt', b'late', 'text/plain'),
            lambda: s.add_feedback_proposals(r['id'], evidence['id'], [dict(text='迟到的模型回复')]),
            lambda: s.sync_feedback(source['id'], r['id'], []),
            lambda: s.sync_failure(source['id'], '迟到的失败'),
            lambda: s.capture_review_read(sid, package, base),
            lambda: s.adopt_review_read(sid, read['id'], base),
            lambda: s.record_review_read_failure(sid, base, source, 'user', '失败'),
            lambda: s.seal_round(r['id'], 2),
            lambda: s.confirm_delivery(sid, 'final', base, '确认'),
        ]
        for operation in writes:
            with self.subTest(line=operation.__code__.co_firstlineno):
                with self.assertRaises(Conflict):
                    operation()
        delivery = s.delivery(sid)
        self.assertEqual(delivery['sources'][0]['status'], 'unverified')
        self.assertEqual(delivery['rounds'][0]['items'][0]['status'], 'pending')
        self.assertEqual(len(delivery['rounds'][0]['evidence']), 1)
        self.assertEqual(len(s.review_workflow(sid)['reads']), 1)

    def test_purge_removes_derived_memory_sdk_cache_and_unshared_files(self):
        sid=self.script['id'];owned=self.s.save_review_file('owned.txt',b'x'*500000)
        shared=self.s.save_review_file('shared.txt',b'shared content')
        for fid in (owned,shared):
            d=self.s.script(sid)
            self.s.save_package(sid,dict(body='Body',source=dict(kind='file',file_id=fid,name='source.txt')),'Imported',d['current_version_id'])
        other=self.s.create_script(self.p['id'],self.c['id'],'Other','Other',package=dict(body='Other',source=dict(kind='file',file_id=shared,name='shared.txt')))
        rule='记住，以后这个项目保留达人口吻'
        run=self.s.create_run(sid,'review','test',instruction=rule,dialogue=True)
        self.s.add_step(run['id'],'审核对话','Review evidence');self.s.finish_run(run['id'])
        job=self.s.create_learning_job('run',run['id']);self.s.claim_learning_job(job['id']);self.s.save_explicit_memory(job['id'])
        case=self.s.save_case(None,dict(project_id=self.p['id'],title='Derived case',original='Body',reason='Reason',evidence='Run '+run['id'],confirmed=True))
        ref=self.s.save_style_reference(None,dict(project_id=self.p['id'],scope='creator',creator_id=self.c['id'],title='Reference',guidance='Tone',source_script_id=sid,source_version_id=self.s.script(sid)['current_version_id']))
        rd=self.s.new_round(sid,'script');self.s.add_feedback(rd['id'],dict(text='Feedback'))
        self.s.add_evidence(rd['id'],'evidence.txt',b'Feedback evidence','text/plain')
        raw=json.dumps([self.p['id'],sid,None,None],ensure_ascii=False,separators=(',',':'))
        session='review:'+hashlib.sha256(raw.encode()).hexdigest()
        with self.s.db(True) as c:
            c.execute('CREATE TABLE agent_sessions(session_id TEXT PRIMARY KEY)')
            c.execute('CREATE TABLE agent_messages(id INTEGER PRIMARY KEY,session_id TEXT REFERENCES agent_sessions(session_id),message_data TEXT)')
            c.execute('CREATE TABLE agent_history_summaries(session_id TEXT,summary TEXT)')
            c.execute('INSERT INTO agent_sessions VALUES (?)',(session,));c.execute('INSERT INTO agent_messages VALUES (1,?,?)',(session,'target memory'))
            c.execute('INSERT INTO agent_history_summaries VALUES (?,?)',(session,'target summary'))
            # Legacy stores can contain an upload that was never committed to a version.
            c.execute("INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      ('orphan',sid,self.p['id'],'image','picture.png','image/png',b'pixels',None,'{}','legacy','2026-01-01'))
        self.change('delete')
        self.assertEqual(self.s.snapshot(other['id'])['memory_catalog'],[])
        self.assertEqual(self.s.cases(),[]);self.assertEqual(self.s.style_references(),[])
        with self.s.db() as c:
            for table in ('runs','run_steps','learning_jobs','memory_candidates','learned_memories','learned_memory_versions','explicit_memory_receipts','assets','feedback_rounds','feedback_items','feedback_revisions','feedback_evidence','agent_sessions','agent_messages','agent_history_summaries'):
                self.assertEqual(c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0,table)
            self.assertEqual([r[0] for r in c.execute('SELECT id FROM review_files')],[shared])
            self.assertEqual(c.execute('PRAGMA freelist_count').fetchone()[0],0)
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
            with self.assertRaises(sqlite3.IntegrityError):c.execute('DELETE FROM versions WHERE script_id=?',(other['id'],))
        self.assertEqual(self.s.script(other['id'])['versions'][0]['content'],'Other')

    def test_purge_failure_rolls_back_data_and_immutability_guards(self):
        with self.s.db(True) as c:c.execute("CREATE TRIGGER fail_purge AFTER DELETE ON versions BEGIN SELECT RAISE(ABORT,'test rollback'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.change('delete')
        self.assertEqual(self.s.script(self.script['id'])['versions'][0]['content'],'Body')
        with self.s.db() as c:
            self.assertIsNotNone(c.execute("SELECT 1 FROM sqlite_master WHERE name='immutable_versions_DELETE'").fetchone())
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())

    def test_purge_scrubs_retrieved_case_and_style_copies_from_other_export(self):
        s=self.s;sid=self.script['id'];marker='BORON-REFERENCE-902'
        source=s.create_run(sid,'review','local');s.add_step(source['id'],'审核报告',marker);s.finish_run(source['id'])
        case=s.save_case(None,dict(project_id=self.p['id'],title='旧例',original=marker,reason='核对',evidence=source['id'],confirmed=True))
        style=s.save_style_reference(None,dict(project_id=self.p['id'],scope='creator',creator_id=self.c['id'],title='参照',
                guidance=marker,source_script_id=sid,source_version_id=self.script['current_version_id']))
        other=s.create_script(self.p['id'],self.c['id'],'B','独立稿');r=s.create_run(other['id'],'review','local')
        s.add_step(r['id'],'项目案例检索',json.dumps(dict(cases=[case])))
        s.add_step(r['id'],'风格参考',json.dumps([style]))
        s.add_step(r['id'],'审核报告','保留的业务回答');s.finish_run(r['id'])
        self.change('delete')
        view=s.script(other['id']);self.assertNotIn(marker,json.dumps(view,ensure_ascii=False))
        steps={x['stage']:x['content'] for x in view['runs'][0]['steps']}
        self.assertEqual(json.loads(steps['项目案例检索'])['cases'],[])
        self.assertEqual(json.loads(steps['风格参考']),[])
        self.assertEqual(steps['审核报告'],'保留的业务回答')

    def test_deleted_memory_is_not_replayed_from_another_scripts_history(self):
        run=self.s.create_run(self.script['id'],'review','test',instruction='记住，以后这个项目保留达人口吻',dialogue=True)
        self.s.finish_run(run['id'])
        job=self.s.create_learning_job('run',run['id']);self.s.claim_learning_job(job['id']);self.s.save_explicit_memory(job['id'])
        other=self.s.create_script(self.p['id'],self.c['id'],'Other','Independent body')
        contaminated=self.s.create_run(other['id'],'review','test',instruction='Review',dialogue=True)
        self.assertTrue(contaminated['snapshot']['memory_catalog'])
        self.s.add_step(contaminated['id'],'审核对话','Old advice using removed memory');self.s.finish_run(contaminated['id'])
        self.change('delete')
        clean=self.s.create_run(other['id'],'review','test',instruction='Review again',dialogue=True)
        self.assertEqual(clean['snapshot']['conversation'],[])
        self.assertEqual(clean['snapshot']['memory_catalog'],[])
        self.assertEqual(self.s.script(other['id'])['versions'][0]['content'],'Independent body')
        old=self.s.run(contaminated['id'])
        self.assertEqual(old['snapshot']['memory_catalog'],[])
        self.assertTrue(old['snapshot']['context_erased'])
        summary=next(r for r in self.s.script(other['id'],compact=True)['runs'] if r['id']==contaminated['id'])
        self.assertTrue(summary['snapshot']['context_erased'])
        with self.assertRaises(Conflict):
            self.s.confirm_review_opinion(other['id'],other['current_version_id'],contaminated['id'],'过期回答')
        from review_handoff import prepare_feedback
        self.s.add_step(clean['id'],'审核对话','Clean fresh feedback');self.s.finish_run(clean['id'])
        with patch('agent.Provider.complete',return_value='{"items":[]}') as provider:
            with self.assertRaises(ValidationError):prepare_feedback(self.s,{},other['id'],contaminated['id'],other['current_version_id'])
            provider.assert_not_called()
            prepare_feedback(self.s,{},other['id'],clean['id'],other['current_version_id'])
            self.assertNotIn('Old advice',provider.call_args.args[1])

    def test_other_running_learning_prevents_purging_in_use_context(self):
        other=self.s.create_script(self.p['id'],self.c['id'],'Other','Other')
        run=self.s.create_run(other['id'],'review','test',instruction='Remember tone',dialogue=True);self.s.finish_run(run['id'])
        self.s.create_learning_job('run',run['id'])
        with self.assertRaises(Conflict):self.change('delete')

    def test_feedback_in_flight_is_rejected_if_its_source_is_deleted(self):
        from review_handoff import prepare_feedback
        run=self.s.create_run(self.script['id'],'review','test',instruction='记住，以后这个项目保留达人口吻',dialogue=True);self.s.finish_run(run['id'])
        job=self.s.create_learning_job('run',run['id']);self.s.claim_learning_job(job['id']);self.s.save_explicit_memory(job['id'])
        other=self.s.create_script(self.p['id'],self.c['id'],'Other','Independent body')
        review=self.s.create_run(other['id'],'review','test',instruction='Review',dialogue=True)
        self.s.add_step(review['id'],'审核对话','Contaminated advice');self.s.finish_run(review['id'])
        def delete_during_request(*args):
            self.change('delete');return '{"items":[]}'
        with patch('agent.Provider.complete',side_effect=delete_during_request),self.assertRaises(Conflict):
            prepare_feedback(self.s,{},other['id'],review['id'],other['current_version_id'])


if __name__=='__main__':unittest.main()
