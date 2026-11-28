import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from core import Store
from domain import Conflict, ValidationError
from feishu import AnnotationRejected
from feishu_annotations import annotations


class AnnotationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(Path(temp.name)/'test.sqlite3',seed=False)
        p = store.create_project('品牌')
        c = store.create_creator(p['id'],'作者')
        script = store.create_script(p['id'],c['id'],'标题','导语')
        source = dict(kind='feishu',url='https://example.feishu.cn/wiki/TestNode')
        store.capture_review_read(script['id'],dict(body='推荐温和配方',source=source),
                                  script['current_version_id'],adopt=True)
        run = store.create_run(script['id'],'review','test')
        store.add_step(run['id'],'审稿依据目录',json.dumps([dict(id='M1',source_type='manuscript')]))
        items=[dict(id='a',observation='复核表述',action='明确配方',verified_evidence=[dict(source_id='M1',quote='温和')]),
               dict(id='b',observation='复核开头',action='简化',verified_evidence=[dict(source_id='M1',quote='推荐')])]
        store.add_step(run['id'],'审稿结构化结果',json.dumps(dict(kind='review',items=items)))
        store.add_step(run['id'],'审核对话','请核对')
        store.finish_run(run['id'])
        self.data=dict(script_id=script['id'],run_id=run['id'])
        self.reader=Mock()
        self.server=SimpleNamespace(store=store,feishu=SimpleNamespace(mode='manual',manual=self.reader))
        self.reader._call.side_effect=lambda url,**kw: (
            {'data':{'node':{'obj_type':'docx','obj_token':'DocA'}}} if '/wiki/' in url else
            {'data':{'document':{'revision_id':5,'title':'原稿'}}})
        self.elements=[dict(text_run=dict(content='推荐温',text_element_style=dict(bold=True))),
                       dict(text_run=dict(content='和配方',text_element_style=dict(italic=True)))]
        self.blocks=[dict(block_id='p',text=dict(elements=self.elements))]
        self.reader._pages.return_value=self.blocks

    def payload(self):
        rows=annotations(self.server,self.data)['rows']
        self.reader.write_annotations.assert_not_called()
        return dict(self.data,confirmed=True,items=[dict(id='a',anchor=rows[0]['locations'][0]['anchor'],note='核对配方')])

    def dialogue(self, reply, instruction='请改写这段正文', **envelope_fields):
        store = self.server.store
        run = store.create_run(self.data['script_id'],'review','test',instruction=instruction,dialogue=True)
        store.add_step(run['id'],'审稿结构化结果',json.dumps(dict(kind='answer',answer=reply,**envelope_fields)))
        store.add_step(run['id'],'审核对话',reply)
        store.finish_run(run['id'])
        return dict(self.data,run_id=run['id'])

    def article_draft(self, extra_lines=()):
        lines = ['1. 标题：早起的通勤记录', '今天我把手机调成了静音，坐车看看窗外。',
                 '2. 标题：属于我的周末早晨', '周末早晨我会去附近公园散步，慢慢走上一圈。', *extra_lines]
        store = self.server.store
        sid = self.data['script_id']
        with store.db() as c:
            version_id = store.one(c,'scripts',sid)['current_version_id']
        store.capture_review_read(sid, dict(body='\n'.join(lines), source=dict(kind='feishu',
                                  url='https://example.feishu.cn/wiki/TestNode')), version_id, adopt=True)
        self.blocks[:] = [dict(block_id=f'p{i}', text=dict(elements=[dict(text_run=dict(content=line))]))
                          for i,line in enumerate(lines)]
        reply = ('## 第2篇改写稿\n标题：我的周末，从一场散步开始\n正文：周末早晨我会去附近公园散步，听一会儿鸟鸣。\n'
                 '## 这一稿改了什么\n将“早起的通勤记录”改成“别写入这段说明”。')
        return self.dialogue(reply, instruction='请改写第2篇'), reply

    def draft_with_additions(self):
        self.article_draft(['出了公园，在菜市场买点蔬菜。'])
        additions = ['树梢上挂着一弯月亮。', '桥洞里传来悠扬的笛声。']
        reply = ('## 第2篇改写稿\n标题：走到公园看风景\n正文：周末早晨我会去附近公园散步，听一会儿鸟鸣。\n'
                 + '\n'.join(additions))
        return self.dialogue(reply, instruction='请改写第2篇'), additions

    def live_draft_with_additions(self):
        data, additions = self.draft_with_additions()
        state = dict(revision=5, serial=0)
        parent = dict(block_id='DocA', block_type=1, page={}, children=[b['block_id'] for b in self.blocks])
        for block in self.blocks:
            block.update(parent_id='DocA', block_type=2)
        self.blocks.insert(0, parent)

        def metadata(url, **kwargs):
            if '/wiki/' in url:
                return {'data': {'node': {'obj_type':'docx','obj_token':'DocA'}}}
            return {'data': {'document': {'revision_id':state['revision'], 'title':'原稿'}}}

        def fetch(*args, **kwargs):
            return list(self.blocks)

        def mark(doc, revision, client_token, requests, token):
            self.assertEqual(('DocA', state['revision']), (doc, revision))
            for request in requests:
                block = next(b for b in self.blocks if b['block_id'] == request['block_id'])
                block['text']['elements'] = request['update_text_elements']['elements']
            state['revision'] += 3
            return state['revision']

        def insert(doc, revision, client_token, parent_id, index, notes, token):
            self.assertEqual(('DocA', state['revision']), (doc, revision))
            target_parent = next(b for b in self.blocks if b['block_id'] == parent_id)
            self.assertGreaterEqual(index, 0)
            self.assertLessEqual(index, len(target_parent['children']))
            new = []
            for note in notes:
                state['serial'] += 1
                block_id = 'inserted' + str(state['serial'])
                new.append(block_id)
                self.blocks.append(dict(block_id=block_id, parent_id=parent_id, block_type=2,
                                        text=dict(elements=[dict(text_run=dict(content=note,
                                                  text_element_style=dict(background_color=8)))])))
            target_parent['children'][index:index] = new
            state['revision'] += 3
            return state['revision'], new

        self.reader._call.side_effect = metadata
        self.reader._pages.side_effect = fetch
        self.reader.write_annotations.side_effect = mark
        self.reader.insert_annotation_paragraphs.side_effect = insert
        return data, additions, parent, state

    def test_insert_several_new_paragraphs_after_one_selected_change(self):
        data, additions, parent, _ = self.live_draft_with_additions()
        preview = annotations(self.server, data)
        new = preview['draft_coverage']['insertions']
        paragraphs = {p['block']:p['anchor'] for p in preview['paragraphs']}
        self.assertEqual(additions, [n['note'] for n in new])
        self.assertEqual(2, len(set(n['id'] for n in new)))
        for note in new:
            self.assertIn(paragraphs['p3'], note['anchors'])
            self.assertNotIn(paragraphs['p1'], note['anchors'])
            self.assertNotIn(paragraphs['p2'], note['anchors'])
        self.reader.insert_annotation_paragraphs.assert_not_called()
        self.reader.write_annotations.assert_not_called()
        changed = next(r for r in preview['rows'] if r['locations'][0]['block'] == 'p3')
        items = [dict(id=n['id'], anchor=paragraphs['p3'], note=n['note']) for n in reversed(new)]
        items.append(dict(id=changed['id'], anchor=changed['locations'][0]['anchor'], note=changed['note']))
        payload = dict(data, confirmed=True, revision_id=preview['revision_id'], items=items)
        self.assertEqual(annotations(self.server, payload, True)['written'], 3)
        self.assertEqual(parent['children'], ['p0', 'p1', 'p2', 'p3', 'inserted1', 'inserted2', 'p4'])
        insertion = self.reader.insert_annotation_paragraphs.call_args.args
        self.assertEqual(insertion[5], additions)
        block = next(b for b in self.blocks if b['block_id'] == 'p3')
        text = ''.join(e['text_run']['content'] for e in block['text']['elements'])
        self.assertEqual(text, changed['quote'] + '（' + changed['note'] + '）')
        self.assertEqual(annotations(self.server, payload, True)['already'], 3)
        after = annotations(self.server, data)
        self.assertTrue(all(n['written'] for n in after['draft_coverage']['insertions']))
        self.reader.write_annotations.assert_called_once()
        self.reader.insert_annotation_paragraphs.assert_called_once()

    def test_previously_annotated_multiline_paragraph_stays_a_destination_after_feishu_splits_runs(self):
        data, _, _, _ = self.live_draft_with_additions()
        preview = annotations(self.server, data)
        changed = next(r for r in preview['rows'] if r['locations'][0]['block'] == 'p3')
        note = '第一行改文\n第二行改文'
        item = dict(id=changed['id'], anchor=changed['locations'][0]['anchor'], note=note)
        annotations(self.server, dict(data, confirmed=True, revision_id=5, items=[item]), True)
        block = next(b for b in self.blocks if b['block_id']=='p3')
        elements = block['text']['elements']
        self.assertEqual(elements[-1]['text_run']['content'], '（' + note + '）')
        elements[-1:] = [dict(text_run=dict(content=part, text_element_style={'background_color':8}))
                         for part in ('（第一行改文','\n','第二行改文）')]
        after = annotations(self.server, data)
        target = next(p for p in after['paragraphs'] if p['block']=='p3')
        self.assertIn(note, target['quote'])
        self.assertTrue(all(target['anchor'] in new['anchors'] for new in after['draft_coverage']['insertions']))

    def test_new_paragraphs_at_different_destinations_keep_each_correct_sibling(self):
        data, _, parent, _ = self.live_draft_with_additions()
        before = json.loads(json.dumps(self.blocks[1:]))
        preview = annotations(self.server, data)
        paragraphs = {p['block']:p['anchor'] for p in preview['paragraphs']}
        new = preview['draft_coverage']['insertions']
        items = [dict(id=n['id'], anchor=paragraphs[b], note=n['note']) for n, b in zip(new, ['p3','p4'])]
        self.assertEqual(annotations(self.server, dict(data, confirmed=True, revision_id=5, items=items), True)['written'], 2)
        by_id = {b['block_id']:b for b in self.blocks}
        for original in before:
            self.assertEqual(original, by_id[original['block_id']])
        for block, proposed in zip(['p3','p4'], new):
            next_sibling = parent['children'][parent['children'].index(block) + 1]
            runs = by_id[next_sibling]['text']['elements']
            self.assertEqual(''.join(e['text_run']['content'] for e in runs), proposed['note'])
        self.reader.write_annotations.assert_not_called()

    def test_nested_body_inserts_stay_with_their_selected_parent(self):
        data, additions, root, _ = self.live_draft_with_additions()
        blocks = {b['block_id']:b for b in self.blocks}
        root['children'][3:] = ['box1','box2']
        for box, leaf in [('box1','p3'),('box2','p4')]:
            self.blocks.append(dict(block_id=box,parent_id='DocA',block_type=19,callout={},children=[leaf]))
            blocks[leaf]['parent_id'] = box
        preview = annotations(self.server,data)
        paragraphs = {p['block']:p['anchor'] for p in preview['paragraphs']}
        items = []
        for n, leaf in zip(preview['draft_coverage']['insertions'], ['p3','p4']):
            self.assertIn(paragraphs[leaf], n['anchors'])
            items.append(dict(id=n['id'], anchor=paragraphs[leaf], note=n['note']))
        self.assertEqual(annotations(self.server, dict(data, confirmed=True, revision_id=5, items=items), True)['written'], 2)
        by_id = {b['block_id']:b for b in self.blocks}
        for box, leaf, expected in zip(['box1','box2'], ['p3','p4'], additions):
            unchanged, sibling = by_id[box]['children']
            self.assertEqual(unchanged, leaf)
            self.assertEqual(by_id[sibling]['text']['elements'][0]['text_run']['content'], expected)
        self.assertEqual(root['children'], ['p0','p1','p2','box1','box2'])

    def test_insertion_is_bound_to_reply_article_revision_and_selected_parent(self):
        data, _, parent, state = self.live_draft_with_additions()
        preview = annotations(self.server, data)
        insertion = preview['draft_coverage']['insertions'][0]
        paragraphs = {p['block']:p['anchor'] for p in preview['paragraphs']}
        item = dict(id=insertion['id'], anchor=paragraphs['p3'], note=insertion['note'])
        invalid = [dict(data, revision_id=5, items=[dict(item,anchor=paragraphs['p1'])]),
                   dict(data, revision_id=5, items=[dict(item, id='insert:other-reply')]),
                   dict(data, revision_id=4, items=[item]), dict(data, items=[item])]
        for bad in invalid:
            with self.subTest(payload=bad), self.assertRaises((Conflict, ValidationError)):
                annotations(self.server, dict(bad, confirmed=True), True)
        state['revision'] = 8
        with self.assertRaises(Conflict):
            annotations(self.server, dict(data, confirmed=True, revision_id=5, items=[item]), True)
        # The parent must still own the selected block; keep the block object itself alive.
        parent['children'].remove('p3')
        with self.assertRaises((Conflict, ValidationError)):
            annotations(self.server, dict(data, confirmed=True, revision_id=8, items=[item]), True)
        self.reader.write_annotations.assert_not_called()
        self.reader.insert_annotation_paragraphs.assert_not_called()

    def test_unclear_article_cannot_offer_insertions_in_any_article(self):
        self.live_draft_with_additions()
        data = self.dialogue('## 第2篇改写稿\n标题：湖边纪事\n正文：桥洞里传来悠扬的笛声。',
                             instruction='改写第1篇')
        preview = annotations(self.server, data)
        self.assertFalse(preview['draft_coverage']['complete'])
        self.assertFalse(preview['draft_coverage'].get('insertions'))
        self.assertFalse(preview['rows'])
        self.reader.write_annotations.assert_not_called()
        self.reader.insert_annotation_paragraphs.assert_not_called()

    def test_repeated_quote_follows_document_tree_even_if_block_list_is_unordered(self):
        data, _, parent, _ = self.live_draft_with_additions()
        blocks = {b['block_id']:b for b in self.blocks}
        blocks['p1']['text']['elements'] = json.loads(json.dumps(blocks['p3']['text']['elements']))
        self.reader._pages.side_effect = lambda *a, **kw: [parent, *(blocks[k] for k in ['p0','p3','p2','p1','p4'])]
        preview = annotations(self.server, data)
        quote = blocks['p3']['text']['elements'][0]['text_run']['content']
        changed = next(row for row in preview['rows'] if row['quote'] == quote)
        self.assertEqual([loc['block'] for loc in changed['locations']], ['p3'])
        entry = preview['draft_coverage']['insertions'][0]
        anchors = {p['block']:p['anchor'] for p in preview['paragraphs']}
        self.assertIn(anchors['p3'], entry['anchors'])
        self.assertNotIn(anchors['p1'], entry['anchors'])

    def test_readonly_mixed_title_still_ends_the_previous_article(self):
        self.live_draft_with_additions()
        data = self.dialogue('## 第1篇改写稿\n正文：今天我把手机调成了静音，坐车看看窗外的路灯。',
                             instruction='请改写第一篇')
        blocks = {b['block_id']:b for b in self.blocks}
        quote = blocks['p1']['text']['elements'][0]['text_run']['content']
        blocks['p1']['text']['elements'][0]['text_run']['content'] = '作者在第一篇交了新版本。'
        blocks['p3']['text']['elements'][0]['text_run']['content'] = quote
        blocks['p2']['text']['elements'] = [dict(text_run=dict(content='2. 标题：')),
                                            dict(mention_user=dict(user_id='u'))]
        preview = annotations(self.server, data)
        row = next(r for r in preview['rows'] if r['quote'] == quote)
        self.assertEqual(row['locations'], [])
        self.assertFalse(preview['draft_coverage']['complete'])

    def test_insert_committed_before_lost_response_is_reconciled_without_duplication(self):
        data, _, parent, _ = self.live_draft_with_additions()
        preview = annotations(self.server, data)
        anchor = next(p['anchor'] for p in preview['paragraphs'] if p['block'] == 'p3')
        new = preview['draft_coverage']['insertions']
        items = [dict(id=n['id'], anchor=anchor, note=n['note']) for n in new]
        payload = dict(data, confirmed=True, revision_id=5, items=items)
        commit = self.reader.insert_annotation_paragraphs.side_effect

        def lost(*args):
            commit(*args)
            raise ValidationError('飞书已保存，模拟响应丢失')

        self.reader.insert_annotation_paragraphs.side_effect = lost
        with self.assertRaises(ValidationError):
            annotations(self.server, payload, True)
        self.assertEqual(annotations(self.server, payload, True)['already'], 2)
        self.assertEqual(parent['children'].count('inserted1'), 1)
        self.assertEqual(parent['children'].count('inserted2'), 1)
        after = annotations(self.server, data)['draft_coverage']['insertions']
        self.assertTrue(all(n['written'] and not n['uncertain'] for n in after))
        self.reader.insert_annotation_paragraphs.assert_called_once()
        self.reader.write_annotations.assert_not_called()

    def test_preexisting_identical_next_sibling_cannot_settle_a_lost_insertion(self):
        data, additions, parent, _ = self.live_draft_with_additions()
        self.blocks.append(dict(block_id='preexisting', parent_id='DocA', block_type=2,
                           text=dict(elements=[dict(text_run=dict(content=additions[0],
                                                   text_element_style=dict(background_color=8)))])))
        parent['children'].insert(parent['children'].index('p3')+1, 'preexisting')
        preview = annotations(self.server, data)
        anchor = next(p['anchor'] for p in preview['paragraphs'] if p['block'] == 'p3')
        new = preview['draft_coverage']['insertions'][0]
        self.reader.insert_annotation_paragraphs.side_effect = ValidationError('模拟连接失败，未写入')
        with self.assertRaises(ValidationError):
            annotations(self.server, dict(data, confirmed=True, revision_id=5,
                        items=[dict(id=new['id'], anchor=anchor, note=new['note'])]), True)
        recovered = annotations(self.server, data)['draft_coverage']['insertions']
        self.assertFalse(next(n for n in recovered if n['id'] == new['id'])['written'])
        self.assertEqual(parent['children'], ['p0', 'p1', 'p2', 'p3', 'preexisting', 'p4'])

    def test_new_paragraphs_selected_on_separate_visits_keep_reply_order(self):
        data, additions, parent, _ = self.live_draft_with_additions()
        for order in (1, 0):
            preview = annotations(self.server, data)
            note = preview['draft_coverage']['insertions'][order]
            anchor = next(p['anchor'] for p in preview['paragraphs'] if p['block'] == 'p3')
            self.assertIn(anchor, note['anchors'])
            result = annotations(self.server, dict(data, confirmed=True, revision_id=preview['revision_id'],
                                 items=[dict(id=note['id'], anchor=anchor, note=note['note'])]), True)
            self.assertEqual(result['written'], 1)
        by_id = {b['block_id']:b for b in self.blocks}
        start = parent['children'].index('p3')+1
        actual = [by_id[b]['text']['elements'][0]['text_run']['content'] for b in parent['children'][start:start+2]]
        self.assertEqual(actual, additions)

    def test_after_mixed_partial_failure_only_unwritten_inline_change_is_retried(self):
        data, _, _, _ = self.live_draft_with_additions()
        preview = annotations(self.server, data)
        paragraph = next(p for p in preview['paragraphs'] if p['block'] == 'p3')
        insertion = preview['draft_coverage']['insertions'][0]
        inline = next(r for r in preview['rows'] if r['locations'][0]['block'] == 'p3')
        inserted_item = dict(id=insertion['id'], anchor=paragraph['anchor'], note=insertion['note'])
        inline_item = dict(id=inline['id'], anchor=inline['locations'][0]['anchor'], note=inline['note'])
        write = self.reader.write_annotations.side_effect
        self.reader.write_annotations.side_effect = AnnotationRejected('模拟飞书未接受行内标注')
        with self.assertRaises(AnnotationRejected):
            annotations(self.server, dict(data, confirmed=True, revision_id=5, items=[inserted_item, inline_item]), True)
        fresh = annotations(self.server, data)
        self.assertTrue(fresh['draft_coverage']['insertions'][0]['written'])
        pending = next(r for r in fresh['rows'] if r['id'] == inline['id'])
        self.assertFalse(pending['written'] or pending['uncertain'])
        self.reader.write_annotations.side_effect = write
        payload = dict(data, confirmed=True, revision_id=fresh['revision_id'],
                       items=[inserted_item, dict(inline_item, anchor=pending['locations'][0]['anchor'])])
        self.assertEqual(annotations(self.server,payload,True), dict(written=1, already=1))
        self.reader.insert_annotation_paragraphs.assert_called_once()

    def test_selected_draft_highlights_the_scoped_original_with_its_rewrite(self):
        data, reply = self.article_draft()
        other = self.dialogue(reply.replace('一场散步', '一杯咖啡'), instruction='请改写第2篇')
        preview = annotations(self.server, data)
        self.assertTrue(preview['draft_coverage']['complete'])
        self.assertEqual(preview['revision_id'], 5)
        rows = preview['rows']
        self.assertEqual([(r['locations'][0]['block'],r['match_kind']) for r in rows],
                         [('p2','verified'),('p3','verified')])
        self.assertEqual(rows[0]['note'], '我的周末，从一场散步开始')
        self.assertTrue(all('说明' not in r['note'] for r in rows))
        selected = [dict(id=r['id'], anchor=r['locations'][0]['anchor'], note=r['note']) for r in rows]
        payload = dict(data,items=selected,confirmed=True,revision_id=preview['revision_id'])
        with self.assertRaises(ValidationError):
            annotations(self.server, dict(payload,run_id=other['run_id']), True)
        self.reader.write_annotations.assert_not_called()
        self.assertEqual(annotations(self.server,payload,True)['written'], 2)
        written = self.reader.write_annotations.call_args.args[3]
        for row, change in zip(rows, written):
            marks = change['update_text_elements']['elements']
            red = ''.join(e['text_run']['content'] for e in marks if
                          e['text_run'].get('text_element_style',{}).get('background_color') == 8)
            self.assertEqual(red, row['quote'] + '（' + row['note'] + '）')
        self.assertEqual(annotations(self.server,payload,True)['already'], 2)
        self.reader.write_annotations.assert_called_once()

    def test_draft_requires_same_revision_and_exact_scoped_live_location(self):
        data, _ = self.article_draft()
        preview = annotations(self.server,data)
        row = preview['rows'][0]
        item = dict(id=row['id'],anchor=row['locations'][0]['anchor'],note=row['note'])
        for revision in (None, 4):
            with self.assertRaises(Conflict):
                annotations(self.server,dict(data,items=[item],confirmed=True,revision_id=revision),True)
        # Even a valid current paragraph anchor cannot redirect a suggestion to another article.
        p = preview['paragraphs'][0]
        for redirected in (dict(item,anchor=p['anchor']), dict(item,anchor=p['anchor'],quote=p['quote'],start=0)):
            with self.assertRaises(Conflict):
                annotations(self.server,dict(data,items=[redirected],confirmed=True,revision_id=5),True)
        self.blocks[0]['text']['elements'][0]['text_run']['content'] += row['quote']
        self.blocks[2]['text']['elements'][0]['text_run']['content'] = '2. 标题：达人刚修改的新标题'
        with self.assertRaises(Conflict):
            annotations(self.server,dict(data,items=[item],confirmed=True,revision_id=5),True)
        stale = annotations(self.server,data)
        self.assertFalse(stale['draft_coverage']['complete'])
        self.assertEqual(stale['draft_coverage']['unmatched'],1)
        self.assertEqual(stale['draft_coverage']['suggested'],1)
        self.assertEqual(stale['rows'][0]['locations'],[])
        self.reader.write_annotations.assert_not_called()

    def test_partial_draft_reports_unmatched_copy_and_cannot_write_after_new_manuscript(self):
        self.article_draft()
        addition = '山上的天气变凉了，记得带一件外套。'
        data = self.dialogue('## 第2篇改写稿\n标题：早晨从这里出发\n正文：' + addition,
                             instruction='请改写第2篇')
        preview = annotations(self.server, data)
        self.assertEqual(preview['draft_coverage']['unmatched_notes'],[addition])
        self.assertFalse(preview['draft_coverage']['complete'])
        row, = preview['rows']
        item = dict(id=row['id'],anchor=row['locations'][0]['anchor'],note=row['note'])
        store = self.server.store
        sid = data['script_id']
        with store.db() as c:
            old_version = store.one(c,'scripts',sid)['current_version_id']
        store.capture_review_read(sid, dict(body='作者交了另一版',source=dict(kind='feishu',
                                  url='https://example.feishu.cn/wiki/TestNode')),old_version,adopt=True)
        with self.assertRaises(Conflict):
            annotations(self.server,dict(data,items=[item],confirmed=True,revision_id=5),True)
        self.reader.write_annotations.assert_not_called()

    def test_freeform_reply_allows_two_confirmed_partial_marks_in_the_same_paragraph(self):
        data = self.dialogue('这两个位置可以再改一下。')
        self.server.feishu=SimpleNamespace(mode='api',api=SimpleNamespace(client=self.reader))
        self.blocks[0]['text']['elements'] = [dict(text_run=dict(content='😀动不动小腿抽筋，其实温和，结尾还是温和。'))]
        preview = annotations(self.server,data)
        paragraph = preview['paragraphs'][0]
        items = [dict(id='manual:'+str(uuid4()),anchor=paragraph['anchor'],quote=q,start=paragraph['quote'].rindex(q),note=n)
                 for q,n in [('动不动小腿抽筋','敏感词需删除'),('温和','超微')]]
        self.assertEqual(preview['rows'],[])
        with self.assertRaises(ValidationError):
            annotations(self.server,dict(data,items=items),True)
        with self.assertRaises(Conflict):
            annotations(self.server,dict(data,confirmed=True,items=[dict(items[0],start=0)]),True)
        self.reader.write_annotations.assert_not_called()
        payload = dict(data,confirmed=True,items=items)
        self.assertEqual(annotations(self.server,payload,True)['written'],2)
        _,_,_,requests,_ = self.reader.write_annotations.call_args.args
        runs = [e['text_run'] for e in requests[0]['update_text_elements']['elements']]
        self.assertEqual([r['content'] for r in runs if r.get('text_element_style',{}).get('background_color')==8],
                         ['动不动小腿抽筋','（敏感词需删除）','温和','（超微）'])
        self.assertEqual(''.join(r['content'] for r in runs),'😀动不动小腿抽筋（敏感词需删除），其实温和，结尾还是温和（超微）。')
        self.assertEqual(annotations(self.server,payload,True)['already'],2)
        self.assertTrue(all(r['written'] for r in annotations(self.server,data)['rows']))
        self.reader.write_annotations.assert_called_once()

    def test_explicit_replacements_and_creator_feedback_propose_exact_localized_text(self):
        text = '请把“温和”改为“超微”。'
        for envelope in ({}, {'creator_feedback':[dict(text=text,kind='change',location='正文')]}):
            data = self.dialogue(text, **envelope)
            row, = annotations(self.server,data)['rows']
            self.assertEqual((row['quote'],row['note'],row['match_kind']),('温和','超微','suggested'))
            self.assertEqual([m['quote'] for m in row['locations']],['温和'])
        self.reader.write_annotations.assert_not_called()

    def test_selected_quote_keeps_text_and_styles_across_runs_and_repeat_is_local(self):
        data=self.payload()
        with self.assertRaises(ValidationError):
            annotations(self.server,dict(data,confirmed=False),True)
        self.assertEqual(annotations(self.server,data,True)['written'],1)
        doc,rev,_,requests,_=self.reader.write_annotations.call_args.args
        self.assertEqual((doc,rev),('DocA',5))
        runs=[e['text_run'] for e in requests[0]['update_text_elements']['elements']]
        self.assertEqual(''.join(r['content'] for r in runs),'推荐温和（核对配方）配方')
        self.assertEqual([r['text_element_style'].get('background_color') for r in runs],[None,8,8,8,None])
        self.assertTrue(runs[1]['text_element_style']['bold'])
        self.assertTrue(runs[2]['text_element_style']['italic'])
        self.assertEqual(annotations(self.server,data,True)['already'],1)
        self.reader.write_annotations.assert_called_once()

    def test_lost_response_reconciles_exact_remote_result(self):
        data=self.payload()
        def interrupted(doc,rev,key,requests,token):
            self.blocks[0]['text']['elements']=requests[0]['update_text_elements']['elements']
            raise ValidationError('连接中断')
        self.reader.write_annotations.side_effect=interrupted
        with self.assertRaises(ValidationError):annotations(self.server,data,True)
        self.assertEqual(annotations(self.server,data,True)['already'],1)
        self.reader.write_annotations.assert_called_once()

    def test_changed_block_requires_new_human_selection(self):
        data=self.payload()
        self.elements[0]['text_run']['content']='调整后的温'
        with self.assertRaises(Conflict):annotations(self.server,data,True)
        self.reader.write_annotations.assert_not_called()

    def test_repeated_quote_has_two_explicit_locations(self):
        self.blocks.append(dict(block_id='other',text=dict(elements=self.elements)))
        row=annotations(self.server,self.data)['rows'][0]
        self.assertEqual(len({l['anchor'] for l in row['locations']}),2)
        selected=dict(id='a',anchor=row['locations'][1]['anchor'],note='改此处')
        annotations(self.server,dict(self.data,confirmed=True,items=[selected]),True)
        self.assertEqual(self.reader.write_annotations.call_args.args[3][0]['block_id'],'other')

    def test_legacy_review_recovers_verbatim_quote_from_same_manuscript(self):
        run = self.data['run_id']
        store = self.server.store
        store.add_step(run,'审稿依据目录',json.dumps([dict(id='M1',kind='material',source_type='manuscript',
                       source_id='old-version',version_id='old-version',review_version_id='old-version',
                       text='推荐温和配方',label='正文')]))
        items = [dict(id='a',observation='复核',action='编辑',verified_evidence=[],
                      evidence=[dict(source_id='old-version',quote='温和')])]
        store.add_step(run,'审稿结构化结果',json.dumps(dict(kind='review',items=items)))
        preview = annotations(self.server,self.data)
        row = preview['rows'][0]
        self.assertEqual((row['match_kind'],[loc['quote'] for loc in row['locations']]),('suggested',['温和']))
        self.assertEqual(preview['identity'],'user')
        self.reader.write_annotations.assert_not_called()

    def test_missing_quote_accepts_only_selected_current_paragraph(self):
        self.elements[0]['text_run']['content']='开场'
        self.blocks.append(dict(block_id='mixed',text=dict(elements=[dict(mention_user=dict(user_id='u'))])))
        preview = annotations(self.server,self.data)
        row = preview['rows'][0]
        self.assertEqual((row['locations'],row['match_kind']),([],'manual'))
        self.assertEqual([p['quote'] for p in preview['paragraphs']],['开场和配方'])
        selected = dict(id='a',anchor=preview['paragraphs'][0]['anchor'],note='补充卖点')
        payload = dict(self.data,confirmed=True,items=[selected])
        self.elements[0]['text_run']['text_element_style']['bold']=False
        with self.assertRaises(Conflict):
            annotations(self.server,payload,True)
        self.reader.write_annotations.assert_not_called()
        selected['anchor'] = annotations(self.server,self.data)['paragraphs'][0]['anchor']
        self.assertEqual(annotations(self.server,payload,True)['written'],1)
        req = self.reader.write_annotations.call_args.args[3][0]
        self.assertEqual(req['block_id'],'p')
        self.assertEqual(''.join(e['text_run']['content'] for e in req['update_text_elements']['elements']),
                         '开场和配方（补充卖点）')
