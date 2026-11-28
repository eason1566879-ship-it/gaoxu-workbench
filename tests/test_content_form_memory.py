import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import Store
from agent import Agent
from domain import ValidationError
from learning_ai import extract_candidates
from tests.review_test_helpers import review_answer


class ContentFormMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=Store(Path(self.tmp.name)/'memory.sqlite3',seed=False)
        self.p=self.s.create_project('品牌项目','所有内容都要如实表达')
        self.q=self.s.create_project('其他项目')
        self.c=self.s.create_creator(self.p['id'],'同一达人')
        self.d=self.s.create_creator(self.p['id'],'另一达人')
        self.a=self.s.create_content_form(self.p['id'],'剧情','先交代人物冲突，保留角色对话')
        self.b=self.s.create_content_form(self.p['id'],'测评','对比体验，用清晰的维度组织')
        self.foreign=self.s.create_content_form(self.q['id'],'其他剧情')
        self.sa=self.script('剧情稿',self.a)
        self.sa2=self.script('另一达人剧情',self.a,self.d)
        self.sb=self.script('测评稿',self.b)
        self.sn=self.script('未分类',None)

    def tearDown(self):self.tmp.cleanup()

    def script(self,title,form,creator=None):
        return self.s.create_script(self.p['id'],(creator or self.c)['id'],title,'真实场景和人物对话',content_form_id=form['id'] if form else None)

    def job(self,script,text='这类内容今后都先交代人物冲突'):
        run=self.s.create_run(script['id'],'review','mock',instruction=text,dialogue=True)
        self.s.finish_run(run['id'])
        return self.s.create_learning_job('run',run['id'])

    def finish(self,job,scope='content_form',content=None):
        text=job['evidence']['human_text']
        self.s.finish_learning_job(job['id'],[dict(title='表达要求',content=content or text,quote=text,scope=scope)])
        return next((c for c in self.s.learning_state(job['script_id'])['candidates'] if c['job_id']==job['id']),None)

    def confirmed(self,script,scope='content_form',text='这类内容今后都先交代人物冲突'):
        candidate=self.finish(self.job(script,text),scope)
        return self.s.confirm_candidate(candidate['id'],{})

    def catalog(self,script):return self.s.snapshot(script['id'],[])['memory_catalog']

    def test_project_remove_and_restore_updates_script_and_next_model_context(self):
        m=self.confirmed(self.sa)
        action=dict(id=m['id'],project_id=self.p['id'],enabled=False,base_version_id=m['version_id'])
        with self.assertRaises(ValidationError):
            self.s.update_memory(m['id'],dict(action,project_id=self.q['id']))
        disabled=self.s.update_memory(m['id'],action)
        self.assertEqual(self.s.project_memories(self.p['id']),[])
        self.assertFalse(self.s.learning_state(self.sa['id'])['memories'][0]['enabled'])
        self.assertFalse(self.s.project_memories(self.p['id'],True)[0]['enabled'])
        self.assertEqual(self.catalog(self.sa2),[])
        with self.s.db() as db:
            self.assertEqual(self.s.memory_retractions(db,self.sa2)[0]['content'],m['content'])
            self.assertEqual(self.s.memory_retractions(db,self.sb),[])
        self.s.update_memory(m['id'],dict(action,enabled=True,base_version_id=disabled['version_id']))
        self.assertEqual([x['id'] for x in self.catalog(self.sa2)],[m['id']])
        with self.s.db() as db:self.assertEqual(self.s.memory_retractions(db,self.sa2),[])

    def test_project_overview_spans_forms_and_creators_without_widening_recall(self):
        form = self.confirmed(self.sa)
        creator = self.confirmed(self.sb,'creator','这个达人在测评中保留原话')
        project = self.confirmed(self.sa,'project','整个项目都用口语')
        shared = self.confirmed(self.sn,'personal','所有项目避免引导评论')
        self.assertEqual({m['id'] for m in self.s.project_memories(self.p['id'])},
                         {m['id'] for m in (form,creator,project,shared)})
        other = self.s.project_memories(self.q['id'])
        self.assertEqual([(m['id'],m['source']) for m in other], [(shared['id'],{})])
        self.assertNotIn(creator['id'],[m['id'] for m in self.catalog(self.sa)])

    def test_form_memories_share_across_creators_but_never_cross_forms(self):
        memory=self.confirmed(self.sa)
        self.assertEqual(memory['content_form_id'],self.a['id'])
        self.assertEqual(memory['content_form_name'],'剧情')
        self.assertEqual([m['id'] for m in self.catalog(self.sa2)],[memory['id']])
        self.assertEqual(self.catalog(self.sb),[])
        self.assertEqual(self.catalog(self.sn),[])
        general=self.confirmed(self.sa,'project','整个项目今后都避免虚构体验')
        self.assertEqual([m['id'] for m in self.catalog(self.sb)],[general['id']])
        self.assertIsNone(general['content_form_id'])

    def test_classified_creator_preferences_stay_in_that_form_and_legacy_creator_preferences_share(self):
        specific=self.confirmed(self.sa,'creator','这个达人在剧情里习惯短句')
        self.assertEqual([m['id'] for m in self.catalog(self.sa)],[specific['id']])
        self.assertEqual(self.catalog(self.sb),[])
        self.assertEqual(self.catalog(self.sa2),[])
        general=self.confirmed(self.sn,'creator','这个达人一直保留自己的口头禅')
        self.assertEqual([m['id'] for m in self.catalog(self.sb)],[general['id']])

    def test_pending_confirmation_binds_frozen_source_after_script_moves(self):
        job=self.job(self.sa)
        self.s.assign_content_form(self.sa['id'],self.b['id'],self.sa['current_version_id'])
        candidate=self.finish(job)
        self.assertEqual(candidate['content_form_id'],self.a['id'])
        self.assertEqual(candidate['evidence']['content_form_name'],'剧情')
        memory=self.s.confirm_candidate(candidate['id'],{})
        self.assertEqual(memory['content_form_id'],self.a['id'])
        self.assertEqual(self.catalog(self.sa),[])
        self.assertEqual([m['id'] for m in self.catalog(self.sa2)],[memory['id']])

    def test_manual_version_extraction_uses_version_form_after_script_moves(self):
        version=self.s.save_version(self.sa['id'],'修改为人物对话','这类内容今后保留人物对话',self.sa['current_version_id'])
        self.s.assign_content_form(self.sa['id'],self.b['id'],version['id'])
        job=self.s.create_learning_job('version',version['id'])
        self.assertEqual(job['evidence']['content_form_id'],self.a['id'])
        self.assertEqual(self.finish(job)['content_form_id'],self.a['id'])

    def test_dedupe_and_replacement_use_form_as_part_of_scope(self):
        first=self.confirmed(self.sa)
        second=self.confirmed(self.sb)
        self.assertNotEqual(first['id'],second['id'])
        self.assertIsNone(self.finish(self.job(self.sa2)))
        replacement=self.finish(self.job(self.sb,'测评形式以后都使用体验维度'))
        with self.assertRaises(ValidationError):
            self.s.confirm_candidate(replacement['id'],dict(replace_id=first['id'],base_version_id=first['version_id']))
        updated=self.s.confirm_candidate(replacement['id'],dict(replace_id=second['id'],base_version_id=second['version_id']))
        self.assertEqual(updated['id'],second['id'])

    def test_dismissed_dedupe_uses_old_form_after_source_script_moves(self):
        candidate=self.finish(self.job(self.sa))
        self.s.dismiss_candidate(candidate['id'])
        self.s.assign_content_form(self.sa['id'],self.b['id'],self.sa['current_version_id'])
        self.assertIsNone(self.finish(self.job(self.sa2)))
        self.assertIsNotNone(self.finish(self.job(self.sb)))

    def test_unclassified_source_cannot_gain_form_scope_from_later_assignment(self):
        job=self.job(self.sn)
        self.s.assign_content_form(self.sn['id'],self.a['id'],self.sn['current_version_id'])
        with self.assertRaises(ValidationError):self.finish(job)
        candidate=self.finish(job,'project')
        with self.assertRaises(ValidationError):self.s.confirm_candidate(candidate['id'],{'scope':'content_form'})

    def case(self,title,form=None):
        return self.s.save_case(None,dict(project_id=self.p['id'],title=title,original='人物对话',reason='保留表达风格',confirmed=True,pinned=True,content_form_id=form['id'] if form else None))

    def test_case_catalog_and_matches_filter_by_form_including_project_shared_cases(self):
        shared=self.case('项目共同要求')
        story=self.case('剧情案例',self.a)
        test=self.case('测评案例',self.b)
        snap=self.s.snapshot(self.sa['id'],[])
        expected={shared['id'],story['id']}
        self.assertEqual({c['id'] for c in snap['case_catalog']},expected)
        self.assertEqual({c['id'] for c in snap['retrieval']['cases']},expected)
        self.assertEqual({c['id'] for c in self.s.script(self.sa['id'])['matching_cases']},expected)
        self.assertEqual({c['id'] for c in self.s.search_cases(self.p['id'],'人物对话')},{shared['id']})
        self.assertNotIn(test['id'],expected)
        update=dict(story);update.pop('content_form_id');update.pop('content_form_name');update['reason']='调整保留方式'
        self.assertEqual(self.s.save_case(story['id'],update)['content_form_id'],self.a['id'])
        with self.assertRaises(ValidationError):self.case('错误归属',self.foreign)

    def test_model_context_uses_frozen_form_requirements_and_memory_scope(self):
        memory=self.confirmed(self.sa)
        run=self.s.create_run(self.sa['id'],'review','mock')
        self.s.update_content_form(self.a['id'],'剧情新版','新的要求，仅供后续审核')
        calls=[]
        def complete(provider,system,prompt,images=None):
            calls.append((system,prompt))
            if 'MEMORY_SELECT' in system:return json.dumps({'ids':[memory['id']]})
            return review_answer('根据当前剧情形式核对人物对话。')
        agent=Agent(self.s)
        try:
            with patch('agent.Provider.complete',new=complete):agent.execute(run['id'],{'api_key':'local-test'})
        finally:agent.pool.shutdown(wait=True)
        self.assertEqual(self.s.run(run['id'])['status'],'completed')
        for system,prompt in calls:
            self.assertIn('先交代人物冲突，保留角色对话',prompt)
            self.assertNotIn('新的要求，仅供后续审核',prompt)
            self.assertNotIn('对比体验，用清晰的维度组织',prompt)
        self.assertTrue(any('不得套用同项目其他形式' in system for system,_ in calls))
        step=next(s for s in self.s.run(run['id'])['steps'] if s['stage']=='内容形式依据')
        self.assertEqual(json.loads(step['content'])['name'],'剧情')

    def test_extractor_explains_form_default_and_rejects_unbound_form(self):
        captured=[]
        class Provider:
            def complete(self,system,prompt):
                captured.append(system)
                return json.dumps({'candidates':[dict(title='叙事偏好',content='保留人物冲突',quote='这类内容保留人物冲突',scope='content_form')]},ensure_ascii=False)
        evidence=dict(human_text='这类内容保留人物冲突',content_form_id=self.a['id'])
        self.assertEqual(extract_candidates(Provider(),evidence)[0]['scope'],'content_form')
        self.assertIn('默认 content_form',captured[0])
        evidence['content_form_id']=None
        with self.assertRaises(ValidationError):extract_candidates(Provider(),evidence)


if __name__=='__main__':unittest.main()
