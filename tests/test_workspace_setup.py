import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
from unittest.mock import patch

from core import Store
from agent import Settings
from domain import ValidationError
from workspace_setup import prepare_workspace


class WorkspaceSetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'program'
        self.target = Path(temp.name) / 'profile/workspace'

    def test_clean_first_run_is_empty_and_reopening_preserves_edits(self):
        prepare_workspace(self.target, self.root)
        store = Store(self.target / 'workbench.sqlite3', seed=False)
        self.assertEqual(store.state()['projects'], [])
        project = store.create_project('My project')
        prepare_workspace(self.target, self.root)
        self.assertEqual(store.state()['projects'][0]['id'], project['id'])
        with self.assertRaisesRegex(RuntimeError, '已有工作区'):
            prepare_workspace(self.target, self.root, explicit_source=True)

    def test_migrates_active_db_model_and_all_feishu_modes_without_overwriting_originals(self):
        old = self.root / 'validation/2026-11-04/workflow-e2e'
        model = self.root / 'data'
        Store(model / 'workbench.sqlite3', seed=False).create_project('older inactive database')
        source = Store(old / 'workbench.sqlite3', seed=False)
        journal = sqlite3.connect(source.path)
        self.addCleanup(journal.close)
        journal.execute('PRAGMA wal_autocheckpoint=0')
        project = source.create_project('active with WAL')
        before = hashlib.sha256(source.path.read_bytes()).digest()
        (model / 'settings.json').write_bytes(b'{"encrypted":"example-ciphertext"}')
        for name in ('feishu.json', 'feishu-api.json', 'feishu-connection.json'):
            (old / name).write_bytes(b'{"mode":"cli"}')
        (old / 'feishu-cli').mkdir()
        (old / 'feishu-cli/config.json').write_bytes(b'{"profile":"test"}')
        (old / 'private-draft.docx').touch()
        choices = []
        def choose(options):
            choices.extend(options)
            return 0
        prepare_workspace(self.target, self.root, explicit_source=True, choose_source=choose)
        self.assertEqual([item['projects'] for item in choices],[1,1])
        self.assertTrue(all(item['modified'] and item['path'] for item in choices))
        self.assertEqual(Store(self.target / 'workbench.sqlite3', seed=False).state()['projects'][0]['id'], project['id'])
        self.assertEqual(before, hashlib.sha256(source.path.read_bytes()).digest())
        self.assertFalse((self.target / 'private-draft.docx').exists())
        for base, name in ((model, 'settings.json'), (old, 'feishu-api.json'), (old, 'feishu.json'),
                           (old, 'feishu-connection.json'), (old, 'feishu-cli/config.json')):
            self.assertEqual((self.target / name).read_bytes(), (base / name).read_bytes())

    def test_invalid_source_never_installs_partial_or_empty_workspace(self):
        (self.root / 'data').mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, '缺少数据库'):
            prepare_workspace(self.target, self.root)
        self.assertFalse(self.target.exists())
        (self.root / 'data/workbench.sqlite3').write_bytes(b'broken database')
        with self.assertRaisesRegex(RuntimeError, '备份'):
            prepare_workspace(self.target, self.root)
        self.assertFalse(self.target.exists())

    def test_ambiguous_sources_allow_cancel_then_choose_data_and_see_receipt(self):
        active = self.root / 'validation/2026-11-04/workflow-e2e/workbench.sqlite3'
        default = self.root / 'data/workbench.sqlite3'
        Store(active,seed=False).create_project('Other data')
        wanted = Store(default,seed=False).create_project('Client data')
        with self.assertRaisesRegex(RuntimeError,'选择'):
            prepare_workspace(self.target,self.root,True)
        with self.assertRaisesRegex(RuntimeError,'取消'):
            prepare_workspace(self.target,self.root,True,lambda options: None)
        self.assertFalse(self.target.exists())
        receipt=prepare_workspace(self.target,self.root,True,lambda options: 1)
        self.assertEqual(receipt['path'],str(default.resolve()))
        self.assertEqual(json.loads((self.target/'migration-summary.json').read_text(encoding='utf-8')),receipt)
        self.assertEqual(Store(self.target/'workbench.sqlite3',seed=False).state()['projects'][0]['id'],wanted['id'])

    def test_launcher_prompts_for_both_sources_or_cancel(self):
        from launch_workbench import choose_migration_source
        old_active = self.root / 'validation/2026-11-04/workflow-e2e'
        default = self.root / 'data'
        for path,title in ((old_active,'Active'),(default,'Default')):
            store=Store(path/'workbench.sqlite3',seed=False)
            project=store.create_project(title)
            creator=store.create_creator(project['id'],'作者')
            store.create_script(project['id'],creator['id'],title,'稿件内容')
        with patch('builtins.input',return_value=''), self.assertRaisesRegex(RuntimeError,'取消'):
            prepare_workspace(self.target,self.root,True,choose_migration_source)
        self.assertFalse(self.target.exists())
        for option,source,name in (('1',old_active,'Active'),('2',default,'Default')):
            target=self.target.parent/option
            with patch('builtins.input',return_value=option):
                receipt=prepare_workspace(target,self.root,True,choose_migration_source)
            self.assertEqual(receipt['path'],str((source/'workbench.sqlite3').resolve()))
            self.assertEqual(receipt['scripts'],1)
            self.assertEqual(Store(target/'workbench.sqlite3',seed=False).state()['projects'][0]['name'],name)

    def test_rules_without_projects_are_a_migration_choice(self):
        from workspace_setup import database_summary
        from launch_workbench import choose_migration_source
        from contextlib import redirect_stdout
        from io import StringIO
        active=Store(self.root/'validation/2026-11-04/workflow-e2e/workbench.sqlite3',seed=True)
        self.assertEqual(database_summary(active.path)['global_skills'],0)
        old=Store(self.root/'data/workbench.sqlite3',seed=False)
        old.save_skill(None,'品牌季度口径','核对资料中的季度')
        prompt=StringIO()
        with patch('builtins.input',return_value='2'),redirect_stdout(prompt):
            receipt=prepare_workspace(self.target,self.root,True,choose_migration_source)
        self.assertIn('含 1 个示例',prompt.getvalue())
        self.assertIn('1 条自建通用 Skill',prompt.getvalue())
        self.assertIn('品牌季度口径',prompt.getvalue())
        self.assertEqual(receipt['global_skills'],1)
        self.assertEqual(Store(self.target/'workbench.sqlite3',seed=False).skills()[0]['name'],'品牌季度口径')

    def test_wrong_restored_database_is_refused_without_writing_to_it(self):
        from server import make_server
        self.target.mkdir(parents=True)
        database = self.target / 'workbench.sqlite3'
        database.touch()
        for unrelated in (False, True):
            if unrelated:
                with sqlite3.connect(database) as conn:
                    conn.execute('CREATE TABLE personal_notes(note TEXT)')
                conn.close()
            original = database.read_bytes()
            for start in (lambda: prepare_workspace(self.target, self.root),
                          lambda: make_server(0, self.target, seed=False)):
                with self.assertRaisesRegex(RuntimeError, '备份'):
                    start()
                self.assertEqual(database.read_bytes(), original)

    def test_invalid_script_references_do_not_publish_a_migrated_workspace(self):
        source = Store(self.root / 'data/workbench.sqlite3', seed=False)
        project = source.create_project('Project')
        creator = source.create_creator(project['id'], 'Author')
        source.create_script(project['id'], creator['id'], 'Manuscript', 'Draft')
        with sqlite3.connect(source.path) as conn:
            conn.execute("DELETE FROM creators WHERE id=?", (creator['id'],))
        conn.close()
        with self.assertRaisesRegex(RuntimeError, '引用'):
            prepare_workspace(self.target, self.root, explicit_source=True)
        self.assertFalse(self.target.exists())

    def test_legacy_connection_missing_provider_requires_explicit_reconnect(self):
        source = Store(self.root / 'data/workbench.sqlite3', seed=False)
        project = source.create_project('Project')
        config = source.path.parent / 'settings.json'
        original = json.dumps(dict(model='old-model', encrypted_key='old-provider-secret')).encode()
        config.write_bytes(original)
        prepare_workspace(self.target, self.root)
        settings = Settings(self.target / 'settings.json')
        with patch.dict(os.environ, {'WORKBENCH_API_KEY':'local-fixture'}):
            self.assertFalse(settings.public()['api_key_set'])
            self.assertTrue(settings.public()['configuration_warning'])
            with self.assertRaises(ValidationError):
                settings.runtime()
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual(settings.path.read_bytes(), original)
        self.assertEqual(Store(self.target / 'workbench.sqlite3', seed=False).state()['projects'][0]['id'], project['id'])

    def test_real_backup_can_reopen_first_page_and_continue_with_partial_model_config(self):
        from server import make_server
        source = Store(self.root / 'data/workbench.sqlite3', seed=False)
        project = source.create_project('Recovered project')
        self.target.mkdir(parents=True)
        source.backup(self.target / 'workbench.sqlite3')
        (self.target / 'settings.json').write_text('{"encrypted":"old"}', encoding='utf-8')
        server = make_server(0, self.target, seed=False)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            url = f'http://127.0.0.1:{server.server_port}/api/state'
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=4) as response:
                state = json.load(response)
            self.assertEqual(state['projects'][0]['id'], project['id'])
            self.assertTrue(state['settings']['configuration_warning'])
            server.store.create_creator(project['id'], 'Can continue editing')
        finally:
            server.shutdown()
            server.server_close()
            server.agent.pool.shutdown(wait=True)
            thread.join()
