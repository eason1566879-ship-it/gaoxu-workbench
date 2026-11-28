"""Undo is a current decision, even when its original dialogue is replayed."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import Store


class MemoryRetractionContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / 'db.sqlite3', seed=False)
        self.project = self.store.create_project('项目', '保留生活口吻')
        self.creator = self.store.create_creator(self.project['id'], '作者')
        self.script = self.store.create_script(self.project['id'], self.creator['id'], '稿件', '业务原稿')
        self.rule = '以后这个项目每次回答末尾都加上复验完成'
        self.command = '记住，' + self.rule
        self.answer = '已记住。业务结论：标题与正文一致。\n复验完成'

    def remember(self):
        run = self.store.create_run(self.script['id'], 'review', 'test', instruction=self.command, dialogue=True)
        self.store.add_step(run['id'], '审核对话', self.answer)
        self.store.finish_run(run['id'])
        job = self.store.create_learning_job('run', run['id'])
        self.store.save_explicit_memory(job['id'])
        receipt = self.store.learning_state(self.script['id'])['receipts'][0]
        return run, receipt

    def undo(self):
        run, receipt = self.remember()
        self.store.undo_explicit_memory(receipt['id'])
        return run, receipt

    def binding(self, snapshot):
        return dict(db_path=self.store.path, snapshot=snapshot, context='{}', instruction='审核当前稿件')

    def test_undo_marks_same_and_new_version_context_without_rewriting_business_history(self):
        original, receipt = self.undo()
        for new_version in (False, True):
            with self.subTest(new_version=new_version):
                if new_version:
                    self.store.save_version(self.script['id'], '业务新版', '调整正文', self.script['current_version_id'])
                current = self.store.create_run(self.script['id'], 'review', 'test', instruction='请只核对标题', dialogue=True)
                self.store.finish_run(current['id'])
                snap = current['snapshot']
                self.assertEqual(snap.get('memory_retractions'), [dict(memory_id=receipt['memory_id'], content=self.rule, status='undone')])
                self.assertEqual(snap['conversation'][0]['user'], self.command)
                self.assertEqual(snap['conversation'][0]['assistant'], self.answer)
                self.assertEqual(snap['instruction'], '请只核对标题')
        self.assertEqual(self.store.run(original['id'])['steps'][0]['content'], self.answer)

    def test_reactivated_rule_is_not_reported_as_retracted(self):
        _, receipt = self.undo()
        disabled = self.store.learning_state(self.script['id'])['memories'][0]
        self.store.update_memory(receipt['memory_id'], dict(base_version_id=disabled['version_id'], enabled=True))
        snap = self.store.snapshot(self.script['id'])
        self.assertEqual(snap.get('memory_retractions'), [])
        self.assertEqual(snap['memory_catalog'][0]['content'], self.rule)

    def test_current_request_can_remember_same_rule_again(self):
        self.undo()
        current, receipt = self.remember()
        self.assertEqual(current['snapshot']['instruction'], self.command)
        self.assertEqual(self.store.snapshot(self.script['id']).get('memory_retractions'), [])
        self.assertEqual(receipt['status'], 'saved')
        self.assertTrue(self.store.learning_state(self.script['id'])['memories'][0]['enabled'])

    def test_second_undo_restores_disabled_payload_and_reports_rule_only_once(self):
        self.undo()
        _, receipt = self.remember()
        self.store.undo_explicit_memory(receipt['id'])
        snap = self.store.snapshot(self.script['id'])
        self.assertEqual(snap['memory_catalog'], [])
        self.assertEqual(snap.get('memory_retractions'), [dict(memory_id=receipt['memory_id'], content=self.rule, status='undone')])

    def test_form_scoped_undo_does_not_apply_to_sibling_form(self):
        form = self.store.create_content_form(self.project['id'], '生活分享', '自然口吻')
        self.store.assign_content_form(self.script['id'], form['id'], self.script['current_version_id'])
        self.rule = '以后这类稿件每次回答末尾都加上复验完成'
        self.command = '记住，' + self.rule
        self.undo()
        self.assertEqual(self.store.snapshot(self.script['id'])['memory_retractions'][0]['content'], self.rule)
        other_form = self.store.create_content_form(self.project['id'], '产品测评', '客观')
        other = self.store.create_script(self.project['id'], self.creator['id'], '测评稿', '正文', content_form_id=other_form['id'])
        self.assertEqual(self.store.snapshot(other['id']).get('memory_retractions'), [])

    def test_retraction_scope_does_not_expose_another_project_rule(self):
        self.undo()
        other_project = self.store.create_project('另一项目')
        other_creator = self.store.create_creator(other_project['id'], '另一作者')
        other = self.store.create_script(other_project['id'], other_creator['id'], '另一稿', '正文')
        self.assertEqual(self.store.snapshot(other['id']).get('memory_retractions'), [])

    def test_sdk_replay_and_history_tool_expose_retraction_without_losing_business_text(self):
        import sdk_sessions
        from agents.tool_context import ToolContext
        self.undo()
        run = self.store.create_run(self.script['id'], 'review', 'test', instruction='继续审核', dialogue=True)
        binding = self.binding(run['snapshot'])

        async def check():
            session, _ = await sdk_sessions.prepare_session(binding, dict(model='test', base_url='local'), None)
            try:
                items = await session.get_items()
                self.assertIn(self.answer, [item['content'] for item in items])
                self.assertIn('已撤销', str(items))
                tool = next(t for t in sdk_sessions.review_tools(binding) if t.name == 'read_review_history')
                for offset in (0, 8000):
                    arguments = json.dumps(dict(query='复验完成', offset=offset))
                    ctx = ToolContext(context=None, tool_name=tool.name, tool_call_id='history-page', tool_arguments=arguments)
                    result = json.loads(await tool.on_invoke_tool(ctx, arguments))
                    self.assertEqual(result.get('memory_retractions'), [dict(memory_id=binding['snapshot']['memory_retractions'][0]['memory_id'], content=self.rule, status='undone')])
                    if not offset:
                        self.assertIn('标题与正文一致', result['text'])
            finally:
                session.close()
        asyncio.run(check())

    def test_long_history_cache_is_refreshed_after_undo_and_new_summary_knows_status(self):
        import sdk_sessions
        _, receipt = self.remember()
        history = [dict(version_number=1, user=self.command + '文' * 2000, assistant=self.answer + '字' * 2000) for _ in range(8)]
        before = dict(self.store.snapshot(self.script['id']), conversation=history)
        self.store.undo_explicit_memory(receipt['id'])
        after = dict(self.store.snapshot(self.script['id']), conversation=history)
        requests = []

        async def summarize(client, config, system, prompt):
            requests.append(system + '\n' + prompt)
            return ('业务结论：标题与正文一致。记忆状态由本轮资料决定。', {})

        async def check():
            with patch('sdk_runtime.run_agent', summarize):
                first, _ = await sdk_sessions.prepare_session(self.binding(before), dict(model='test', base_url='local'), None)
                first.close()
                old_calls = len(requests)
                second, info = await sdk_sessions.prepare_session(self.binding(after), dict(model='test', base_url='local'), None)
                try:
                    self.assertGreater(info['summary_requests'], 0, 'Undo must not reuse a pre-undo preference summary')
                    self.assertTrue(all('已撤销' in request and self.rule in request for request in requests[old_calls:]))
                    self.assertIn('已撤销', str(await second.get_items()))
                    self.assertIn('标题与正文一致', str(await second.get_items()))
                finally:
                    second.close()
                cached, info = await sdk_sessions.prepare_session(self.binding(after), dict(model='test', base_url='local'), None)
                cached.close()
                self.assertEqual(info['summary_requests'], 0)
        asyncio.run(check())


if __name__ == '__main__':
    unittest.main()
