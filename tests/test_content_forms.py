import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from core import Store, Conflict, ValidationError
from review_handoff import prepare_feedback
from server import make_server


class ContentFormsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'workbench.sqlite3'
        self.store = Store(self.db, seed=False)
        self.project = self.store.create_project('品牌项目', '项目共同要求')
        self.creator = self.store.create_creator(self.project['id'], '达人甲')
        self.form = self.store.create_content_form(self.project['id'], '生活分享', '保留日常口吻')
        self.other_form = self.store.create_content_form(self.project['id'], '产品测评', '按测评结构核对')
        self.script = self.store.create_script(self.project['id'], self.creator['id'], '原稿', '自然分享正文', content_form_id=self.form['id'])

    def tearDown(self):
        self.tmp.cleanup()

    def complete_run(self):
        run = self.store.create_run(self.script['id'], 'review', 'test', instruction='保留风格', dialogue=True)
        self.store.add_step(run['id'], '审核对话', '按生活分享保留日常口吻')
        self.store.finish_run(run['id'])
        return run

    def assign(self, form_id):
        return self.store.assign_content_form(self.script['id'], form_id, self.script['current_version_id'])

    def test_create_update_and_project_scoped_names_survive_reopen(self):
        with self.assertRaises(ValidationError):
            self.store.create_content_form(self.project['id'], ' 生活分享 ')
        with self.assertRaises(ValidationError):
            self.store.update_content_form(self.other_form['id'], '生活分享')
        foreign_project = self.store.create_project('另一项目')
        foreign_form = self.store.create_content_form(foreign_project['id'], '生活分享')
        with self.assertRaises(ValidationError):
            self.store.create_script(self.project['id'], self.creator['id'], '错配', '正文', content_form_id=foreign_form['id'])
        with self.assertRaises(ValidationError):
            self.assign(foreign_form['id'])
        self.store.update_content_form(self.form['id'], '生活记录', '新的分类要求')
        reopened = Store(self.db, seed=False)
        self.assertEqual(reopened.script(self.script['id'])['content_form']['name'], '生活记录')
        state = reopened.state()
        self.assertEqual(state['scripts'][0]['content_form_name'], '生活记录')
        self.assertEqual(len(state['content_forms']), 3)

    def test_assignment_is_version_bound_and_locked_during_review(self):
        with self.assertRaises(Conflict):
            self.store.assign_content_form(self.script['id'], None, 'outdated')
        with self.assertRaises(ValidationError):
            self.store.assign_content_form(self.script['id'], None, None)
        run = self.store.create_run(self.script['id'], 'review', 'test')
        with self.assertRaises(Conflict):
            self.assign(self.other_form['id'])
        self.store.finish_run(run['id'], error='cancelled test')
        self.assign(self.other_form['id'])
        detail = self.store.script(self.script['id'])
        self.assertEqual(detail['content_form_id'], self.other_form['id'])
        self.assertEqual(len(detail['versions']), 1)
        self.assertEqual(detail['versions'][0]['content'], '自然分享正文')
        self.assign(None)
        self.assertIsNone(self.store.script(self.script['id'])['content_form'])

    def test_inline_form_reuses_only_the_current_projects_matching_rules(self):
        project = self.store.create_project('另一个项目')
        creator = self.store.create_creator(project['id'], '其他达人')
        other = self.store.create_script(project['id'], creator['id'], '另外的稿', '正文',
                                         new_content_form={'name': self.form['name']})
        self.assertNotEqual(other['content_form_id'], self.form['id'])
        for brief in ('', self.form['brief']):
            same = self.store.create_script(self.project['id'], self.creator['id'], '同类稿', '正文',
                                            new_content_form={'name': self.form['name'], 'brief': brief})
            self.assertEqual(same['content_form_id'], self.form['id'])
        with self.assertRaisesRegex(ValidationError, '形式要求不同'):
            self.store.create_script(self.project['id'], self.creator['id'], '冲突', '正文',
                                     new_content_form={'name': self.form['name'], 'brief': '新要求'})
        self.assertEqual(self.store.content_forms(project['id'])[0]['brief'], '')

    def test_assignment_rechecks_previous_group_even_if_version_did_not_change(self):
        sid, version = self.script['id'], self.script['current_version_id']
        original = {'content_form_id': self.form['id']}
        self.store.assign_content_form(sid, self.other_form['id'], version, original)
        with self.assertRaises(Conflict) as conflict:
            self.store.assign_content_form(sid, None, version, original)
        self.assertEqual(conflict.exception.current['name'], self.other_form['name'])
        self.store.assign_content_form(sid, None, version, conflict.exception.current)
        self.assertIsNone(self.store.script(sid)['content_form_id'])

    def test_run_and_version_form_snapshots_remain_frozen(self):
        run = self.complete_run()
        self.store.update_content_form(self.form['id'], '改名后的分类', '新的要求')
        self.assign(self.other_form['id'])
        old = self.store.run(run['id'])['snapshot']
        self.assertEqual(old['content_form']['brief'], '保留日常口吻')
        self.assertEqual(old['content_form']['name'], '生活分享')
        self.assertEqual(old['script']['content_form_id'], self.form['id'])
        with self.store.db() as c:
            original = self.store.version_content_form(c, self.script['current_version_id'])
        self.assertEqual(original['name'], '生活分享')
        version = self.store.save_version(self.script['id'], '第二版正文', '新分类下修改', self.script['current_version_id'])
        with self.store.db() as c:
            self.assertEqual(self.store.version_content_form(c, version['id'])['id'], self.other_form['id'])
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute('DELETE FROM version_content_forms WHERE version_id=?', (version['id'],))

    def test_previous_form_answer_is_not_current_confirmation_or_conversation(self):
        run = self.complete_run()
        self.assertEqual(self.store.script(self.script['id'])['review_workflow']['queue']['code'], 'confirm')
        self.assign(self.other_form['id'])
        self.assertEqual(self.store.script(self.script['id'])['review_workflow']['queue']['code'], 'draft')
        with self.assertRaises(Conflict):
            self.store.confirm_review_opinion(self.script['id'], self.script['current_version_id'], run['id'], '旧形式反馈')
        with patch('agent.Provider') as provider:
            with self.assertRaises(ValidationError):
                prepare_feedback(self.store, {}, self.script['id'], run['id'], self.script['current_version_id'])
            provider.assert_not_called()
        current = self.store.create_run(self.script['id'], 'review', 'test', instruction='按测评结构审阅', dialogue=True)
        self.assertEqual(current['snapshot']['conversation'], [])
        self.assertEqual(current['snapshot']['content_form']['id'], self.other_form['id'])

    def test_confirmed_previous_form_feedback_remains_history_but_requires_recheck(self):
        run = self.complete_run()
        opinion = self.store.confirm_review_opinion(self.script['id'], self.script['current_version_id'], run['id'], '人工确认保留口吻')
        self.assign(self.other_form['id'])
        workflow = self.store.script(self.script['id'])['review_workflow']
        self.assertEqual(workflow['queue']['code'], 'recheck')
        self.assertEqual(workflow['opinions'][0]['id'], opinion['id'])
        self.assertTrue(workflow['context']['content_form_changed_since_confirmation'])
        with self.assertRaises(Conflict):
            self.store.mark_review_sent(self.script['id'], opinion['id'], self.script['current_version_id'])

    def test_case_catalog_and_matching_only_include_shared_and_current_form(self):
        cases = []
        for name, form in [('项目通用', None), ('生活要求', self.form['id']), ('测评要求', self.other_form['id'])]:
            cases.append(self.store.save_case(None, dict(project_id=self.project['id'], content_form_id=form, title=name,
                original='自然分享正文', reason='核对风格要求', confirmed=True, pinned=True)))
        snapshot = self.store.snapshot(self.script['id'])
        expected = {cases[0]['id'], cases[1]['id']}
        self.assertEqual({c['id'] for c in snapshot['case_catalog']}, expected)
        self.assertEqual({c['id'] for c in self.store.script(self.script['id'])['matching_cases']}, expected)
        self.assign(None)
        self.assertEqual([c['id'] for c in self.store.snapshot(self.script['id'])['case_catalog']], [cases[0]['id']])

    def test_feedback_preparation_excludes_other_form_discussion_and_detects_reassignment(self):
        self.complete_run()
        self.assign(self.other_form['id'])
        run = self.store.create_run(self.script['id'], 'review', 'test', instruction='只看测评', dialogue=True)
        self.store.add_step(run['id'], '审核对话', '补充测评项目对比')
        self.store.finish_run(run['id'])
        with patch('agent.Provider') as provider:
            provider.return_value.complete.return_value = '{"items":[{"text":"补充测评项目对比","kind":"change"}]}'
            result = prepare_feedback(self.store, {}, self.script['id'], run['id'], self.script['current_version_id'])
            prompt = provider.return_value.complete.call_args.args[1]
        self.assertNotIn('按生活分享保留日常口吻', prompt)
        self.assertIn('补充测评项目对比', prompt)
        self.assertEqual(result['items'][0]['text'], '补充测评项目对比')
        def finish_after_move(*args, **kwargs):
            self.assign(self.form['id'])
            return '{"items":[]}'
        with patch('agent.Provider') as provider:
            provider.return_value.complete.side_effect = finish_after_move
            with self.assertRaises(Conflict):
                prepare_feedback(self.store, {}, self.script['id'], run['id'], self.script['current_version_id'])

    def test_old_schema_migrates_without_guessing_a_form_or_modifying_old_text(self):
        old = Path(self.tmp.name) / 'old.sqlite3'
        with closing(sqlite3.connect(old)) as c:
            c.executescript('''CREATE TABLE projects(id TEXT PRIMARY KEY,name TEXT,brief TEXT,auto_run INTEGER,sample INTEGER,created_at TEXT);
              CREATE TABLE creators(id TEXT PRIMARY KEY,project_id TEXT,name TEXT,platform TEXT,notes TEXT,created_at TEXT);
              CREATE TABLE scripts(id TEXT PRIMARY KEY,project_id TEXT,creator_id TEXT,title TEXT,status TEXT,current_version_id TEXT,created_at TEXT,updated_at TEXT);
              CREATE TABLE versions(id TEXT PRIMARY KEY,script_id TEXT,number INTEGER,content TEXT,note TEXT,source TEXT,parent_id TEXT,run_id TEXT,created_at TEXT);
              INSERT INTO projects VALUES ('p','原项目','原要求',0,0,'2026-10-25');
              INSERT INTO creators VALUES ('c','p','原达人','小红书','','2026-10-25');
              INSERT INTO scripts VALUES ('s','p','c','原稿标题','draft','v','2026-10-25','2026-10-25');
              INSERT INTO versions VALUES ('v','s',1,'原稿不能改变','原稿','original',NULL,NULL,'2026-10-25');''')
            c.commit()
        store = Store(old, seed=False)
        script = store.script('s')
        self.assertIsNone(script['content_form_id'])
        self.assertEqual(script['versions'][0]['id'], 'v')
        self.assertEqual(script['versions'][0]['content'], '原稿不能改变')
        self.assertEqual(store.content_forms(), [])
        with store.db() as c:
            self.assertIsNone(store.version_content_form(c, 'v'))
        self.assertIsNone(Store(old, seed=False).script('s')['content_form_id'])


class ContentFormsHTTPTests(unittest.TestCase):
    def test_routes_create_assign_and_export_forms(self):
        with tempfile.TemporaryDirectory() as tmp:
            http = make_server(0, Path(tmp), seed=False)
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{http.server_port}'
            def request(path, data=None):
                headers = {'Content-Type': 'application/json', 'X-Workbench-Token': http.token}
                req = urllib.request.Request(base+path, json.dumps(data).encode() if data is not None else None, headers)
                with urllib.request.urlopen(req) as response:
                    return json.loads(response.read())
            try:
                p = request('/api/projects', dict(name='HTTP 项目'))
                form = request('/api/content-forms', dict(project_id=p['id'], name='剧情', brief='保留人物关系'))
                creator = request('/api/creators', dict(project_id=p['id'], name='HTTP 达人'))
                script = request('/api/scripts', dict(project_id=p['id'], creator_id=creator['id'], title='脚本', content='正文', content_form_id=form['id']))
                self.assertEqual(script['content_form_id'], form['id'])
                request('/api/content-form/update', dict(id=form['id'], name='剧情演绎', brief='保留对话风格', base=form))
                state = request('/api/state')
                self.assertEqual(state['scripts'][0]['content_form_name'], '剧情演绎')
                self.assertEqual(request('/api/export?project='+p['id'])['content_forms'][0]['id'], form['id'])
                request('/api/script/content-form', dict(script_id=script['id'], content_form_id=None, base_version_id=script['current_version_id'], base={'content_form_id':form['id']}))
                self.assertIsNone(request('/api/scripts/'+script['id'])['content_form'])
            finally:
                http.shutdown();http.server_close();http.agent.pool.shutdown(wait=True);thread.join()


if __name__ == '__main__':
    unittest.main()
