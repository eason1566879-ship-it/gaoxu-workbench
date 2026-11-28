import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from core import Store
from domain import Conflict, ValidationError
from feishu_annotations import annotations, _red_elements
from feishu_revision_service import _digest, _unmark_legacy, clean_read_revisions, confirmed_revision_blocks


class RevisionServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name)/'test.db',seed=False)
        self.project = self.store.create_project('独立项目')
        self.creator = self.store.create_creator(self.project['id'],'作者')
        self.body = '标题：散步\n正文：\n今天真的很开心啊。\n在河边慢慢走了一圈。'
        source = dict(kind='feishu',url='https://example.feishu.cn/docx/DocA')
        self.script = self.store.create_script(self.project['id'],self.creator['id'],'散步',
                                              self.body,dict(body=self.body,source=source))
        self.blocks = {'DocA': dict(block_id='DocA',block_type=1,page={},children=[])}
        for i,line in enumerate(self.body.splitlines()):
            key = 'b'+str(i)
            self.blocks[key] = dict(block_id=key,parent_id='DocA',block_type=2,
                                    text=dict(elements=[dict(text_run=dict(content=line))]))
            self.blocks['DocA']['children'].append(key)
        self.rev = 3
        self.reader = Mock()
        self.reader._call.side_effect = lambda *args,**kw: dict(data=dict(document=dict(title='散步',revision_id=self.rev)))
        self.reader._pages.side_effect = lambda *args: deepcopy(list(self.blocks.values()))
        self.reader.write_annotations.side_effect = self.write_batch
        self.server = SimpleNamespace(store=self.store,feishu=SimpleNamespace(mode='manual',manual=self.reader))
        self.draft = self.body.replace('今天真的','今天天气正好，真的')

    def write_batch(self, doc, rev, operation, requests, token):
        self.assertEqual((doc,rev),('DocA',self.rev))
        for req in requests:
            self.blocks[req['block_id']]['text']['elements'] = deepcopy(req['update_text_elements']['elements'])
        self.rev += 1
        return self.rev

    def dialogue(self, text):
        r = self.store.create_run(self.script['id'],'review','test',instruction='请改写整篇',dialogue=True)
        self.store.add_step(r['id'],'审核对话',text)
        self.store.add_step(r['id'],'审稿结构化结果',json.dumps(dict(kind='answer',answer=text)))
        self.store.finish_run(r['id'])
        return dict(script_id=self.script['id'],run_id=r['id'])

    def preview(self,data):
        return annotations(self.server,data)['revision']

    def confirm(self,data):
        preview = self.preview(data)
        self.assertEqual(preview['mode'],'ready',preview)
        return dict(data,confirmed=True,write_mode='revision',revision_id=self.rev,plan_id=preview['plan_id'])

    def pipeline(self, base, text):
        sid = self.script['id']
        feedback = self.store.new_round(sid, 'script', base, first_feedback={'text': '补上天气'})
        self.store.seal_round(feedback['id'], feedback['revision'])
        run = self.store.create_run(sid, 'pipeline', 'test', feedback_round_id=feedback['id'], base_version_id=base)
        self.store.add_step(run['id'], '审核报告', '不要把审核意见写进原稿')
        self.store.add_step(run['id'], 'AI 改稿', '原始模型输出与保存后的正文可能不同')
        output = self.store.save_version(sid, text, '按本轮意见改稿', base, 'ai', run['id'])
        self.store.finish_run(run['id'], output_version_id=output['id'])
        return dict(script_id=sid, run_id=run['id']), output

    def test_saved_pipeline_output_can_be_written_once_from_its_original_source(self):
        data, output = self.pipeline(self.script['current_version_id'], self.draft)
        view = annotations(self.server, data)
        self.assertEqual(view['generated_version'], output['number'])
        self.assertEqual(view['suggestion']['text'], self.draft)
        self.assertEqual(view['rows'], [])
        payload = self.confirm(data)
        with self.assertRaises(ValidationError):
            annotations(self.server, dict(payload, confirmed=False), True)
        with self.assertRaises(Conflict):
            annotations(self.server, dict(payload, revision_id=self.rev-1), True)
        self.reader.write_annotations.assert_not_called()
        self.assertEqual(annotations(self.server, payload, True)['written'], 1)
        self.assertEqual(annotations(self.server, payload, True)['already'], 1)
        workflow = self.store.review_workflow(self.script['id'])
        self.assertEqual(workflow['writeback_modes'], {data['run_id']: ['revision']})
        self.assertEqual(workflow['annotation_counts'], {})
        self.reader.write_annotations.assert_called_once()
        self.store.save_version(self.script['id'], '新的人工稿', '编辑', output['id'])
        with self.assertRaisesRegex(Conflict, '不是当前版本'):
            annotations(self.server, payload, True)

    def test_saved_pipeline_output_keeps_page_title_and_checks_current_requirements(self):
        self.blocks['DocA']['page'] = {'elements': [{'text_run': {'content': '散步'}}]}
        base = self.store.save_version(self.script['id'], '散步\n'+self.body, '飞书原文含文档标题',
                                       self.script['current_version_id'])
        data, _ = self.pipeline(base['id'], '散步\n'+self.draft)
        payload = self.confirm(data)
        self.assertEqual(len(self.preview(data)['paragraphs']), 1)
        self.store.update_project(self.project['id'], '独立项目', '新增项目要求')
        with self.assertRaisesRegex(Conflict, '依据已变化'):
            annotations(self.server, payload, True)
        self.reader.write_annotations.assert_not_called()

    def test_ordinary_chat_keeps_document_name_out_of_manuscript_paragraphs(self):
        self.blocks['DocA']['page'] = {'elements': [{'text_run': {'content': '散步'}}]}
        # Plain text and an extra blank line are common in ordinary model output.
        self.body = '散步\n第一段走到河边。\n第二段坐在桥旁。'
        for i, line in enumerate(self.body.splitlines()[1:]):
            self.blocks['b'+str(i)]['text']['elements'] = [dict(text_run=dict(content=line))]
        self.blocks['DocA']['children'] = ['b0', 'b1']
        base = self.store.script(self.script['id'])['current_version_id']
        self.store.save_version(self.script['id'], self.body, '更新两段正文', base)
        data = self.dialogue('散步\n\n第一段走到河边。\n第二段坐在桥旁。请带上书签。')
        self.assertEqual(len(self.preview(data)['paragraphs']),1)
        self.assertEqual(annotations(self.server,self.confirm(data),True)['written'],1)
        self.assertEqual(self.reader.write_annotations.call_args.args[3][0]['block_id'],'b1')

    def test_refresh_reads_clean_committed_revisions_then_allows_another_revision(self):
        data, output = self.pipeline(self.script['current_version_id'], self.draft)
        annotations(self.server, self.confirm(data), True)
        receipts = confirmed_revision_blocks(self.store, self.script['id'])['DocA']
        raw = '\n'.join(''.join(x['text_run']['content'] for x in self.blocks[key]['text']['elements'])
                        for key in self.blocks['DocA']['children'])
        self.assertNotEqual(raw, self.draft)
        for receipt in receipts.values():
            receipt.pop('accepted_text', None)  # Already written by an earlier release.
        cleaned = clean_read_revisions(raw, receipts, self.blocks)
        self.assertEqual(cleaned, self.draft)
        section = self.store.capture_review_read(self.script['id'], dict(body=cleaned,source=dict(kind='feishu',url='https://example.feishu.cn/docx/DocA')),
                                               output['id'], [dict(external_id='c',text='追加一句')], adopt=True)
        self.assertEqual(section['version_id'], output['id'])
        followup = self.dialogue(self.draft.replace('天气正好','天气晴朗'))
        self.assertEqual(self.preview(followup)['mode'], 'ready')
        # Literal text in a paragraph where the author deliberately removed the marks is preserved.
        for key in receipts:
            text = ''.join(x['text_run']['content'] for x in self.blocks[key]['text']['elements'])
            self.blocks[key]['text']['elements'] = [{'text_run': {'content':text}}]
        self.assertEqual(clean_read_revisions(raw, receipts, self.blocks), raw)

    def _candidate_titles_round_trip(self, native_strike):
        rows = ['标题：','步行路线','沿河散步','正文：','周末从桥边出发，沿河走到公园。','必备：#散步','初稿']
        self.body = '\n'.join(rows)
        version = self.store.save_version(self.script['id'], self.body, '含两个标题的模板', self.script['current_version_id'])
        root = self.blocks['DocA']
        root['children'] = [f't{i}' for i in range(len(rows))]+['artwork']
        self.blocks = {'DocA':root, 'artwork':dict(block_id='artwork',parent_id='DocA',table={})}
        for i,line in enumerate(rows):
            run = dict(content=line)
            if native_strike and i == 1:
                run['text_element_style'] = dict(strikethrough=True)
            self.blocks[f't{i}'] = dict(block_id=f't{i}',parent_id='DocA',text=dict(elements=[dict(text_run=run)]))
        def final(title):
            return title+'\n正文：\n周末从桥边出发，沿河走到公园。\n#散步'
        first = self.dialogue('标题：'+final('早晨去河边'))
        payload = self.confirm(first)
        self.assertEqual(annotations(self.server,payload,True)['written'],1)
        self.assertEqual(annotations(self.server,payload,True)['already'],1)
        def read():
            receipts = confirmed_revision_blocks(self.store,self.script['id'])['DocA']
            raw = '\n'.join(''.join(e['text_run']['content'] for e in self.blocks[k]['text']['elements'])
                            for k in root['children'] if 'text' in self.blocks[k])
            return clean_read_revisions(raw,receipts,self.blocks)
        expected = self.body.replace('沿河散步','早晨去河边') if native_strike else self.body.replace('步行路线','早晨去河边\n步行路线')
        self.assertEqual(read(),expected)
        self.store.capture_review_read(self.script['id'], dict(body=expected,source=dict(kind='feishu',url='https://example.feishu.cn/docx/DocA')),
                                       version['id'],[],adopt=True)
        second = self.dialogue('标题：'+final('傍晚去河边'))
        second_payload = self.confirm(second)
        self.assertEqual(annotations(self.server,second_payload,True)['written'],1)
        self.assertEqual(annotations(self.server,second_payload,True)['already'],1)
        self.assertEqual(read(),expected.replace('早晨去河边','傍晚去河边'))
        self.assertEqual(self.reader.write_annotations.call_count,2)

    def test_candidate_title_revisions_survive_read_and_continue(self):
        self._candidate_titles_round_trip(False)

    def test_native_struck_candidate_is_preserved_across_writes_and_refresh(self):
        self._candidate_titles_round_trip(True)

    def test_preview_confirm_update_and_revert_on_same_original(self):
        first = self.dialogue(self.draft)
        request = self.confirm(first)
        self.reader.write_annotations.assert_not_called()
        with self.assertRaises(Conflict):
            annotations(self.server,dict(request,plan_id='old'),True)
        with self.assertRaises(ValidationError):
            annotations(self.server,dict(request,confirmed=False),True)
        self.assertEqual(annotations(self.server,request,True)['written'],1)
        self.assertEqual(annotations(self.server,request,True)['already'],1)
        second = self.dialogue(self.draft.replace('天气正好','阳光很好'))
        annotations(self.server,self.confirm(second),True)
        elements = self.blocks['b2']['text']['elements']
        self.assertNotIn('天气正好',''.join(e['text_run']['content'] for e in elements))
        self.assertEqual(self.preview(first)['mode'],'blocked')
        third = self.dialogue(self.body)
        self.assertEqual(self.preview(third)['paragraphs'][0]['label'],'恢复原文，移除上次标记')
        annotations(self.server,self.confirm(third),True)
        self.assertEqual(self.blocks['b2']['text']['elements'],[dict(text_run=dict(content='今天真的很开心啊。'))])

    def test_lost_receipt_and_manual_edit(self):
        first = self.dialogue(self.draft)
        request = self.confirm(first)
        def lost(*args):
            self.write_batch(*args)
            raise ValidationError('丢失回执')
        self.reader.write_annotations.side_effect = lost
        with self.assertRaisesRegex(ValidationError,'丢失回执'):
            annotations(self.server,request,True)
        self.assertEqual(self.preview(first)['mode'],'unchanged')
        self.reader.write_annotations.assert_called_once()
        self.blocks['b2']['text']['elements'][0]['text_run']['content'] += '人工修改'
        self.rev += 1
        self.assertEqual(self.preview(first)['mode'],'blocked')

    def test_stale_remote_revision_and_same_scope_different_script(self):
        first = self.dialogue(self.draft)
        request = self.confirm(first)
        self.rev += 1
        with self.assertRaises(Conflict):
            annotations(self.server,request,True)
        annotations(self.server,self.confirm(first),True)
        self.script = self.store.create_script(self.project['id'],self.creator['id'],'另一个稿件',self.body,
                        dict(body=self.body,source=dict(kind='feishu',url='https://example.feishu.cn/docx/DocA')))
        other = self.dialogue(self.draft)
        self.assertEqual(self.preview(other)['mode'],'blocked')

    def test_legacy_inline_markup_only_unwrapped_with_matching_receipt_and_style(self):
        base = [dict(text_run=dict(content='慢慢',text_element_style=dict(bold=True))),
                dict(text_run=dict(content='走过去。'))]
        red = _red_elements(base,[dict(start=0,end=2,note='快快')])
        marks = [dict(quote='慢慢',note='快快',expected_text_hash=_digest('慢慢（快快）走过去。'))]
        self.assertEqual(_unmark_legacy(red,marks),base)
        red[1]['text_run']['text_element_style']['italic'] = True
        self.assertIsNone(_unmark_legacy(red,marks))
        red[0]['text_run']['content'] = '人工修改'
        self.assertIsNone(_unmark_legacy(red,marks))

    def test_previous_confirmed_red_annotations_are_replaced_by_inline_revisions(self):
        run = self.dialogue(self.body)
        block = self.blocks['b2']['text']
        block['elements'] = _red_elements(block['elements'],[dict(start=0,end=2,note='天气不错')])
        marked = ''.join(e['text_run']['content'] for e in block['elements'])
        with self.store.db(True) as c:
            c.execute("INSERT INTO feishu_annotations VALUES(?,?,?,?,?,?,?,?,?,'written',NULL)",
                      (run['run_id'],'a','DocA','b2','今天','天气不错','now','anchor',_digest(marked)))
        data = self.dialogue(self.draft)
        annotations(self.server,self.confirm(data),True)
        value = self.blocks['b2']['text']['elements']
        self.assertEqual(''.join(e['text_run']['content'] for e in value),'今天（天气正好，）真的很开心啊。')
        self.assertNotIn('background_color',str(value))

    def test_same_receipt_checks_moved_block_before_recovery(self):
        first = self.dialogue(self.draft)
        request = self.confirm(first)
        def lost(*args):
            self.write_batch(*args)
            raise ValidationError('丢失回执')
        self.reader.write_annotations.side_effect = lost
        with self.assertRaises(ValidationError):
            annotations(self.server,request,True)
        self.blocks['b2']['parent_id'] = 'Other'
        self.assertEqual(self.preview(first)['mode'],'blocked')
        self.reader.write_annotations.assert_called_once()

    def test_repeated_final_versions_after_reading_a_previously_marked_snapshot(self):
        first = self.dialogue(self.draft)
        annotations(self.server,self.confirm(first),True)
        content = '\n'.join(''.join(e['text_run']['content'] for e in self.blocks[k]['text']['elements'])
                            for k in self.blocks['DocA']['children'])
        source = dict(kind='feishu',url='https://example.feishu.cn/docx/DocA')
        self.store.capture_review_read(self.script['id'],dict(body=content,source=source),
                                       self.script['current_version_id'],adopt=True)
        for weather in ('阳光很好','微风正好','空气清新'):
            data = self.dialogue(self.draft.replace('天气正好',weather))
            annotations(self.server,self.confirm(data),True)
            self.assertEqual(self.preview(data)['mode'],'unchanged')
