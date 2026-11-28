import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core import Store
from domain import ValidationError
from agent import Agent, Provider
from tests.review_test_helpers import review_answer


class SkillWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db'
        self.s=Store(self.path,seed=False)
        self.p=self.s.create_project('当前项目');self.q=self.s.create_project('其他项目')
        c=self.s.create_creator(self.p['id'],'作者')
        self.script=self.s.create_script(self.p['id'],c['id'],'封面检查','核对封面卖点')
        self.g=self.s.save_skill(None,'同名规则','通用开场')
        self.k=self.s.save_skill(None,'同名规则','本项目封面规则',self.p['id'])
        self.other=self.s.save_skill(None,'别的项目','不应读取',self.q['id'])
        self.cfg={'model':'test','vision_enabled':False}

    def tearDown(self):self.tmp.cleanup()

    def test_favorite_persists_without_changing_version_enabled_or_scope(self):
        self.s.set_skill_favorite(self.k['id'],True)
        row=next(k for k in Store(self.path,seed=False).skills() if k['id']==self.k['id'])
        self.assertTrue(row['is_favorite']);self.assertEqual(row['number'],1)
        self.assertEqual(row['project_id'],self.p['id']);self.assertEqual(row['project_name'],'当前项目')
        self.s.set_skill_state(row['id'],'disable',row['current_version_id'],row['management_revision'])
        self.s.set_skill_favorite(row['id'],False)
        row=next(k for k in self.s.skills() if k['id']==row['id'])
        self.assertFalse(row['is_favorite']);self.assertFalse(row['enabled'])
        self.s.set_skill_state(row['id'],'delete',row['current_version_id'],row['management_revision'])
        with self.assertRaises(ValidationError):self.s.set_skill_favorite(row['id'],True)

    def test_unsent_choices_survive_restart_and_only_selected_frozen_rules_reach_model(self):
        sid = self.script['id']
        self.assertEqual(self.s.snapshot(sid)['skills'], [])
        self.s.save_script_skill_ids(sid, [self.k['id']])
        reopened = Store(self.path, seed=False)
        self.assertEqual(reopened.script(sid, compact=True)['manual_skill_ids'], [self.k['id']])
        run = reopened.create_run(sid, 'review', 'test', instruction='核对封面')
        reopened.save_skill(self.k['id'], '同名规则', '新的规则内容', self.p['id'])
        reopened.save_script_skill_ids(sid, [])
        self.assertEqual(reopened.snapshot(sid)['skills'], [])
        calls = []
        def complete(_provider, system, prompt, images=None):
            calls.append(system)
            self.assertIn('本项目封面规则', system)
            self.assertNotIn('通用开场', system + prompt)
            self.assertNotIn('新的规则内容', system + prompt)
            return review_answer('审核意见')
        with patch.object(Provider, 'complete', complete):
            Agent(reopened).execute(run['id'], self.cfg)
        result = reopened.run(run['id'])
        self.assertEqual(result['status'], 'completed', result['error'])
        self.assertEqual(len(calls), 1)
        trace = json.loads(next(x['content'] for x in result['steps'] if x['stage']=='已选 Skill'))
        self.assertEqual([k['id'] for k in trace['skills']], [self.k['id']])

    def test_missing_choices_never_activate_named_or_favorite_skills(self):
        self.s.set_skill_favorite(self.g['id'], True)
        run = self.s.create_run(self.script['id'], 'review', 'test', instruction='同名规则怎么用？', dialogue=True)
        def complete(_provider, system, prompt, images=None):
            for rule in ('本项目封面规则','通用开场','不应读取','SKILL_SELECT'):
                self.assertNotIn(rule, system + prompt)
            return '可以从输入框选择。'
        with patch.object(Provider, 'complete', complete):
            Agent(self.s).execute(run['id'], self.cfg)
        result = self.s.run(run['id'])
        self.assertEqual(result['status'], 'completed', result['error'])
        self.assertFalse(any(step['stage'] in ('已选 Skill','Skill 匹配') for step in result['steps']))

    def test_legacy_manual_choices_are_migrated_but_disabled_and_out_of_scope_rules_are_excluded(self):
        sid = self.script['id']
        self.s.create_run(sid,'review','test',[self.k['id']],dialogue=True,instruction='旧选择')
        self.assertEqual(self.s.script(sid, compact=True)['last_manual_skill_ids'], [self.k['id']])
        self.assertEqual(self.s.snapshot(sid)['skills'][0]['id'], self.k['id'])
        self.s.save_script_skill_ids(sid, [])
        with self.assertRaises(ValidationError):
            self.s.save_script_skill_ids(sid, [self.other['id']])
        self.assertEqual(self.s.snapshot(sid)['skills'], [])
        self.s.save_script_skill_ids(sid, [self.k['id']])
        current = next(skill for skill in self.s.skills() if skill['id'] == self.k['id'])
        self.s.set_skill_state(current['id'], 'disable', current['current_version_id'], current['management_revision'])
        self.assertEqual(self.s.snapshot(sid)['skills'], [])

    def test_manual_limit_rejects_oversize_selection_before_creating_a_run(self):
        ids=[self.s.save_skill(None,'规则'+str(i),'规则内容')['id'] for i in range(13)]
        with self.assertRaises(ValidationError):self.s.create_run(self.script['id'],'review','test',ids)
        with self.assertRaises(ValidationError):self.s.save_script_skill_ids(self.script['id'],ids)
        self.assertEqual(self.s.state()['runs'],[])


if __name__=='__main__':unittest.main()
