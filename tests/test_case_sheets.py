import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import unquote
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from server import make_server
from feishu_scripts import ScriptReaderMixin


class FixtureSheet(ScriptReaderMixin):
    vault = {'script_enabled':True}
    header = ['序号','记录日期','卡审截图','卡审原因','达人','笔记id','卡审原因','笔记细分场景','笔记形式','修改反馈']

    def __init__(self):
        self.pages = {1:[self.header,['1','','','补充精力','小林','A1','宣传产品功效','久舞腰酸','vlog','调整措辞']],
                      401:[['2','','','封面和标题不一致','小周','A2','标题不一致','下班','图文','修改标题']]}

    def token(self,identity):
        assert identity=='user'
        return 'fixture'

    def _call(self,url,token):
        if url.endswith('sheets/query'):
            return dict(data=dict(sheets=[dict(sheet_id=s,title=s,grid_properties=dict(row_count=405,column_count=10)) for s in ('Sheet1','Sheet2')]))
        area = unquote(url).split('/values/')[1].split('?')[0]
        first = int(area.split('!A')[1].split(':')[0])
        return dict(data=dict(valueRange=dict(values=self.pages.get(first,[]))))


class ProjectSheetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.server = make_server(0,Path(temp.name),seed=False)
        self.server.feishu = self.sheet = FixtureSheet()
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(self.server.agent.pool.shutdown)
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.store = self.server.store
        self.pid = self.store.create_project('品牌 A')['id']
        self.url = 'https://example.feishu.cn/sheets/workbook'
        self.binding = [self.url,'Sheet1']

    def sync(self,**data):
        request = Request(f'http://127.0.0.1:{self.server.server_port}/api/feishu/case-sheet',
                          json.dumps(dict(project_id=self.pid,expected_binding=self.binding) | data).encode(),
                          {'Content-Type':'application/json','X-Workbench-Token':self.server.token})
        with urlopen(request) as response:
            return json.load(response)

    def test_bind_refresh_dedup_update_and_scope(self):
        self.assertEqual(len(self.sync(url=self.url,expected_binding=[])['choices']),2)
        self.assertFalse(self.store.cases())
        self.assertEqual(self.sync(url=self.url+'?sheet=Sheet1',expected_binding=[])['added'],2)
        self.assertEqual(self.sync()['unchanged'],2)
        case = next(c for c in self.store.cases() if c['original']=='补充精力')
        self.assertEqual(case['reason'],'宣传产品功效')
        self.assertEqual(case['revised'],'调整措辞')
        self.assertEqual(self.store.search_cases(self.pid,'久舞腰酸')[0]['id'],case['id'])
        other = self.store.create_project('品牌 B')['id']
        self.assertEqual(self.store.search_cases(other,'久舞腰酸'),[])
        self.sheet.pages[1][1][-1]='更换标题'
        self.sheet.pages[1].append(['3','','','结尾重复','小林','A3','文案重复'])
        result = self.sync()
        self.assertEqual((result['added'],result['updated'],result['unchanged']),(1,1,1))
        versions = self.store.case(case['id'])['versions']
        self.assertEqual([v['payload']['revised'] for v in versions],['调整措辞','更换标题'])

    def test_conflict_rolls_back_whole_refresh_and_retains_local_changes(self):
        self.sync(url=self.url,sheet_id='Sheet1',expected_binding=[])
        case=next(c for c in self.store.cases() if c['original']=='封面和标题不一致')
        self.store.save_case(case['id'],dict(case,revised='本地修改',enabled=False))
        self.sheet.pages[1][1][-1]='新反馈'
        self.sheet.pages[401][0][-1]='线上修改'
        with self.assertRaises(HTTPError) as caught:self.sync()
        self.assertEqual(caught.exception.code,409)
        self.assertEqual(next(c for c in self.store.cases() if c['original']=='补充精力')['version_number'],1)
        self.sheet.pages[401][0][-1]='修改标题'
        self.assertEqual(self.sync()['updated'],1)
        self.assertFalse(next(c for c in self.store.cases() if c['id']==case['id'])['enabled'])

    def test_sync_removal_requires_matching_preview_and_preserves_other_cases(self):
        self.sync(url=self.url,sheet_id='Sheet1',expected_binding=[])
        self.sheet.pages.pop(401)
        self.sync()
        preview=self.sync(removal='preview')['removed']
        self.assertEqual([r['key'] for r in preview],['序号/2'])
        self.assertTrue(all(c['enabled'] for c in self.store.cases()))
        with self.assertRaises(HTTPError) as exc:self.sync(removal='apply',expected_removed=[])
        self.assertEqual(exc.exception.code,409)
        self.assertEqual(self.sync(removal='apply',expected_removed=preview)['count'],1)
        self.assertEqual(self.sync(removal='preview')['removed'],[])
        self.assertEqual([c['original'] for c in self.store.cases() if c['enabled']],['补充精力'])
        self.assertEqual(self.store.search_cases(self.pid,'下班'),[])
        self.assertEqual(len(self.store.case(preview[0]['id'])['versions']),2)
