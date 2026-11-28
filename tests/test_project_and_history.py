import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from core import Store
from domain import EditConflict, ProjectConflict, ValidationError


class ProjectAndHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / 'workbench.sqlite3', seed=False)
        self.project = self.store.create_project('项目', '原要求')

    def test_project_windows_merge_independent_fields_and_report_conflicts(self):
        p = self.project
        self.store.update_project(p['id'], '新项目名', '原要求', base=p)
        self.store.update_project(p['id'], '项目', '新要求', base=p)
        current = self.store.state()['projects'][0]
        self.assertEqual((current['name'], current['brief']), ('新项目名', '新要求'))
        with self.assertRaises(ProjectConflict) as raised:
            self.store.update_project(p['id'], '项目', '另一要求', base=p)
        self.assertEqual(raised.exception.fields, ['brief'])
        self.assertEqual(raised.exception.current['brief'], '新要求')
        self.assertEqual(self.store.state()['projects'][0], current)

    def test_project_from_an_older_release_keeps_brief_and_creation_receipt(self):
        project = self.store.create_project('旧项目', '旧要求', request_id='create')
        old_intent = ['旧项目', '旧要求', 1, 0]
        old_hash = hashlib.sha256(json.dumps(old_intent, ensure_ascii=False).encode()).hexdigest()
        with self.store.db(True) as db:
            db.execute('ALTER TABLE projects ADD COLUMN auto_run INTEGER NOT NULL DEFAULT 0')
            db.execute('UPDATE projects SET auto_run=1 WHERE id=?', (project['id'],))
            db.execute('UPDATE project_submissions SET fingerprint=? WHERE request_id=?', (old_hash, 'create'))
        upgraded = Store(self.store.path, seed=False)
        replay = upgraded.create_project('旧项目', '旧要求', request_id='create')
        self.assertEqual((replay['id'], replay['brief']), (project['id'], '旧要求'))
        self.assertNotIn('auto_run', replay)

    def test_long_written_briefs_keep_the_last_requirement_on_create_and_edit(self):
        brief = '长' * 100000 + '末尾要求'
        project = self.store.create_project('长 Brief', brief)
        self.assertEqual(project['brief'], brief)
        self.store.update_project(project['id'], project['name'], brief + '已更新', base=project)
        saved = next(item for item in self.store.state()['projects'] if item['id'] == project['id'])
        self.assertEqual(saved['brief'], brief + '已更新')

    def test_creator_and_content_form_windows_preserve_other_fields_and_reject_conflicts(self):
        p = self.project['id']
        creator = self.store.create_creator(p, '原达人', '视频号', '原要求')
        self.store.update_creator(creator['id'], '原达人', '视频号', '保留禁语', creator)
        self.store.update_creator(creator['id'], '新达人', '视频号', '原要求', creator)
        saved = self.store.state()['creators'][0]
        self.assertEqual((saved['name'],saved['notes']), ('新达人','保留禁语'))
        with self.assertRaises(EditConflict) as error:
            self.store.update_creator(creator['id'], '原达人', '视频号', '另一禁语', creator)
        self.assertEqual(error.exception.fields,['notes'])
        form = self.store.create_content_form(p,'测评','原标准')
        self.store.update_content_form(form['id'],'测评','列出条件',form)
        saved = self.store.update_content_form(form['id'],'开箱测评','原标准',form)
        self.assertEqual((saved['name'],saved['brief']),('开箱测评','列出条件'))
        with self.assertRaises(EditConflict) as error:
            self.store.update_content_form(form['id'],'测评','另一标准',form)
        self.assertEqual(error.exception.fields,['brief'])

    def test_recent_summary_full_export_and_immutable_dialogue_window(self):
        p = self.project
        creator = self.store.create_creator(p['id'], '作者')
        script = self.store.create_script(p['id'], creator['id'], '原稿', '稿件正文')
        sid = script['id']
        ids = []
        for i in range(23):
            run = self.store.create_run(sid, 'review', 'local', instruction=f'问题{i}', dialogue=True)
            self.store.add_step(run['id'], '审核对话', f'回答{i}')
            self.store.finish_run(run['id'])
            ids.append(run['id'])
        with self.store.db() as c:
            last = json.loads(c.execute('SELECT snapshot FROM runs WHERE id=?', (ids[-1],)).fetchone()[0])
            self.assertNotIn('conversation', last)
            self.assertEqual(last['history_window']['through'], ids[-2])
        summaries = self.store.script(sid, compact=True)['runs']
        self.assertEqual(sum(r['older_messages'] for r in summaries), 3)
        self.assertFalse(summaries[-1]['steps'])
        self.assertTrue(all('conversation' not in r['snapshot'] for r in summaries))
        self.assertEqual(self.store.script(sid, compact=True, all_messages=True)['runs'][-1]['steps'][0]['content'], '回答0')
        history = self.store.run(ids[3])['snapshot']['conversation']
        self.assertEqual([h['assistant'] for h in history], ['回答0', '回答1', '回答2'])
        self.assertEqual(self.store.script(sid)['runs'][0]['snapshot']['conversation'][-1]['assistant'], '回答21')

    def test_failed_prose_rewrite_is_visible_and_reusable_only_in_new_dialogue_windows(self):
        from core import REVIEW_FORMAT_ERROR
        p = self.project['id']
        author = self.store.create_creator(p, '作者')
        sid = self.store.create_script(p, author['id'], '测试稿件', '稿件正文')['id']
        run = self.store.create_run(sid, 'review', 'local', instruction='第一篇文章，优化一下', dialogue=True)
        rid = run['id']
        self.store.add_step(rid, '审稿结构化草稿', '  ## 新标题\n改写后的第一篇。 ')
        self.store.finish_run(rid, REVIEW_FORMAT_ERROR)
        new_turn = self.store.create_run(sid, 'review', 'local', instruction='接着缩短', dialogue=True)
        for entry in (self.store.run(rid), self.store.script(sid, compact=True)['runs'][1]):
            self.assertEqual(entry['status'], 'failed')
            self.assertEqual(entry['error'], REVIEW_FORMAT_ERROR)
            self.assertTrue(entry['dialogue_draft'])
            self.assertEqual(entry['recovered_answer'], '## 新标题\n改写后的第一篇。')
        self.assertEqual(new_turn['snapshot']['conversation'][-1]['assistant'], self.store.run(rid)['recovered_answer'])
        with self.store.db(True) as c:
            c.execute("""UPDATE runs SET snapshot=json_remove(snapshot,'$.history_window.include_recovered_drafts')
                         WHERE id=?""", (new_turn['id'],))
        self.assertEqual(self.store.run(new_turn['id'])['snapshot']['conversation'], [])
        self.store.finish_run(new_turn['id'])
        for i in range(20):
            next_run = self.store.create_run(sid, 'review', 'local', instruction=f'后续{i}')
            self.store.finish_run(next_run['id'])
        self.assertNotIn('recovered_answer', self.store.script(sid, compact=True)['runs'][-1])
        visible = self.store.script(sid, compact=True, all_messages=True)['runs'][-1]
        self.assertTrue(visible['recovered_answer'])
        self.assertEqual(visible['steps'], [])
        for hidden in ('context_erased', 'legacy_private_reply'):
            with self.store.db(True) as c:
                c.execute("UPDATE runs SET snapshot=json_set(snapshot,?,1) WHERE id=?", ('$.'+hidden,rid))
            self.assertNotIn('recovered_answer', self.store.run(rid))
            self.assertNotIn('recovered_answer', self.store.script(sid, compact=True, all_messages=True)['runs'][-1])
            next_run = self.store.create_run(sid, 'review', 'local', instruction='接着修改', dialogue=True)
            self.assertEqual(next_run['snapshot']['conversation'], [])
            self.store.finish_run(next_run['id'])
            with self.store.db(True) as c:
                c.execute("UPDATE runs SET snapshot=json_remove(snapshot,?) WHERE id=?", ('$.'+hidden,rid))

    def test_recovered_reading_answer_appears_in_chat_and_new_history_only(self):
        from core import REVIEW_FORMAT_ERROR
        project_id = self.project['id']
        author = self.store.create_creator(project_id, '作者')
        script = self.store.create_script(project_id, author['id'], '原稿', '稿件正文')
        sid = script['id']
        question = '看下这篇文章的主要内容结构'
        reply = '## 文章结构\n开头写通勤场景，中间展开使用经过，结尾回到感受。'
        def turn():
            return self.store.create_run(sid, 'review', 'local', instruction=question, dialogue=True)['id']
        recovered = turn()
        self.store.add_step(recovered, '审稿结构化草稿', reply)
        self.store.finish_run(recovered, REVIEW_FORMAT_ERROR)
        for view in (self.store.run(recovered), self.store.script(sid, compact=True)['runs'][0]):
            self.assertEqual(view['recovered_answer'], reply)
            self.assertTrue(view['dialogue_answer'])
            self.assertEqual(view['status'], 'failed')
            self.assertNotIn('dialogue_draft', view)
        failed = turn()
        self.store.add_step(failed, '审稿结构化草稿', reply)
        self.store.finish_run(failed, '网络连接中断')
        self.assertNotIn('recovered_answer', self.store.run(failed))
        following = turn()
        history = self.store.run(following)['snapshot']['conversation']
        self.assertEqual([(h['user'], h['assistant']) for h in history], [(question, reply)])
        with self.store.db(True) as c:
            c.execute("UPDATE runs SET snapshot=json_remove(snapshot,'$.history_window.include_recovered_readings') WHERE id=?", (following,))
        self.assertEqual(self.store.run(following)['snapshot']['conversation'], [])
        self.store.add_step(following, '审稿结构化结果', json.dumps(dict(kind='answer', answer=reply)))
        self.store.add_step(following, '审核对话', reply)
        self.store.finish_run(following)
        detail = self.store.script(sid, compact=True)
        self.assertTrue(detail['runs'][0]['dialogue_answer'])
        self.assertEqual(detail['status'], script['status'])
        self.assertEqual(detail['review_workflow']['queue']['code'], 'draft')
        with self.assertRaisesRegex(ValidationError, '稿件问答'):
            self.store.confirm_review_opinion(sid, script['current_version_id'], following, '当作反馈')

    def test_rewrite_result_kind_controls_confirmation_and_keeps_previous_review_available(self):
        p = self.project['id']
        author = self.store.create_creator(p, '作者')
        script = self.store.create_script(p, author['id'], '测试稿件', '稿件正文')
        sid = script['id']
        def finish(kind):
            run = self.store.create_run(sid,'review','local',instruction='请润色第一篇',dialogue=True)
            self.store.add_step(run['id'],'审稿结构化结果',json.dumps(dict(kind=kind)))
            self.store.add_step(run['id'],'审核对话','当前回答')
            self.store.finish_run(run['id'])
            return run['id']
        draft = finish('answer')
        self.assertEqual(self.store.review_workflow(sid)['queue']['code'],'draft')
        self.assertTrue(self.store.script(sid,compact=True)['runs'][0]['dialogue_draft'])
        with self.assertRaisesRegex(ValidationError,'改稿草案'):
            self.store.confirm_review_opinion(sid,script['current_version_id'],draft,'人工意见')
        graded = finish('review')
        draft = finish('answer')
        self.assertEqual(self.store.review_workflow(sid)['queue']['run_id'],graded)
        self.assertNotIn('dialogue_draft',self.store.run(graded))
        self.assertTrue(self.store.run(draft)['dialogue_draft'])
        self.assertTrue(self.store.confirm_review_opinion(sid,script['current_version_id'],graded,'人工意见'))
