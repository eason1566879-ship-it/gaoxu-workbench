import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core import Store
from domain import Conflict, ValidationError


class ReviewWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'test.db', seed=False)
        self.project = self.store.create_project('项目', '保留达人口吻')
        self.creator = self.store.create_creator(self.project['id'], '作者')
        self.script = self.store.create_script(self.project['id'], self.creator['id'], '稿件', '原文')
        self.sid = self.script['id']
        self.base = self.script['current_version_id']

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, body='原文', **kw):
        package = dict(body=body, source=dict(kind='file', name='稿件.docx', imported_at=kw.pop('time', '2026-11-04')))
        return self.store.capture_review_read(self.sid, package, self.current(), **kw)

    def current(self):
        return self.store.script(self.sid)['current_version_id']

    def completed(self):
        run = self.store.create_run(self.sid, 'review', 'test', instruction='审稿', dialogue=True, base_version_id=self.current())
        self.store.add_step(run['id'], '审核对话', '建议修改第二段，保留开场。')
        self.store.finish_run(run['id'])
        return run

    def test_unchanged_read_logs_every_attempt_without_duplicate_snapshot_or_version(self):
        first = self.read()
        adopted = self.store.adopt_review_read(self.sid, first['id'], self.current())
        second = self.read(time='2026-11-05')
        self.store.adopt_review_read(self.sid, second['id'], self.current())
        state = self.store.review_workflow(self.sid)
        self.assertEqual(len(state['reads']), 2)
        self.assertEqual(first['snapshot_id'], second['snapshot_id'])
        self.assertEqual(len(self.store.script(self.sid)['versions']), 1)
        self.assertFalse(adopted['changed'])

    def test_changed_sheet_read_keeps_coordinates_and_previous_snapshot(self):
        package = dict(sheets=[dict(name='脚本', start_row=13, start_col=2, rows=[['口播'], ['旧内容']])], source=dict(kind='file', name='脚本.xlsx'))
        first = self.store.capture_review_read(self.sid, package, self.current())
        self.store.adopt_review_read(self.sid, first['id'], self.current())
        package['sheets'][0]['rows'][1][0] = '新内容'
        second = self.store.capture_review_read(self.sid, package, self.current())
        self.assertIn('B14', json.dumps(second['changes'], ensure_ascii=False))
        self.assertIn('旧内容', json.dumps(second['changes'], ensure_ascii=False))
        self.store.adopt_review_read(self.sid, second['id'], self.current())
        self.assertEqual(self.store.script(self.sid)['versions'][-1]['package']['sheets'][0]['rows'][1][0], '新内容')

    def test_read_does_not_change_manuscript_and_stale_adoption_is_rejected(self):
        read = self.read('远端新稿')
        self.assertEqual(self.current(), self.base)
        self.store.save_version(self.sid, '本地修改', '人工编辑', self.base)
        with self.assertRaises(Conflict):
            self.store.adopt_review_read(self.sid, read['id'], self.base)
        self.assertEqual(len(self.store.review_workflow(self.sid)['reads']), 1)

    def test_layout_only_refresh_keeps_both_versions_and_does_not_report_text_changes(self):
        from review_workflow import content_value
        source = dict(kind='feishu',url='https://test.feishu.cn/sheets/abc',sheet_id='one',range='one!A1:C2')
        def adopt(rows, layout=None, **coverage):
            sheet = dict(name='脚本', rows=rows, layout=layout or {})
            return self.store.capture_review_read(self.sid, dict(sheets=[sheet], source=dict(source, **coverage)), self.current(), adopt=True)
        first = adopt([['脚本'], ['字幕']])
        layout = dict(merges=[[0,0,1,3]], widths={'1':205}, cells={'1,0':{'color':'#FF0000'}})
        rows = [['脚本','',''], ['字幕','','']]
        second = adopt(rows,layout)
        self.assertTrue(second['layout_only'])
        versions = self.store.script(self.sid)['versions']
        self.assertEqual(versions[-2]['id'], first['version_id'])
        self.assertNotIn('layout', versions[-2]['package']['sheets'][0])
        self.assertEqual(versions[-1]['package']['sheets'][0]['layout'], layout)
        self.assertEqual(content_value(versions[-2]['package']), content_value(versions[-1]['package']))
        self.assertEqual(versions[-1]['note'], '仅更新表格排版')
        self.assertEqual(self.store.review_read(self.sid, second['read_id'])['changes'], [])
        same = adopt([['脚本'], ['字幕']], layout_partial='1')
        self.assertFalse(same['changed'])
        self.assertEqual(same['version_id'], second['version_id'])
        partial = adopt(rows, {'widths':{'1':225}}, layout_partial='cells,merges')
        self.assertTrue(partial['layout_only'])
        self.assertEqual(self.store.script(self.sid)['versions'][-1]['package']['sheets'][0]['layout'], dict(layout, widths={'1':225}))
        cleared = adopt(rows)
        self.assertTrue(cleared['layout_only'])
        self.assertNotIn('layout', self.store.script(self.sid)['versions'][-1]['package']['sheets'][0])
        adopt(rows,layout)
        changed = adopt([['脚本'], ['新的字幕']], layout_partial='1')
        self.assertFalse(changed['layout_only'])
        self.assertNotIn('layout', self.store.script(self.sid)['versions'][-1]['package']['sheets'][0])

    def test_archive_is_immutable_revision_and_not_client_approval(self):
        run = self.completed()
        first = self.store.confirm_review_opinion(self.sid, self.current(), run['id'], '第二段修改，其余保留。')
        second = self.store.confirm_review_opinion(self.sid, self.current(), run['id'], '第二段只改一句。', first['id'])
        self.assertEqual(second['revision'], 2)
        self.assertNotEqual(self.store.script(self.sid)['status'], 'approved')
        self.assertEqual(len(self.store.script(self.sid)['versions']), 1)
        with self.store.db(True) as c, self.assertRaises(sqlite3.IntegrityError):
            c.execute('UPDATE review_opinions SET text=? WHERE id=?', ('覆盖', first['id']))
        with self.assertRaises(Conflict):
            self.store.confirm_review_opinion(self.sid, self.current(), run['id'], '旧窗口', first['id'])

    def test_wrong_script_and_stale_answer_cannot_be_confirmed(self):
        run = self.completed()
        other = self.store.create_script(self.project['id'], self.creator['id'], '另一稿', '另一稿')
        with self.assertRaises(ValidationError):
            self.store.confirm_review_opinion(other['id'], other['current_version_id'], run['id'], '不能跨稿')
        self.store.save_version(self.sid, '新版本', '修改', self.base)
        with self.assertRaises(Conflict):
            self.store.confirm_review_opinion(self.sid, self.base, run['id'], '旧稿意见')

    def test_next_review_has_confirmed_baseline_changes_and_unconfirmed_comments(self):
        read = self.read(comments=[dict(external_id='c1', text='客户希望改开头', resolved=True)])
        self.store.adopt_review_read(self.sid, read['id'], self.current())
        run = self.completed()
        opinion = self.store.confirm_review_opinion(self.sid, self.current(), run['id'], '保留开场，改第二段。')
        self.store.save_version(self.sid, '改了第二段', '新稿', self.current())
        next_run = self.store.create_run(self.sid, 'review', 'test', instruction='复核', dialogue=True, base_version_id=self.current())
        context = next_run['snapshot']['review_workflow']
        self.assertEqual(context['confirmed_opinion']['id'], opinion['id'])
        self.assertIn('改了第二段', json.dumps(context['changes_since_confirmation'], ensure_ascii=False))
        self.assertFalse(context['source_comments_are_confirmed'])
        self.assertIn('客户希望改开头', str(context['source_comments']))

    def test_confirmed_opinion_replaces_old_chat_context_and_comments_exclude_raw(self):
        read = self.read(comments=[dict(text='来源意见', raw=dict(unneeded='large remote payload'))])
        self.store.adopt_review_read(self.sid, read['id'], self.current())
        run = self.completed()
        self.store.confirm_review_opinion(self.sid, self.current(), run['id'], '以这份确认为准。')
        next_run = self.store.create_run(self.sid, 'review', 'test', instruction='继续', dialogue=True, base_version_id=self.current())
        self.assertEqual(next_run['snapshot']['conversation'], [])
        self.assertNotIn('raw', next_run['snapshot']['review_workflow']['source_comments'][0])

    def test_source_history_excludes_local_metadata_edits_and_adoption_preserves_them(self):
        read = self.read()
        self.store.adopt_review_read(self.sid, read['id'], self.current())
        package = self.store.script(self.sid)['versions'][-1]['package']
        package.update(publish_title='本地调整的标题', cover_text='本地封面说明', content_type='image')
        self.store.save_package(self.sid, package, '本地调整', self.current())
        again = self.read()
        self.assertTrue(again['unchanged'])
        self.assertEqual(again['snapshot_id'], read['snapshot_id'])
        self.store.adopt_review_read(self.sid, again['id'], self.current())
        adopted = self.store.script(self.sid)['versions'][-1]['package']
        self.assertEqual(adopted['publish_title'], '本地调整的标题')
        self.assertEqual(adopted['cover_text'], '本地封面说明')
        self.assertEqual(adopted['content_type'], 'image')


if __name__ == '__main__':
    unittest.main()
