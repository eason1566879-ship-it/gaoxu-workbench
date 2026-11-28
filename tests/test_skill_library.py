import tempfile
import unittest
from pathlib import Path
from core import Store
from domain import Conflict,ValidationError


class SkillLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db'
        self.s=Store(self.path,seed=False);self.p=self.s.create_project('项目甲');c=self.s.create_creator(self.p['id'],'达人')
        self.script=self.s.create_script(self.p['id'],c['id'],'脚本','待审核原文')
        self.k=self.s.save_skill(None,'项目规则','原始规则',self.p['id'])

    def tearDown(self):self.tmp.cleanup()

    def change(self,action,skill=None):
        k=skill or self.s.skills()[0]
        return self.s.set_skill_state(k['id'],action,k['current_version_id'],k['management_revision'])

    def test_delete_excludes_new_reviews_but_preserves_frozen_rules_and_versions(self):
        run=self.s.create_run(self.script['id'],'review','test',[self.k['id']]);self.s.finish_run(run['id'])
        deleted=self.change('delete')
        self.assertEqual(self.s.skills(),[])
        self.assertEqual(self.s.snapshot(self.script['id'])['skills'],[])
        with self.assertRaises(ValidationError):self.s.snapshot(self.script['id'],[self.k['id']])
        self.assertEqual(self.s.run(run['id'])['snapshot']['skills'][0]['content'],'原始规则')
        self.assertEqual(self.s.skills(deleted=True)[0]['id'],self.k['id'])
        with self.s.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM skill_versions').fetchone()[0],1)
        self.assertTrue(deleted['deleted_at'])

    def test_restore_stays_disabled_until_explicit_enable_and_survives_reopen(self):
        self.s.save_script_skill_ids(self.script['id'], [self.k['id']])
        deleted=self.change('delete');restored=self.change('restore',deleted)
        self.assertFalse(restored['enabled']);self.assertEqual(self.s.skills(deleted=True),[])
        self.assertEqual(self.s.snapshot(self.script['id'])['skills'],[])
        self.change('enable',restored)
        reopened=Store(self.path,seed=False)
        self.assertEqual(reopened.snapshot(self.script['id'])['skills'][0]['id'],self.k['id'])
        self.assertEqual(reopened.skills()[0]['number'],1)

    def test_lifecycle_and_edit_reject_stale_or_deleted_skill(self):
        original=self.s.skills()[0];deleted=self.change('delete',original)
        with self.assertRaises(Conflict):self.change('disable',original)
        with self.assertRaises(ValidationError):self.change('enable',deleted)
        with self.assertRaises(Conflict):self.s.save_skill(self.k['id'],'改名','覆盖',self.p['id'],True,original['current_version_id'],original['management_revision'])
        restored=self.change('restore',deleted)
        with self.assertRaises(Conflict):self.s.save_skill(self.k['id'],'旧窗口','旧规则',self.p['id'],True,original['current_version_id'],original['management_revision'])
        self.s.save_skill(self.k['id'],'新名称','新规则',self.p['id'],False,restored['current_version_id'],restored['management_revision'])
        with self.assertRaises(Conflict):self.change('delete',restored)
        self.assertEqual(self.s.skills()[0]['content'],'新规则')

    def test_disabled_skill_remains_searchable_and_scope_is_preserved(self):
        disabled=self.change('disable')
        self.assertEqual(self.s.skills()[0]['project_id'],self.p['id'])
        self.assertFalse(disabled['enabled']);self.assertEqual(self.s.snapshot(self.script['id'])['skills'],[])
        self.assertEqual(self.s.state()['deleted_skills'],[])
        self.change('enable',disabled)
        p2=self.s.create_project('乙');c2=self.s.create_creator(p2['id'],'另一达人');s2=self.s.create_script(p2['id'],c2['id'],'另一稿','内容')
        self.assertEqual(self.s.snapshot(s2['id'])['skills'],[])


if __name__=='__main__':unittest.main()
