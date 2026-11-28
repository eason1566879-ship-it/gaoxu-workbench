import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from core import Store, Conflict, ValidationError


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'workbench.sqlite3'
        self.store = Store(self.db, seed=False)
        self.p = self.store.create_project('项目一', '真实卖点，不夸大')
        self.c = self.store.create_creator(self.p['id'], '小林', '小红书', '自然口语')
        self.s = self.store.create_script(self.p['id'], self.c['id'], '新品脚本', '达人原始稿')

    def tearDown(self):
        self.tmp.cleanup()

    def test_creation_replay_ignores_paste_timestamp_and_protects_changed_content(self):
        def create(body, timestamp):
            package=dict(body=body, source=dict(kind='paste', name='粘贴稿件', imported_at=timestamp))
            return self.store.create_script(self.p['id'], self.c['id'], 'Draft', body, package=package, request_id='request')
        original=create('A', 'first')
        self.assertEqual(create('A','later')['id'],original['id'])
        with self.assertRaises(Conflict):
            create('B','later')
        self.assertEqual(self.store.script(original['id'])['versions'][0]['content'],'A')

    def test_legacy_creation_receipt_recovers_original_without_treating_new_input_as_saved(self):
        with self.store.db(True) as db:
            db.execute('DROP TABLE script_creation_requests')
            db.execute('CREATE TABLE script_creation_requests(request_id TEXT PRIMARY KEY,script_id TEXT NOT NULL REFERENCES scripts(id))')
            db.execute('INSERT INTO script_creation_requests VALUES (?,?)',('old',self.s['id']))
        self.store=Store(self.db,seed=False)
        with self.assertRaises(Conflict) as conflict:
            self.store.create_script(self.p['id'],self.c['id'],'另一个标题','B',request_id='old')
        self.assertEqual(conflict.exception.existing_script['id'],self.s['id'])

    def test_cross_project_creator_and_skill_are_rejected(self):
        other = self.store.create_project('项目二', '其他产品')
        with self.assertRaises(ValidationError):
            self.store.create_script(other['id'], self.c['id'], '错配', '内容')
        skill = self.store.save_skill(None, '专属规则', '不能跨项目使用', other['id'])
        with self.assertRaises(ValidationError):
            self.store.snapshot(self.s['id'], [skill['id']])

    def test_edit_and_restore_append_and_survive_reopening(self):
        original = self.store.script(self.s['id'])['versions'][0]
        v2 = self.store.save_version(self.s['id'], '人工改稿', '调整开头', original['id'])
        self.store.restore(self.s['id'], original['id'], v2['id'])
        loaded = Store(self.db, seed=False).script(self.s['id'])
        self.assertEqual([v['content'] for v in loaded['versions']], ['达人原始稿', '人工改稿', '达人原始稿'])
        self.assertEqual([v['number'] for v in loaded['versions']], [1, 2, 3])
        self.assertEqual(loaded['versions'][2]['source'], 'restore')
        self.assertGreaterEqual(len(loaded['events']), 3)

    def test_stale_edit_does_not_overwrite_latest(self):
        v1 = self.store.script(self.s['id'])['versions'][0]
        self.store.save_version(self.s['id'], '新稿', '先保存', v1['id'])
        with self.assertRaises(Conflict):
            self.store.save_version(self.s['id'], '过期稿', '后保存', v1['id'])
        self.assertEqual(self.store.script(self.s['id'])['versions'][-1]['content'], '新稿')

    def test_immutable_versions_cannot_be_updated_or_deleted(self):
        import sqlite3
        with closing(sqlite3.connect(self.db)) as conn:
            for query in ('UPDATE versions SET content=\'篡改\'', 'DELETE FROM versions'):
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(query)

    def test_skill_edits_do_not_change_existing_run_snapshot(self):
        skill = self.store.save_skill(None, '品牌审核', '规则 V1', self.p['id'])
        snap = self.store.snapshot(self.s['id'], [skill['id']])
        self.store.save_skill(skill['id'], '品牌审核', '规则 V2', self.p['id'])
        self.assertEqual(snap['skills'][0]['content'], '规则 V1')
        self.assertEqual(self.store.snapshot(self.s['id'], [skill['id']])['skills'][0]['content'], '规则 V2')

    def test_empty_content_rejected_and_backup_is_readable(self):
        with self.assertRaises(ValidationError):
            self.store.create_script(self.p['id'], self.c['id'], '空稿', '  ')
        backup = Path(self.tmp.name) / 'backup.sqlite3'
        self.store.backup(backup)
        self.assertEqual(Store(backup, seed=False).script(self.s['id'])['title'], '新品脚本')


if __name__ == '__main__':
    unittest.main()
