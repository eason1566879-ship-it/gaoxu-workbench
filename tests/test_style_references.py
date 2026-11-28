import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch
from tests.review_test_helpers import review_answer

from agent import Agent
from core import Store
from domain import Conflict, ValidationError
from server import make_server


class StyleReferencesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'db', seed=False)
        self.p = self.store.create_project('同品牌')
        self.c = self.store.create_creator(self.p['id'], '作者甲')
        self.c2 = self.store.create_creator(self.p['id'], '作者乙')
        self.f = self.store.create_content_form(self.p['id'], '生活分享')
        self.f2 = self.store.create_content_form(self.p['id'], '测评')
        self.script = self.store.create_script(self.p['id'], self.c['id'], '当前稿', '当前正文', content_form_id=self.f['id'])

    def tearDown(self):
        self.tmp.cleanup()

    def payload(self, **overrides):
        return dict(project_id=self.p['id'], scope='content_form', content_form_id=self.f['id'], creator_id=None,
            title='通勤分享样稿', body='早上出门，我先把杯子放进包里。', guidance='从具体动作切入，保留第一人称口吻。', **overrides)

    def save(self, **overrides):
        data = self.payload(); data.update(overrides)
        return self.store.save_style_reference(None, data)

    def test_new_store_has_no_inferred_approved_examples(self):
        self.assertEqual(self.store.state()['style_references'], [])
        self.assertEqual(self.store.snapshot(self.script['id'])['style_references'], [])

    def test_example_without_guidance_can_be_used_by_the_next_manuscript(self):
        data = self.payload()
        del data['guidance']
        saved = self.store.save_style_reference(None, data)
        sample = self.store.snapshot(self.script['id'])['style_references'][0]
        self.assertEqual((sample['id'], sample['body'], sample['guidance']), (saved['id'], data['body'], ''))

    def test_scope_isolates_forms_creators_and_projects_including_unclassified(self):
        form = self.save()
        creator = self.save(scope='creator', creator_id=self.c['id'], content_form_id=None, title='甲的日常')
        self.save(scope='creator', creator_id=self.c2['id'], title='乙专用')
        self.save(content_form_id=self.f2['id'], title='测评专用')
        other = self.store.create_project('另一个品牌')
        foreign_form = self.store.create_content_form(other['id'], '生活分享')
        self.save(project_id=other['id'], content_form_id=foreign_form['id'], title='其他品牌')
        self.assertEqual({r['id'] for r in self.store.snapshot(self.script['id'])['style_references']}, {form['id'], creator['id']})
        self.store.assign_content_form(self.script['id'], None, self.script['current_version_id'])
        self.assertEqual([r['id'] for r in self.store.snapshot(self.script['id'])['style_references']], [creator['id']])

    def test_frozen_run_survives_reference_edit_and_disable(self):
        ref = self.save()
        run = self.store.create_run(self.script['id'], 'review', 'test', skill_ids=[])
        changed = self.store.save_style_reference(ref['id'], dict(ref, base_version_id=ref['version_id'], guidance='新的重点', enabled=False))
        self.assertEqual(changed['version_number'], 2)
        self.assertEqual(self.store.snapshot(self.script['id'])['style_references'], [])
        frozen = self.store.run(run['id'])['snapshot']['style_references'][0]
        self.assertEqual(frozen['guidance'], ref['guidance'])
        self.assertEqual(frozen['version_id'], ref['version_id'])
        with self.assertRaises(Conflict):
            self.store.save_style_reference(ref['id'], dict(ref, base_version_id=ref['version_id']))
        with self.store.db(True) as c, self.assertRaises(sqlite3.IntegrityError):
            c.execute('DELETE FROM style_reference_versions WHERE id=?', (ref['version_id'],))

    def test_from_manuscript_keeps_the_named_version_not_its_later_edit(self):
        ref = self.save(body='', source_script_id=self.script['id'], source_version_id=self.script['current_version_id'])
        self.assertEqual(ref['body'], '当前正文')
        self.assertEqual(ref['source_number'], 1)
        self.store.save_version(self.script['id'], '后来修改', '修改正文', self.script['current_version_id'])
        self.assertEqual(self.store.style_references(self.p['id'])[0]['body'], '当前正文')
        with self.assertRaises(ValidationError):
            self.save(source_script_id=self.script['id'], source_version_id=self.script['current_version_id'], body='伪造的引用正文')

    def test_source_reference_can_be_disabled_even_if_original_has_outer_whitespace(self):
        s = self.store.create_script(self.p['id'], self.c['id'], '留白稿', '标题', package={'body': '  开场正文\n\n'})
        ref = self.save(body='', source_script_id=s['id'], source_version_id=s['current_version_id'])
        updated = self.store.save_style_reference(ref['id'], dict(ref, base_version_id=ref['version_id'], enabled=False))
        self.assertFalse(updated['enabled'])

    def test_invalid_bindings_foreign_source_and_oversize_are_rejected(self):
        p = self.store.create_project('外部项目')
        c = self.store.create_creator(p['id'], '外部达人')
        s = self.store.create_script(p['id'], c['id'], '外部稿', '外部正文')
        invalid = [dict(content_form_id=None), dict(scope='creator', creator_id=None),
            dict(scope='creator', creator_id=c['id']), dict(creator_id=self.c['id']),
            dict(source_script_id=s['id'], source_version_id=s['current_version_id'], body=''),
            dict(source_script_id=self.script['id'], source_version_id=s['current_version_id'], body=''),
            dict(body='a' * 6001), dict(guidance=4), dict(guidance='a' * 2001), dict(enabled='false')]
        for extra in invalid:
            with self.subTest(extra=list(extra)), self.assertRaises(ValidationError):
                self.save(**extra)

    def test_selection_is_bounded_with_precise_creator_scope_first(self):
        for i in range(4): self.save(title=f'形式样稿{i}')
        creator = self.save(scope='creator', creator_id=self.c['id'])
        selected = self.store.snapshot(self.script['id'])['style_references']
        self.assertEqual(len(selected), 3)
        self.assertEqual(selected[0]['id'], creator['id'])
        self.assertTrue(all(r['match_basis'] for r in selected))

    def test_agent_gets_frozen_examples_and_records_actual_style_evidence(self):
        ref = self.save()
        run = self.store.create_run(self.script['id'], 'review', 'test', skill_ids=[], instruction='根据样稿改写开场', dialogue=True)
        self.store.save_style_reference(ref['id'], dict(ref, base_version_id=ref['version_id'], body='之后的新样稿'))
        calls = []
        def complete(provider, system, prompt, images=None):
            calls.append((system, prompt)); return review_answer('参考「通勤分享样稿」的具体动作开场，保留第一人称表达。')
        agent = Agent(self.store)
        try:
            with patch('agent.Provider.complete', new=complete): agent.execute(run['id'], {})
        finally: agent.pool.shutdown(wait=True)
        self.assertEqual(len(calls), 1)
        self.assertIn(ref['body'], calls[0][1]); self.assertNotIn('之后的新样稿', calls[0][1])
        self.assertIn('不能搬用', calls[0][0]); self.assertIn('样稿名称', calls[0][0])
        saved = self.store.run(run['id'])
        self.assertEqual(saved['status'], 'completed')
        evidence = json.loads(next(s['content'] for s in saved['steps'] if s['stage'] == '风格参考'))
        self.assertEqual(evidence[0]['version_id'], ref['version_id'])
        self.assertIn('已匹配 1 份认可样稿', [a['label'] for a in saved['activity']])
        self.assertNotIn(ref['body'],str(saved['activity']))
        self.assertEqual(len(self.store.script(self.script['id'])['versions']), 1)

    def test_empty_scope_records_a_miss_only_when_matching_was_enabled(self):
        other_form = self.save(content_form_id=self.f2['id'])
        agent = Agent(self.store)
        self.addCleanup(agent.pool.shutdown,wait=True)
        for enabled,task,expected_miss in ((True,'帮我梳理结构',False),
                                           (True,'对照样稿，帮我梳理结构',True),
                                           (False,'对照样稿，帮我梳理结构',False)):
            with self.subTest(enabled=enabled,task=task):
                run = self.store.create_run(self.script['id'],'review','test',skill_ids=[],instruction=task,
                                            dialogue=True,use_project_memory=enabled)
                with patch('agent.Provider.complete',return_value='分为两段。') as model:
                    agent.execute(run['id'],{})
                saved = self.store.run(run['id'])
                self.assertEqual(saved['status'],'completed',saved['error'])
                self.assertNotIn(other_form['body'],str(model.call_args_list))
                labels = [a['label'] for a in saved['activity']]
                self.assertEqual('未匹配到适用的认可样稿' in labels,expected_miss)
                self.assertFalse(any('已匹配' in s and '样稿' in s for s in labels))


class StyleReferenceHttpTests(unittest.TestCase):
    def test_save_read_and_project_export(self):
        with tempfile.TemporaryDirectory() as folder:
            http = make_server(0, Path(folder), seed=False)
            thread = threading.Thread(target=http.serve_forever, daemon=True); thread.start()
            def request(path, data=None):
                req = urllib.request.Request(f'http://127.0.0.1:{http.server_port}'+path,
                    json.dumps(data).encode() if data is not None else None,
                    {'Content-Type':'application/json', 'X-Workbench-Token':http.token})
                with urllib.request.urlopen(req) as response: return json.load(response)
            try:
                p = http.store.create_project('项目'); c = http.store.create_creator(p['id'], '达人')
                ref = request('/api/style-references', dict(project_id=p['id'], scope='creator', creator_id=c['id'],
                    title='示例', body='认可的正文', guidance='保留简短口语'))
                self.assertEqual(request('/api/state')['style_references'][0]['id'], ref['id'])
                self.assertEqual(request('/api/export?project='+p['id'])['style_references'][0]['body'], '认可的正文')
            finally:
                http.shutdown(); http.server_close(); http.agent.pool.shutdown(wait=True); thread.join()


if __name__ == '__main__': unittest.main()
