import json
import unittest
from unittest.mock import Mock
from urllib.parse import unquote

from domain import Conflict, ValidationError
from feishu_cli import CLIReader
from feishu_sheet_output import INSERT_COLOR, open_sheet


class SheetsAPI:
    """Model the v2 writes and v3 metadata used by the sheet transport."""
    def __init__(self):
        self.tabs = [dict(sheet_id='source', title='原脚本', grid_properties=dict(row_count=4, column_count=3))]
        self.cells = []
        self.writes = []
        self.drop_style = False
        self.read_script = Mock(return_value=dict(sheets=[dict(name='原脚本', rows=[['画面', '口播']],
                                                               start_row=4, start_col=2)]))

    def token(self, identity):
        return 'access'

    def _call(self, url, method='GET', values=None, token=None):
        if '/wiki/v2/' in url:
            return dict(data=dict(node=dict(obj_type='sheet', obj_token='book')))
        if url.endswith('/sheets/query'):
            return dict(data=dict(sheets=list(self.tabs)))
        if '/values/' in url:
            if 'result!' not in unquote(url):
                raise AssertionError('Unexpected writeback target')
            if not self.cells:
                return dict(data=dict(valueRange=dict(range='', values=None)))
            return dict(data=dict(valueRange=dict(values=self.cells)))
        self.writes.append((method, url.rsplit('/', 1)[-1], values))
        if url.endswith('sheets_batch_update'):
            props = values['requests'][0]['addSheet']['properties']
            self.tabs.append(dict(sheet_id='result', title=props['title'],
                                  grid_properties=dict(row_count=1, column_count=1)))
            return dict(data=dict(replies=[dict(addSheet=dict(properties=dict(sheetId='result', **props)))]))
        if url.endswith('dimension_range'):
            spec = values['dimension']
            axis = 'row_count' if spec['majorDimension'] == 'ROWS' else 'column_count'
            self.tabs[-1]['grid_properties'][axis] += spec['length']
            return dict(data=dict(addCount=spec['length'],majorDimension=spec['majorDimension']))
        if url.endswith('/values'):
            self.cells = values['valueRange']['values']
            if self.drop_style:
                self.cells[0][0] = '旧（新）'
            return dict(data=dict(updatedRange=values['valueRange']['range']))
        raise AssertionError(url)


class SheetOutputTests(unittest.TestCase):
    def setUp(self):
        self.api = SheetsAPI()
        self.source = dict(url='https://sample.feishu.cn/wiki/page?sheet=source', sheet_id='source',
                           range='source!B4:C7', requested_range='B4:C7')
        self.book = open_sheet(self.api, self.source)
        self.edit = [dict(kind='delete',text='旧'), dict(kind='insert',text='（新）')]

    def test_wiki_binding_and_original_selection(self):
        self.assertEqual(self.book.workbook, 'book')
        self.assertEqual(self.book.read_source()['start_row'], 4)
        self.api.read_script.assert_called_with('https://sample.feishu.cn/sheets/book','user','source','B4:C7',
                                                include_layout=False)
        original = dict(self.source, requested_range='')
        open_sheet(self.api, original).read_source()
        self.assertEqual(self.api.read_script.call_args.args[-1], '')
        with self.assertRaises(Conflict):
            open_sheet(self.api, dict(self.source, range='other!A1:F3'))
        self.assertEqual(self.book.url_for('result'),'https://sample.feishu.cn/wiki/page?sheet=result')
        self.assertFalse(self.api.writes)

    def test_rich_text_round_trip_expands_new_tab_and_retries_without_writes(self):
        self.assertIsNone(self.book.find_tab('修订版'))
        target = self.book.create_tab('修订版')
        self.assertEqual(self.book.find_tab('修订版'), target)
        with self.assertRaises(Conflict):
            self.book.create_tab('修订版')
        expected = [[self.edit, '001', '=SUM(A1:A2)'], ['', '分镜', '']]
        self.book.write_grid(target, expected)
        self.assertEqual(self.book.read_grid(target, 2, 3), expected)
        self.assertEqual([(m,op) for m,op,_ in self.api.writes], [
            ('POST','sheets_batch_update'), ('POST','dimension_range'), ('POST','dimension_range'), ('PUT','values')])
        values = self.api.writes[-1][2]['valueRange']
        self.assertEqual(values['range'], 'result!A1:C2')
        self.assertEqual(values['values'][0], [
            [dict(type='text',text='旧',segmentStyle=dict(strikeThrough=True)),
             dict(type='text',text='（新）',segmentStyle=dict(foreColor=INSERT_COLOR))],
            dict(type='text',text='001'), dict(type='text',text='=SUM(A1:A2)')])
        self.book.write_grid(target, expected)
        self.assertEqual(len(self.api.writes), 4)
        self.assertEqual('原脚本',self.api.tabs[0]['title'])

    def test_never_overwrites_source_or_changed_result_or_calls_unknown_api(self):
        with self.assertRaises(Conflict):
            self.book.write_grid('source', [['脚本']])
        with self.assertRaises(Conflict):
            self.book.write_grid('unknown', [['脚本']])
        self.assertFalse(self.api.writes)
        self.book.create_tab('建议版')
        for existing in [['人工改过'], [dict(type='formula', text='=1')], [5]]:
            self.api.cells = [existing]
            with self.assertRaises(Conflict):
                self.book.write_grid('result', [['脚本']])
        self.assertEqual(len(self.api.writes), 1)
        with self.assertRaises(ValidationError):
            self.book.write_grid('result', [['x' * 50001]])

    def test_write_acceptance_requires_style_readback(self):
        self.book.create_tab('修订版')
        self.api.drop_style = True
        with self.assertRaisesRegex(Conflict,'修订样式'):
            self.book.write_grid('result', [[self.edit]])
        with self.assertRaisesRegex(Conflict,'已有不同内容'):
            self.book.write_grid('result', [[self.edit]])
        count = sum(op=='values' for _,op,_ in self.api.writes)
        self.assertEqual(count, 1)

    def test_cli_only_accepts_sheet_write_methods_and_streams_json(self):
        cli = Mock()
        cli._run.return_value = json.dumps(dict(ok=True,data=dict(updatedCells=1)))
        reader = CLIReader(cli)
        values = dict(valueRange=dict(range='result!A1:A1',values=[['分镜']]))
        result = reader._sheet_write_request('book','values',values,'user')
        self.assertEqual(result['data']['updatedCells'], 1)
        args, kwargs = cli._run.call_args
        self.assertEqual(args[0], ['api','PUT','/open-apis/sheets/v2/spreadsheets/book/values',
                                   '--data','-','--as','user','--format','json'])
        self.assertEqual(json.loads(kwargs['input_data']), values)
        for book,op,identity in [('bad/path','values','user'), ('book','anything','user'), ('book','values','app')]:
            with self.assertRaises(ValidationError):
                reader._sheet_write_request(book,op,values,identity)
        self.assertEqual(cli._run.call_count,1)


if __name__ == '__main__':
    unittest.main()
