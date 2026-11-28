import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core import Store
from domain import Conflict, ValidationError
from feishu_annotations import annotations
from sheet_manuscript import manuscript


class Workbook:
    workbook, sheet_id = 'book', 'source'

    def __init__(self,source):
        self.source = source
        self.tabs = {}
        self.grids = {}
        self.writes = 0
        self.drop_receipt = False

    def url_for(self,tab):
        return 'https://example.feishu.cn/sheets/book?sheet='+tab

    def read_source(self):
        return deepcopy(self.source)

    def original_cells(self,edits):
        values={'C3':self.source['rows'][0][1],'C5':self.source['rows'][2][1]}
        return {e['address']:self.grids.get(e['address'],values[e['address']]) for e in edits}

    def update_original(self,pending,mode):
        from feishu_sheet_output import canonical_cell
        if pending:
            self.writes+=1
            for e in pending:
                self.grids[e['address']]=canonical_cell(e[mode])
            if self.drop_receipt:
                raise TimeoutError()

class SheetWritebackTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name)/'work.db',seed=False)
        p=self.store.create_project('测试')
        c=self.store.create_creator(p['id'],'作者')
        self.source=dict(name='分镜',start_row=3,start_col=2,rows=[['标题','去湖边'],['画面内容','口播','时长','景别'],
                ['开门','向右走','3秒','近景'],['进店','喝水','2秒','全景']])
        self.draft='**标题**\n去公园\n\n|画面内容|口播|时长|\n|---|---|---|\n|开门|向左走|3秒|\n|进店|喝水|2秒|\n\n本轮说明：只改方向。'
        self.remote=Workbook(deepcopy(self.source))
        source=dict(kind='feishu',url='https://example.feishu.cn/sheets/book',sheet_id='source',range='source!B3:E6')
        self.script=self.store.create_script(p['id'],c['id'],'分镜','测试',dict(body='测试',source=source,sheets=[self.source]))
        self.server=SimpleNamespace(store=self.store,feishu=SimpleNamespace(mode='manual',manual=None))
        self.patcher=patch('feishu_sheet_output.open_sheet',return_value=self.remote)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.data=self.reply(self.draft)

    def reply(self, text,instruction='修改吧'):
        r=self.store.create_run(self.script['id'],'review','test',instruction=instruction,dialogue=True)
        self.store.add_step(r['id'],'审核对话',text)
        self.store.add_step(r['id'],'审稿结构化结果',json.dumps(dict(kind='answer',answer=text)))
        self.store.finish_run(r['id'])
        return dict(run_id=r['id'],script_id=self.script['id'])

    def confirm(self,data,kind):
        p=annotations(self.server,data)
        return dict(data,write_mode=kind,confirmed=True,plan_id=p[kind]['plan_id'],revision_id=p['revision_id'])

    def test_two_modes_preserve_source_and_omitted_camera_column(self):
        p=annotations(self.server,self.data)
        self.assertEqual({r['label'] for r in p['revision']['paragraphs']},{'C3 · 标题','C5 · 口播'})
        self.assertEqual(p['suggestion']['table']['rows'][0],['开门','向左走','3秒','近景'])
        self.assertFalse(self.remote.tabs)
        for kind in ('revision','suggestion'):
            confirmed=self.confirm(self.data,kind)
            result=annotations(self.server,confirmed,True)
            self.assertEqual(result['written'],2)
            self.assertEqual(result['url'],self.remote.url_for('source'))
            self.assertEqual(annotations(self.server,confirmed,True)['written'],0)
            self.assertEqual(annotations(self.server,self.data)[kind]['mode'],'unchanged')
        self.assertEqual(self.remote.grids,{'C3':'去公园','C5':'向左走'})
        self.assertEqual(self.remote.writes,2)

    def test_lost_ack_recovers_only_exact_grid_and_preserves_human_edits(self):
        confirmed=self.confirm(self.data,'revision')
        self.remote.drop_receipt=True
        with self.assertRaises(TimeoutError):
            annotations(self.server,confirmed,True)
        self.assertEqual(annotations(self.server,confirmed,True)['written'],0)
        self.remote.grids['C3']='用户补充'
        with self.assertRaises(Conflict):
            annotations(self.server,confirmed,True)
        self.assertEqual(self.remote.writes,1)
    def test_stale_and_cross_mode_previews_never_write(self):
        confirmed=self.confirm(self.data,'suggestion')
        with self.assertRaises(Conflict):
            annotations(self.server,dict(confirmed,write_mode='revision'),True)
        self.remote.source['rows'][0][1]='人工刚改'
        with self.assertRaises(Conflict):
            annotations(self.server,confirmed,True)
        self.assertFalse(self.remote.tabs)

    def test_layout_refresh_keeps_old_draft_writable_until_source_content_or_review_basis_changes(self):
        script_id=self.script['id']
        def refresh(layout,comments=None):
            detail=self.store.script(script_id,compact=True)
            package=deepcopy(detail['versions'][-1]['package'])
            package['sheets'][0]['layout']=layout
            self.store.capture_review_read(script_id,package,detail['current_version_id'],comments=comments,adopt=True)
        refresh({})
        data=self.reply(self.draft)
        refresh({'widths':{'0':160}})
        for compact in (True,False):
            detail=self.store.script(script_id,compact=compact)
            run=next(r for r in detail['runs'] if r['id']==data['run_id'])
            self.assertNotEqual(run['snapshot']['version']['id'],detail['current_version_id'])
            self.assertTrue(run['sheet_writeback_current'])
        ready=self.confirm(data,'revision')
        self.assertEqual(annotations(self.server,ready,True)['written'],2)
        refresh({'widths':{'0':160}},comments=[dict(text='请修改结尾',external_id='one')])
        self.assertFalse(self.store.script(script_id,compact=True)['runs'][0]['sheet_writeback_current'])
        with self.assertRaises(Conflict):
            annotations(self.server,data)

    def test_new_cell_content_or_other_sheet_never_reuses_old_run(self):
        for field in ('rows','sheet_id'):
            detail=self.store.script(self.script['id'],compact=True)
            package=deepcopy(detail['versions'][-1]['package'])
            data=self.reply(self.draft)
            if field=='rows':
                package['sheets'][0]['rows'][0][1]='全新标题'
            else:
                package['source']['sheet_id']='other'
            self.store.save_package(self.script['id'],package,'换稿',detail['current_version_id'])
            self.assertFalse(self.store.script(self.script['id'],compact=True)['runs'][0]['sheet_writeback_current'])
            with self.assertRaises(Conflict):
                annotations(self.server,data)

    def test_explanation_is_not_a_finished_script(self):
        reply=self.reply('我改的是第二个镜头的方向。')
        p=annotations(self.server,reply)
        self.assertIsNone(p['suggestion'])
        self.assertIn('完整分镜表',p['reason'])
        with self.assertRaises(ValidationError):
            annotations(self.server,dict(reply,write_mode='suggestion',confirmed=True),True)

    def test_model_output_recognized_independently_of_chat_request_classification(self):
        data=self.reply(self.draft,'接着来')
        detail=self.store.script(self.script['id'],compact=True)
        run=next(r for r in detail['runs'] if r['id']==data['run_id'])
        self.assertTrue(run['dialogue_answer'])
        self.assertTrue(run['sheet_writeback_current'])
        self.assertEqual(annotations(self.server,data)['revision']['mode'],'ready')
        self.reply('上面的表格已经改好。','看看')
        self.assertFalse(self.store.script(self.script['id'],compact=True)['runs'][0]['sheet_writeback_current'])
