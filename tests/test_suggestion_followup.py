import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from agent import Agent, Provider
from core import Store
from feishu_suggestions import suggestion


class SuggestionFollowupTests(unittest.TestCase):
    prior = '标题：沿着湖边走\n正文：周末到湖边走走，先找一处树荫歇脚。\n木栈道尽头有一片芦苇。\n话题：#周末散步'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / 'test.db', seed=False)
        self.project = self.store.create_project('示例')
        self.creator = self.store.create_creator(self.project['id'], '作者')
        self.doc_number = 0

    def written_draft(self, article=1):
        self.doc_number += 1
        doc = f'LocalDoc{self.doc_number}'
        original = '湖边有一条小路。' if article is None else '1.标题：湖边的小路\n湖边有一条小路。\n2.标题：山间小道\n听见了鸟叫。'
        source = dict(kind='feishu', url=f'https://example.feishu.cn/docx/{doc}')
        script = self.store.create_script(self.project['id'], self.creator['id'], doc, original,
                                          dict(body=original, source=source))
        sid = script['id']
        run = self.turn(sid, '把这篇改写成完整稿件' if article is None else '改写第1篇')
        self.store.add_step(run['id'], '审核对话', self.prior)
        self.store.finish_run(run['id'])
        heading = '建议稿' if article is None else '第1篇 · 建议稿'
        draft = dict(article=article, heading=heading, text=self.prior)
        blocks = {doc: dict(block_id=doc, children=[])}
        for index, line in enumerate(original.splitlines()):
            key = f'p{index}'
            blocks[doc]['children'].append(key)
            blocks[key] = dict(block_id=key, parent_id=doc, text=dict(elements=[dict(text_run=dict(content=line))]))
        reader = Mock()
        reader.create_suggestion_blocks.return_value = (2, ['heading-block', 'body-block'])
        result = suggestion(self.store, reader, doc, 1, 'fixture', blocks, [], draft,
                            dict(script_id=sid, run_id=run['id'], confirmed=True, revision_id=1), lambda _: None, True)
        self.assertEqual(result['written'], 1)
        return script, run, draft

    def turn(self, sid, message='开头短一点', **options):
        return self.store.create_run(sid, 'review', 'fixture', instruction=message, dialogue=True, **options)

    def test_continue_from_saved_article_and_request_complete_copy(self):
        script, _, draft = self.written_draft()
        follow = self.turn(script['id'])
        self.assertEqual(follow['snapshot'].get('suggestion_followup'), draft)
        revised = self.prior.replace('周末到湖边走走，先找一处树荫歇脚。', '周末去湖边。')
        agent = Agent(self.store)
        self.addCleanup(agent.pool.shutdown, wait=True)
        with patch.object(Provider, 'complete', return_value=revised) as model:
            agent.execute(follow['id'], dict(api_key=''))
        saved = self.store.run(follow['id'])
        self.assertEqual(saved['status'], 'completed', saved['error'])
        self.assertTrue(saved.get('dialogue_draft'))
        model.assert_called_once()
        system, prompt, *_ = model.call_args.args
        self.assertIn('完整', system)
        self.assertIn('建议稿', system)
        self.assertIn('suggestion_followup', prompt)
        self.assertIn('木栈道尽头有一片芦苇。', prompt)
        self.assertIn('开头短一点', prompt)
        self.assertEqual(next(s['content'] for s in saved['steps'] if s['stage'] == '审核对话'), revised)
        self.assertEqual(self.store.script(script['id'])['current_version_id'], script['current_version_id'])

    def test_whole_document_and_another_article(self):
        script, _, draft = self.written_draft(article=None)
        self.assertEqual(self.turn(script['id'])['snapshot'].get('suggestion_followup'), draft)
        script, _, _ = self.written_draft()
        self.assertFalse(self.turn(script['id'], '第2篇开头短一点')['snapshot'].get('suggestion_followup'))

    def test_finalize_keeps_latest_scoped_cross_model_draft_and_later_changes(self):
        script, _, draft = self.written_draft()
        sid = script['id']
        for user, answer in [('改写第2篇', '只属于另一篇的回复'), ('改写第1篇', self.prior.replace('木栈道', '石桥')),
                             ('结尾换成“下次还会来”', '下次还会来。')]:
            turn = self.store.create_run(sid, 'review', 'model-b', instruction=user, dialogue=True)
            self.store.add_step(turn['id'], '审核对话', answer)
            self.store.finish_run(turn['id'])
        last = self.store.create_run(sid, 'review', 'model-c', instruction='结合对话整理最终稿', dialogue=True)
        history = self.store.final_revision_history(last['snapshot'])
        self.assertEqual(last['snapshot']['final_draft_article'], 1)
        self.assertNotIn('只属于另一篇', str(history))
        self.assertEqual([turn['assistant'] for turn in history if turn.get('final_working_copy')],
                         [self.prior.replace('木栈道', '石桥')])
        self.assertEqual(history[-1]['assistant'], '下次还会来。')
        for override in [dict(use_history=False), dict(context_erased=True), dict(legacy_private_reply=True)]:
            self.assertEqual(self.store.final_revision_history(dict(last['snapshot'], **override)), [])

    def test_refresh_carries_same_article_and_protects_new_source_edits(self):
        for edited in (False, True):
            with self.subTest(edited=edited):
                script, _, draft = self.written_draft()
                sid = script['id']
                version = self.store.script(sid)['versions'][0]
                body = version['content'].replace('听见了鸟叫。', '山间隐约听见了鸟叫。')
                if edited:
                    body = body.replace('湖边有一条小路。', '湖边有一条刚修好的小路。')
                # This is how a Feishu refresh includes the separately written suggestion.
                body = body.replace('2.标题', draft['heading'] + '\n' + draft['text'] + '\n2.标题')
                self.store.save_version(sid, body, 'refresh', version['id'])
                final = self.turn(sid, '结合本次对话，整理这篇稿件的最终稿。')
                snap = final['snapshot']
                self.assertEqual(snap.get('final_draft_article'), 1)
                history = self.store.final_revision_history(snap)
                self.assertEqual(len(history), 1)
                self.assertEqual(bool(history[0].get('final_working_copy')), not edited)

    def test_unsettled_hidden_and_incomplete_records_are_excluded(self):
        for field in ('pending', 'body_id', 'heading_id', 'context_erased', 'legacy_private_reply'):
            with self.subTest(field=field):
                script, run, _ = self.written_draft()
                with self.store.db(True) as c:
                    if field in ('context_erased', 'legacy_private_reply'):
                        c.execute('UPDATE runs SET snapshot=json_set(snapshot,?,1) WHERE id=?',
                                  ('$.' + field, run['id']))
                    else:
                        c.execute(f'UPDATE feishu_suggestion_sections SET {field}=? WHERE run_id=?',
                                  (json.dumps(dict(revision=2)) if field == 'pending' else None, run['id']))
                self.assertFalse(self.turn(script['id'])['snapshot'].get('suggestion_followup'))

    def test_history_and_request_scope_are_respected(self):
        for message, options in [('只给我一句开头', {}), ('给我三个标题', {}), ('开头怎么优化？', {}),
                                 ('给我一句补钙广告语', {}), ('开头短一点', {'use_history':False})]:
            with self.subTest(message=message, options=options):
                script, _, _ = self.written_draft()
                self.assertFalse(self.turn(script['id'], message, **options)['snapshot'].get('suggestion_followup'))

    def test_intervening_turn_or_different_source_breaks_continuation(self):
        script, _, _ = self.written_draft()
        other = self.turn(script['id'], '这篇有几张配图？')
        self.store.add_step(other['id'], '审核对话', '这份稿没有配图。')
        self.store.finish_run(other['id'])
        self.assertFalse(self.turn(script['id'])['snapshot'].get('suggestion_followup'))

        script, _, _ = self.written_draft()
        self.store.capture_review_read(script['id'], dict(body='全新的稿件',
            source=dict(kind='feishu', url='https://example.feishu.cn/docx/AnotherDoc')),
            script['current_version_id'], adopt=True)
        self.assertFalse(self.turn(script['id'])['snapshot'].get('suggestion_followup'))
