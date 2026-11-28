import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from core import Store
from domain import Conflict, ValidationError
from feishu_annotations import annotations
from feishu_suggestions import _recover, registered_sections


class SuggestionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name)/'test.db',seed=False)
        self.source = dict(kind='feishu',url='https://example.feishu.cn/docx/DocA')
        self.original = '1.标题：春天的湖边\n我们沿湖走了一圈。\n2.标题：清晨的山林\n清晨的鸟鸣很轻。'
        self.sid = self.new_script()
        self.reader = Mock()
        self.server = SimpleNamespace(store=self.store,feishu=SimpleNamespace(mode='manual',manual=self.reader))
        self.siblings = ['a','b','photo','c','d']
        self.blocks = {'DocA':dict(block_id='DocA',children=self.siblings,page={})}
        for key,text in zip(('a','b','c','d'),self.original.splitlines()):
            self.blocks[key] = self.block(key,'text',text)
        self.blocks['photo'] = dict(block_id='photo',parent_id='DocA',image=dict(token='photo1'))
        self.revision = 7
        self.reader._call.side_effect = lambda *a,**kw: {'data':{'document':{'revision_id':self.revision}}}
        self.reader._pages.side_effect = lambda *a: deepcopy(list(reversed(self.blocks.values())))
        self.reader.create_suggestion_blocks.side_effect = self.create_blocks
        self.reader.update_suggestion_body.side_effect = self.update_body
        # Parsing has its own fixtures. Keep these tests focused on the complete persisted write and read path.
        self.parser = patch('annotation_drafts.whole_draft',create=True,side_effect=lambda i,r,b,p=None:
                       dict(article=1,heading='第1篇 · 建议稿',text=r) if i.startswith('改写') else None)
        self.parse = self.parser.start()
        self.addCleanup(self.parser.stop)

    @staticmethod
    def block(key,kind,text):
        return dict(block_id=key,parent_id='DocA', **{kind:dict(elements=[dict(text_run=dict(content=text))])})

    def new_script(self):
        project = self.store.create_project('项目'+uuid4().hex)
        creator = self.store.create_creator(project['id'],'作者')
        script = self.store.create_script(project['id'],creator['id'],'标题','草稿')
        self.store.capture_review_read(script['id'],dict(body=self.original,source=self.source),script['current_version_id'],adopt=True)
        return script['id']

    def run_reply(self,text,sid=None,instruction='改写第1篇'):
        sid = sid or self.sid
        run = self.store.create_run(sid,'review','test',instruction=instruction,dialogue=True)
        self.store.add_step(run['id'],'审稿结构化结果',json.dumps(dict(kind='answer',answer=text)))
        self.store.add_step(run['id'],'审核对话',text)
        self.store.finish_run(run['id'])
        return dict(script_id=sid,run_id=run['id'])

    def create_blocks(self,doc,revision,token,parent,index,heading,paragraphs,identity):
        self.assertEqual(('DocA',self.revision,'DocA'),(doc,revision,parent))
        self.blocks['sh'] = self.block('sh','heading3',heading)
        self.blocks['sb'] = self.block('sb','text','\n'.join(paragraphs))
        self.siblings[index:index] = ['sh','sb']
        self.revision += 3
        return self.revision,['sh','sb']

    def update_body(self,doc,revision,token,body_id,paragraphs,identity):
        self.assertEqual(('DocA',self.revision,'sb'),(doc,revision,body_id))
        self.blocks[body_id] = self.block(body_id,'text','\n'.join(paragraphs))
        self.revision += 3
        return self.revision

    def write(self,data,revision=None):
        return annotations(self.server,dict(data,confirmed=True,write_mode='suggestion',revision_id=(
            self.revision if revision is None else revision)), True)

    def preview(self,data):
        return annotations(self.server,data)['suggestion']

    def test_native_create_retains_images_blank_lines_and_later_updates_the_same_blocks(self):
        original = deepcopy(self.blocks)
        first = self.run_reply('湖边早晨\n\n沿着水边散步。')
        self.assertEqual(self.preview(first)['mode'],'create')
        self.assertEqual(self.write(first)['written'],1)
        workflow = self.server.store.review_workflow(first['script_id'])
        self.assertEqual(workflow['writeback_modes'], {first['run_id']: ['suggestion']})
        self.assertEqual(workflow['annotation_counts'], {})
        self.assertEqual(self.siblings,['a','b','photo','sh','sb','c','d'])
        self.assertEqual(self.blocks['sb']['text']['elements'][0]['text_run'],{'content':'湖边早晨\n\n沿着水边散步。'})
        self.assertEqual(self.write(first,7)['already'],1)
        second = self.run_reply('湖边早晨\n\n沿着水边慢慢散步。')
        self.assertEqual(self.preview(second)['mode'],'update')
        self.write(second)
        self.reader.create_suggestion_blocks.assert_called_once()
        self.reader.update_suggestion_body.assert_called_once()
        self.assertEqual(self.preview(second)['mode'],'unchanged')
        self.assertEqual(self.preview(first)['mode'],'blocked')
        with self.assertRaises(Conflict): self.write(first)
        for key in ('a','b','photo','c','d'):
            self.assertEqual(original[key],self.blocks[key])

    def test_source_revision_scope_and_foreign_project_checks(self):
        first = self.run_reply('目标篇的成稿。')
        with self.assertRaises(Conflict): self.write(first,6)
        with self.assertRaises(ValidationError):
            annotations(self.server,dict(first,write_mode='suggestion',revision_id=7,confirmed=False),True)
        self.reader.create_suggestion_blocks.assert_not_called()
        self.write(first)
        foreign = self.run_reply('另一个项目的文案。',self.new_script())
        self.assertEqual(self.preview(foreign)['mode'],'blocked')
        with self.assertRaises(Conflict): self.write(foreign)
        with self.assertRaises(Conflict): self.write(dict(foreign,run_id=first['run_id']))
        self.reader.update_suggestion_body.assert_not_called()

    def test_manual_text_style_or_relocation_prevents_overwrite(self):
        first = self.run_reply('原先已确认的正文。')
        self.write(first)
        next_run = self.run_reply('稍作修改的正文。')
        for kind in ('text','format','children','move'):
            saved,order = deepcopy(self.blocks['sb']),list(self.siblings)
            if kind == 'text': self.blocks['sb']['text']['elements'][0]['text_run']['content'] += '人工批注'
            if kind == 'format': self.blocks['sb']['text']['elements'][0]['text_run']['text_element_style']={'bold':True}
            if kind == 'children': self.blocks['sb']['children']=['extra']
            if kind == 'move': self.siblings.append(self.siblings.pop(self.siblings.index('sb')))
            self.assertEqual(self.preview(next_run)['mode'],'blocked',kind)
            with self.assertRaises(Conflict): self.write(next_run)
            self.blocks['sb'],self.siblings[:] = saved,order
        self.reader.update_suggestion_body.assert_not_called()

    def test_lost_receipts_reconcile_native_pair_and_split_text_runs_without_rewriting(self):
        data = self.run_reply('第一次整篇建议稿。')
        def disconnected(*args):
            self.create_blocks(*args)
            raise ValidationError('回执丢失')
        self.reader.create_suggestion_blocks.side_effect = disconnected
        with self.assertRaises(ValidationError): self.write(data)
        self.assertEqual(self.write(data,7)['already'],1)
        next_run = self.run_reply('第二次整篇\n建议稿。')
        def disconnected_update(*args):
            self.update_body(*args)
            self.blocks['sb']['text']['elements']=[dict(text_run=dict(content='第二次整篇\n')),dict(text_run=dict(content='建议稿。'))]
            raise ValidationError('回执丢失')
        self.reader.update_suggestion_body.side_effect = disconnected_update
        with self.assertRaises(ValidationError): self.write(next_run)
        self.assertEqual(self.preview(next_run)['mode'],'unchanged')
        self.reader.update_suggestion_body.assert_called_once()

    def test_refresh_excludes_the_previously_published_suggestion_from_the_model_source(self):
        answer = '标题：湖畔随记\n\n久违的早晨。'
        data = self.run_reply(answer)
        self.write(data)
        refreshed = self.original.replace('2.标题','第1篇 · 建议稿\n'+answer+'\n2.标题')
        with self.store.db() as c:
            version = self.store.one(c,'scripts',self.sid)['current_version_id']
        self.store.capture_review_read(self.sid,dict(body=refreshed,source=self.source),version,adopt=True)
        later = self.run_reply('标题：清晨的湖边\n\n走到水边。')
        self.assertEqual(self.preview(later)['mode'],'update')
        self.assertEqual(self.parse.call_args.args[2],self.original)
        with self.assertRaises(Conflict): self.write(data)

    def test_confirming_identical_new_reply_advances_local_history_without_remote_edit(self):
        first = self.run_reply('同一份建议稿。')
        self.write(first)
        next_run = self.run_reply('同一份建议稿。')
        self.assertEqual(self.write(next_run)['already'],1)
        row, = registered_sections(self.store,'DocA')
        self.assertEqual(row['run_id'],next_run['run_id'])
        self.reader.update_suggestion_body.assert_not_called()

    def test_stale_recovery_never_clears_or_finishes_a_later_pending_request(self):
        data = self.run_reply('原先的完整建议稿。')
        self.reader.create_suggestion_blocks.side_effect=ValidationError('连接中断')
        with self.assertRaises(ValidationError): self.write(data)
        stale, = registered_sections(self.store,'DocA')
        replacement = json.dumps(dict(json.loads(stale['pending']),attempt='another-attempt'),ensure_ascii=False)
        with self.store.db(True) as c:
            c.execute('UPDATE feishu_suggestion_sections SET pending=?',(replacement,))
        _recover(self.store,'DocA',stale,self.blocks,self.revision)
        self.assertEqual(registered_sections(self.store,'DocA')[0]['pending'],replacement)
        args = self.reader.create_suggestion_blocks.call_args.args
        self.create_blocks(*args)
        _recover(self.store,'DocA',stale,self.blocks,self.revision)
        current, = registered_sections(self.store,'DocA')
        self.assertIsNone(current['heading_id'])
        self.assertEqual(current['pending'],replacement)

    def test_real_reply_parser_publishes_only_selected_article_copy(self):
        self.parser.stop()
        reply = '## 第1篇改写稿\n标题：早春的湖边\n\n正文：早上推开窗，我们沿湖慢慢走了一圈。\n\n## 改动说明\n这里是解释。'
        data = self.run_reply(reply,instruction='请整篇改写第1篇')
        preview = self.preview(data)
        self.assertEqual((preview['mode'],preview['heading']),('create','第1篇 · 建议稿'))
        self.assertIn('我们沿湖慢慢走了一圈。',preview['text'])
        self.assertNotIn('这里是解释。',preview['text'])
        self.write(data)
        self.assertEqual(self.blocks['sb']['text']['elements'][0]['text_run']['content'],preview['text'])

    def test_wiki_followup_cannot_create_a_suggestion_on_a_different_resolved_document(self):
        node = {'doc':'DocA'}
        self.source = dict(kind='feishu',url='https://example.feishu.cn/wiki/WikiNode')
        sid = self.new_script()
        self.reader._call.side_effect = lambda url,**kwargs: (
            {'data':{'node':{'obj_type':'docx','obj_token':node['doc']}}} if '/wiki/' in url else
            {'data':{'document':{'revision_id':self.revision}}})
        first = self.run_reply('原先的标题和完整正文。',sid)
        self.write(first)
        later = self.run_reply('新的开头和之前的完整下文。',sid,instruction='改写开头，再短一点')
        with self.store.db() as c:
            snap = json.loads(self.store.one(c,'runs',later['run_id'])['snapshot'])
        self.assertEqual(snap['suggestion_followup']['text'],'原先的标题和完整正文。')
        self.assertEqual(self.preview(later)['mode'],'update')
        self.write(later)
        self.assertEqual(self.write(later)['already'],1)
        node['doc'] = 'DocB'
        self.blocks = {'DocB':dict(block_id='DocB',children=['body'],page={}),
                       'body':dict(block_id='body',parent_id='DocB',text=dict(elements=[dict(
                           text_run=dict(content='1.标题：春天的湖边\n另一份文档'))]))}
        self.assertEqual(self.preview(later)['mode'],'blocked')
        with self.assertRaises(Conflict): self.write(later)
        self.reader.create_suggestion_blocks.assert_called_once()
