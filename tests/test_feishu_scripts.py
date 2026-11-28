import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import unquote
from feishu import Feishu
from domain import ValidationError


class ScriptReadTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.calls=[]
        self.client=Feishu(Path(self.tmp.name)/'feishu.json',8847,transport=self.transport)
        self.client.save(dict(app_id='test',app_secret='secret',script_enabled=True))

    def tearDown(self):self.tmp.cleanup()

    def transport(self,url,*args):
        self.calls.append(url)
        if 'tenant_access_token' in url:return dict(code=0,tenant_access_token='T',expire=7200)
        if '/tools/invoke_read' in url:return dict(code=0,data={})
        if 'sheets/query' in url:return dict(code=0,data=dict(sheets=[dict(sheet_id='one',title='脚本',grid_properties=dict(row_count=10,column_count=4)),dict(sheet_id='two',title='卖点',grid_properties=dict(row_count=5,column_count=2))]))
        if url.endswith('/metainfo'):return dict(data=dict(sheets=[dict(sheetId='one',merges=[]),dict(sheetId='two',merges=[])]))
        if '/values/' in url:return dict(code=0,data=dict(valueRange=dict(values=[['卖点','350ml']] if 'two' in url else [['镜头','','口播'],['1','','350ml']])) )
        if '/raw_content' in url:return dict(code=0,data=dict(content='完整正文'))
        if '/docx/v1/documents/' in url:return dict(code=0,data=dict(document=dict(title='达人脚本')))
        raise AssertionError(url)

    def test_sheet_choice_and_sparse_cells(self):
        choices=self.client.read_script('https://example.feishu.cn/sheets/abc','app')
        self.assertEqual(len(choices['choices']),2)
        self.assertFalse(any('/values/' in c for c in self.calls))
        result=self.client.read_script('https://example.feishu.cn/sheets/abc','app','one')
        self.assertEqual(result['sheets'][0]['rows'][1],['1','','350ml'])
        self.assertEqual(result['source']['range'],'one!A1:D10')
        self.assertEqual(result['source']['requested_range'], '')
        self.assertIn('350ml',result['content'])
        selected = self.client.read_script('https://example.feishu.cn/sheets/abc', 'app', 'one', 'a1:c2')
        self.assertEqual(selected['source']['requested_range'], 'A1:C2')

    def test_url_query_sheet_and_docx(self):
        result=self.client.read_script('https://example.feishu.cn/sheets/abc?sheet=two','app')
        self.assertEqual(result['source']['sheet_id'],'two')
        result=self.client.read_script('https://example.feishu.cn/docx/xyz','app')
        self.assertEqual(result['content'],'完整正文')
        self.assertIn('纯文本',result['source']['warning'])

    def test_refresh_tracks_sheet_growth_and_preserves_deliberately_selected_or_legacy_bounds(self):
        from core import Store
        from review_routes import post
        from review_workflow import source_key
        store = Store(Path(self.tmp.name) / 'review.db', seed=False)
        project = store.create_project('工作表')
        creator = store.create_creator(project['id'], '作者')
        url = 'https://example.feishu.cn/sheets/abc'
        server = SimpleNamespace(feishu=self.client, store=store)
        scripts = {}
        for mode in ('whole', 'selected', 'legacy'):
            first = self.client.read_script(url, 'app', 'one', '' if mode == 'whole' else 'A1:D10')
            if mode == 'legacy':
                del first['source']['requested_range']
            package = dict(body=first['content'], sheets=first['sheets'], source=first['source'])
            scripts[mode] = store.create_script(project['id'], creator['id'], mode, first['content'],
                                                package, intake=dict(identity='app'))

        def expanded_sheet(path, *args, **kwargs):
            if '/tools/invoke_read' in path:return dict(data={})
            if 'sheets/query' in path:
                return dict(data=dict(sheets=[dict(sheet_id='one', title='脚本',
                                                   grid_properties=dict(row_count=11, column_count=4))]))
            if path.endswith('/metainfo'):return dict(data=dict(sheets=[dict(sheetId='one',merges=[])]))
            if 'FormattedValue' in path:return dict(data=dict(valueRange=dict(values=[])))
            span = unquote(path)
            self.assertTrue('one!A1:D11' in span or 'one!A1:D10' in span, span)
            cells = [['原有行']] * 10
            if 'one!A1:D11' in span:
                cells.append(['返稿新增一行'])
            return dict(data=dict(valueRange=dict(values=cells)))

        with patch.object(self.client, '_call', side_effect=expanded_sheet), patch.object(self.client, 'comments', return_value=[]):
            for mode, script in scripts.items():
                with self.subTest(mode=mode):
                    original = store.snapshot(script['id'])['version']['package']
                    updated = post(server, '/api/review/refresh', dict(script_id=script['id'], base_version_id=script['current_version_id']))
                    run = store.create_run(script['id'], 'review', 'test', [], dialogue=True,
                                           instruction='看这版表格', base_version_id=updated['version_id'])
                    current = run['snapshot']['version']['package']
                    self.assertEqual(source_key(original), source_key(current))
                    self.assertEqual('返稿新增一行' in current['body'], mode == 'whole')
                    self.assertEqual(len(current['sheets'][0]['rows']), 11 if mode == 'whole' else 10)

    def test_sheet_layout_respects_selected_range_and_matches_runs_to_original(self):
        fields = dict(start_row_index=3,start_column_index=2,end_row_index=4,end_column_index=10)
        selected = dict(sheet_id='one',title='分镜',merges=[fields],grid_properties=dict(row_count=20,column_count=10))
        def read(url,*args,token):
            if '/tools/invoke_read' in url:return dict(data={})
            if 'sheets/query' in url:
                return dict(data=dict(sheets=[selected]))
            if 'FormattedValue' in url:
                self.assertIn('one!C4:F5',unquote(url))
                parts = [dict(text='保留'),dict(text='重写',segmentStyle=dict(style=dict(foreColor='#ff0011',strikeThrough=True)))]
                return dict(data=dict(valueRange=dict(values=[['改了标题'],['一',parts]])))
            return dict(data=dict(valueRange=dict(values=[['广告脚本'],['一','保留重写']])))
        with patch.object(self.client,'token',return_value='T'),patch.object(self.client,'_call',side_effect=read):
            table = self.client.read_script('https://example.feishu.cn/sheets/abc','app','one','C4:F10')['sheets'][0]
        self.assertEqual(table['layout']['merges'],[[0,0,1,4]])
        self.assertEqual(table['rows'][0],['广告脚本','','',''])
        self.assertEqual(table['layout']['cells'],{'1,1':{'runs':[{'text':'保留'},{'text':'重写','color':'#FF0011','strike':True}]}})

    def test_text_intake_survives_unavailable_optional_layout(self):
        transport = self.transport
        def limited(url,*args):
            if url.endswith('/metainfo') or 'FormattedValue' in url:
                raise ValidationError('样式权限不可用')
            return transport(url,*args)
        self.client.request = limited
        sheet = self.client.read_script('https://example.feishu.cn/sheets/abc','app','one')['sheets'][0]
        self.assertEqual(sheet['rows'][1],['1','','350ml'])
        self.assertNotIn('layout',sheet)

    def test_display_uses_scoped_read_tools_and_keeps_styles_on_blank_merged_fields(self):
        def reply(url,method,headers,body):
            if '/tools/invoke_read' in url:
                self.assertEqual(method,'POST')
                tool = json.loads(body)
                args = json.loads(tool['input'])
                self.assertEqual((args['excel_id'],args['sheet_id']),('abc','one'))
                if tool['tool_name']=='get_cell_ranges':
                    self.assertEqual(args['ranges'],['A1:D2'])
                    data = dict(ranges=[dict(row_indices=[1],col_indices=['A'],cells=[[dict(cell_styles={'background_color':'#ffcc00'})]])])
                else:
                    self.assertEqual((tool['tool_name'],args['range']),('get_sheet_structure','A1:D2'))
                    data = dict(row_heights=[dict(rows='1',height=35)],col_widths=[dict(cols='A:D',width=150)])
                return dict(data=dict(output=json.dumps(data)))
            if '/values/' in url:
                return dict(data=dict(valueRange=dict(values=[['档期'],['字幕','时长']])))
            if url.endswith('/metainfo'):
                return dict(data=dict(sheets=[dict(sheetId='one',merges=[dict(startRowIndex=0,startColumnIndex=1,rowCount=1,columnCount=3)])]))
            return self.transport(url,method,headers,body)
        self.client.request = reply
        result = self.client.read_script('https://example.feishu.cn/sheets/abc','app','one')
        self.assertNotIn('layout_partial',result['source'])
        layout = result['sheets'][0]['layout']
        self.assertEqual(layout['merges'],[[0,1,1,3]])
        self.assertEqual(layout['heights'],{'0':35})
        self.assertEqual(layout['widths']['3'],150)
        self.assertEqual(layout['cells'],{'0,0':{'bg':'#FFCC00'}})

    def test_bad_url_bad_range_and_large_range_never_read_values(self):
        for url,sheet,span in [('https://evil.test/abc','one',''),('https://example.feishu.cn/sheets/abc','unknown',''),('https://example.feishu.cn/sheets/abc','one','A1:AZ999')]:
            with self.assertRaises(ValidationError):self.client.read_script(url,'app',sheet,span)
        self.assertFalse(any('/values/' in c for c in self.calls))

    def test_scopes_are_opt_in_and_change_invalidates_authorization(self):
        self.assertIn('sheets:spreadsheet:readonly',self.client.scope)
        self.assertIn('docx:document:readonly',self.client.scope)
        self.client.vault.update(access_token='old',refresh_token='old')
        self.client.save(dict(app_id='test',script_enabled=False))
        self.assertNotIn('access_token',self.client.vault)
        with self.assertRaises(ValidationError):self.client.read_script('https://example.feishu.cn/docx/xyz','app')


if __name__=='__main__':unittest.main()
