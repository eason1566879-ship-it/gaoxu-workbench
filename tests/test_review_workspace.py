import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core import Store
from domain import ValidationError, Conflict
from content import normalise_package
from agent import Agent
from tests.review_test_helpers import review_answer


def workbook():
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="脚本" sheetId="1" r:id="rId1"/><sheet name="要求" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>镜头</t></is></c><c r="C1" t="inlineStr"><is><t>口播</t></is></c></row><row r="3"><c r="A3"><v>1</v></c><c r="C3" t="inlineStr"><is><t>轻量杯</t></is></c></row></sheetData></worksheet>')
        z.writestr('xl/worksheets/sheet2.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>必须提及350ml</t></is></c></row></sheetData></worksheet>')
    return output.getvalue()


class IntakeTests(unittest.TestCase):
    def test_selected_excel_scope_controls_text_comments_and_image_inputs(self):
        from script_intake import import_script
        from xlsx_display import display_number
        self.assertEqual(display_number('46349','yyyy-mm-dd',False),('2026-11-23',True))
        self.assertEqual(display_number('1','yyyy-mm-dd',True),('1904-01-02',True))
        self.assertEqual(display_number('0.125','0%',False),('13%',True))
        self.assertEqual(display_number('17','000000',False),('000017',True))
        self.assertFalse(display_number('3','[Red]0.00',False)[1])
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(workbook())) as src, zipfile.ZipFile(out,'w') as dest:
            for name in src.namelist():
                data = src.read(name)
                if name=='xl/workbook.xml':
                    data = data.replace(b'sheetId="2"', b'state="veryHidden" sheetId="2"')
                dest.writestr(name,data)
            for n in (1,2):
                def rel(kind, target):
                    return f'<Relationship Type="source/{kind}" Target="{target}"/>'
                dest.writestr(f'xl/worksheets/_rels/sheet{n}.xml.rels','<Relationships>'+rel('drawing',f'../drawings/drawing{n}.xml')+rel('comments',f'../comments/comment{n}.xml')+'</Relationships>')
                dest.writestr(f'xl/drawings/_rels/drawing{n}.xml.rels','<Relationships>'+rel('image',f'../media/{n}.png')+'</Relationships>')
                dest.writestr(f'xl/media/{n}.png',bytes([n]))
                dest.writestr(f'xl/comments/comment{n}.xml',f'<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><comment ref="A1"><t>Comment {n}</t></comment></comments>')
        data = out.getvalue()
        visible = import_script('test.xlsx',data)
        self.assertEqual(visible['hidden_sheets'],['要求'])
        self.assertNotIn('350ml',visible['content'])
        self.assertEqual([c['text'] for c in visible['comments']],['Comment 1'])
        self.assertEqual(visible['source']['xlsx_image_indices'],[0])
        both = import_script('test.xlsx',data,['要求'])
        self.assertIn('350ml',both['content'])
        self.assertEqual(len(both['comments']),2)
        self.assertEqual(both['source']['image_count'],'2')
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory)/'test.db',seed=False)
            pid = store.create_project('项目')['id']
            cid = store.create_creator(pid,'达人')['id']
            preview = store.previews.stage(visible,{},('file_id','test.xlsx',data))
            package = dict(body=visible['content'],sheets=visible['sheets'],source=preview['source'])
            script = store.create_script(pid,cid,'可见表',visible['content'],package)
            run = store.create_run(script['id'],'review','local')
            self.assertEqual(len([m for m in run['snapshot']['media'] if m.get('embedded')]),1)
            self.assertNotIn('350ml',run['snapshot']['version']['content'])
            old_source = dict(kind='file',name='legacy.xlsx',file_id=store.save_review_file('legacy.xlsx',data))
            old_package = dict(body=both['content'],sheets=both['sheets'],source=old_source)
            old = store.create_script(pid,cid,'旧版含隐藏表',both['content'],old_package)
            with self.assertRaisesRegex(ValidationError,'重新上传'):
                store.create_run(old['id'],'review','local')
            self.assertEqual(len(store.script(old['id'])['runs']),0)
            # Seed a completed discussion as it would have existed before the upgrade.
            with patch('script_intake.check_legacy_excel'):
                legacy_run=store.create_run(old['id'],'review','local',dialogue=True,instruction='核对旧字段')
            store.add_step(legacy_run['id'],'审核对话','旧表中的保密数据')
            store.finish_run(legacy_run['id'])
            store.confirm_review_opinion(old['id'],old['current_version_id'],legacy_run['id'],'旧表中的保密数据')
            staged = store.previews.stage(visible,dict(script_id=old['id'],base_version_id=old['current_version_id']),('file_id','legacy.xlsx',data))
            restored = store.adopt_review_read(old['id'],staged['read_id'],old['current_version_id'])
            self.assertTrue(restored['changed'])
            checked = store.create_run(old['id'],'review','local',dialogue=True,instruction='只审可见表')
            self.assertNotIn('350ml',checked['snapshot']['version']['content'])
            self.assertEqual(checked['snapshot']['conversation'],[])
            self.assertIsNone(checked['snapshot']['review_workflow']['confirmed_opinion'])
            self.assertEqual(checked['snapshot']['review_workflow']['changes_since_confirmation'],[])
            public_file = workbook()
            ordinary_source = dict(kind='file',name='ordinary.xlsx',file_id=store.save_review_file('ordinary.xlsx',public_file))
            simple = store.create_script(pid,cid,'旧版纯文字表',both['content'],dict(old_package,source=ordinary_source))
            self.assertTrue(store.create_run(simple['id'],'review','local')['id'])

    def test_hidden_axes_filter_cells_comments_and_anchored_images_and_recheck_old_import(self):
        from script_intake import import_script, check_legacy_excel
        output=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(workbook())) as source, zipfile.ZipFile(output,'w') as dest:
            for name in source.namelist():
                data=source.read(name)
                if name=='xl/worksheets/sheet1.xml':
                    data=data.replace(b'<sheetData>',b'<cols><col min="3" max="3" hidden="1"/></cols><sheetData>').replace(b'<row r="3">',b'<row r="3" hidden="1">')
                dest.writestr(name,data)
            dest.writestr('xl/worksheets/_rels/sheet1.xml.rels','<Relationships><Relationship Type="rels/comments" Target="../comments1.xml"/><Relationship Type="rels/drawing" Target="../drawings/d1.xml"/></Relationships>')
            comments=''.join(f'<comment ref="{cell}"><text><t>note {cell}</t></text></comment>' for cell in ['A1','C1','A3'])
            dest.writestr('xl/comments1.xml','<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'+comments+'</comments>')
            drawing=[];rels=[]
            for i,(col,row) in enumerate([(0,0),(2,0),(0,2)]):
                drawing.append(f'<oneCellAnchor><from><col>{col}</col><row>{row}</row></from><pic><blip r:embed="p{i}"/></pic></oneCellAnchor>')
                rels.append(f'<Relationship Id="p{i}" Type="rels/image" Target="../media/{i}.png"/>')
                dest.writestr(f'xl/media/{i}.png',bytes([i]))
            dest.writestr('xl/drawings/d1.xml','<wsDr xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'+''.join(drawing)+'</wsDr>')
            dest.writestr('xl/drawings/_rels/d1.xml.rels','<Relationships>'+''.join(rels)+'</Relationships>')
        blob=output.getvalue()
        result=import_script('work.xlsx',blob)
        self.assertEqual(result['sheets'][0]['rows'],[['镜头']])
        self.assertEqual([c['text'] for c in result['comments']],['note A1'])
        self.assertEqual(result['source']['xlsx_image_indices'],[0])
        self.assertIn('隐藏行列',result['source']['warning'])
        self.assertEqual(result['hidden_axes']['脚本'],[[3],[(3,3)]])
        opted=import_script('work.xlsx',blob,include_axes=['脚本'])
        self.assertIn('轻量杯',opted['content'])
        self.assertEqual(len(opted['comments']),3)
        self.assertEqual(opted['source']['xlsx_image_indices'],[0,1,2])
        self.assertNotEqual(result['source']['xlsx_scope_key'],opted['source']['xlsx_scope_key'])
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'old.db',seed=False)
            old=dict(kind='file',name='old.xlsx',xlsx_scope='selected',file_id=store.save_review_file('old.xlsx',blob))
            with store.db() as c, self.assertRaisesRegex(ValidationError,'重新上传'):
                check_legacy_excel(c,dict(source=old,sheets=result['sheets']))

    def test_retired_hidden_sheet_cannot_return_through_frozen_reference(self):
        from script_intake import check_legacy_excel
        old=dict(source=dict(kind='file',name='src.xlsx',xlsx_scope='visible-cells',
                             xlsx_scope_key='old',xlsx_included_hidden=['采购底价']),sheets=[dict(name='公开稿'),dict(name='采购底价')])
        current=dict(source=dict(kind='file',name='new.xlsx',xlsx_scope='visible-cells',
                                 xlsx_scope_key='new'),sheets=[dict(name='公开稿')])
        for subject in ('客户批准的拍摄基准','所选反馈轮次的来源稿'):
            with self.assertRaisesRegex(ValidationError,subject):
                check_legacy_excel(None,old,subject=subject,current=current)
            check_legacy_excel(None,old,subject=subject,current=old)

    def test_sparse_excel_and_sheet_names_survive(self):
        from script_intake import import_script
        result = import_script('脚本.xlsx', workbook())
        self.assertEqual([s['name'] for s in result['sheets']], ['脚本', '要求'])
        self.assertEqual(result['sheets'][0]['rows'][2], ['1', '', '轻量杯'])
        self.assertEqual(result['sheets'][0]['rows'][1], ['', '', ''])
        self.assertIn('C3', result['content'])
        self.assertIn('必须提及350ml', result['content'])

    def test_tables_are_canonical_and_survive_versioning(self):
        p = normalise_package({'body': 'stale', 'sheets': [{'name': '镜头', 'rows': [['画面', '口播'], ['拿杯', '350ml']]}], 'source': {'kind': 'file', 'name': 'a.xlsx'}})
        self.assertIn('350ml', p['body'])
        self.assertNotIn('stale', p['body'])
        with tempfile.TemporaryDirectory() as folder:
            s = Store(Path(folder)/'test.db', seed=False)
            project = s.create_project('A')
            creator = s.create_creator(project['id'], '达人')
            script = s.create_script(project['id'], creator['id'], '标题', p['body'], p)
            self.assertEqual(s.script(script['id'])['versions'][0]['package']['sheets'], p['sheets'])

    def test_invalid_table_dimensions_and_source_are_rejected(self):
        with self.assertRaises(ValidationError):
            normalise_package({'body': 'x', 'sheets': [{'name': 'x', 'rows': [['x']*31]}]})
        with self.assertRaises(ValidationError):
            normalise_package({'body': 'x', 'source': {'kind': 'feishu', 'url': 'javascript:alert(1)'}})


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'db', seed=False)
        p = self.store.create_project('A', '350ml')
        c = self.store.create_creator(p['id'], '作者')
        self.script = self.store.create_script(p['id'], c['id'], '标题', '轻量随行杯')
        self.agent = Agent(self.store)

    def tearDown(self):
        self.agent.pool.shutdown(wait=True)
        self.tmp.cleanup()

    def chat(self, text, base=None):
        return self.store.create_run(self.script['id'], 'review', 'mock', instruction=text, dialogue=True, base_version_id=base or self.script['current_version_id'])

    def test_dialogue_includes_only_completed_same_script_context(self):
        first = self.chat('先检查卖点')
        self.store.add_step(first['id'], '审核对话', '缺少容量')
        self.store.finish_run(first['id'])
        other = self.store.create_script(self.script['project_id'], self.script['creator_id'], '另一篇', '秘密稿件')
        run = self.store.create_run(other['id'], 'review', 'mock', instruction='不该出现')
        self.store.add_step(run['id'], '审核报告', '秘密回复')
        self.store.finish_run(run['id'])
        second = self.chat('容量在封面，请再看')
        history = second['snapshot']['conversation']
        self.assertIn('缺少容量', str(history))
        self.assertNotIn('秘密', str(history))
        self.assertEqual(history[0]['version_id'], self.script['current_version_id'])

    def test_stale_version_and_empty_chat_are_rejected(self):
        with self.assertRaises(Conflict):
            self.chat('审一下', 'old')
        with self.assertRaises(ValidationError):
            self.chat('   ')

    def test_agent_discussion_keeps_original_and_does_not_create_memory(self):
        run = self.chat('这一点是本次特例')
        with patch('agent.Provider.complete', return_value=review_answer('明白，仅在本次审核中采用。')) as complete:
            self.agent.execute(run['id'], {'vision_enabled': False})
        self.assertIn('对话', complete.call_args.args[1])
        self.assertEqual(self.store.run(run['id'])['status'], 'completed')
        self.assertEqual(len(self.store.script(self.script['id'])['versions']), 1)
        self.assertEqual(self.store.cases(), [])


if __name__ == '__main__':
    unittest.main()
