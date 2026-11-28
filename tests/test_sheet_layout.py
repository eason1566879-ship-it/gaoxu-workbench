import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from content import apply_sheet_rewrite, normalise_package, note_for_rewrite, without_sheet_layout
from core import Store
from script_intake import import_script, normalise_sheets


def workbook():
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    parts = {
        'xl/workbook.xml': f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                           '<sheets><sheet name="脚本" r:id="s"/></sheets></workbook>',
        'xl/_rels/workbook.xml.rels': '<Relationships><Relationship Id="s" Target="worksheets/s.xml"/></Relationships>',
        'xl/theme/theme1.xml': '<theme><themeElements><clrScheme><accent1><srgbClr val="59616D"/></accent1></clrScheme></themeElements></theme>',
        'xl/styles.xml': f'<styleSheet xmlns="{ns}"><fonts><font/><font><b/><color rgb="FFFFFFFF"/></font></fonts>'
                         '<fills><fill><patternFill patternType="none"/></fill><fill><gradientFill/></fill>'
                         '<fill><patternFill patternType="solid"><fgColor theme="4"/></patternFill></fill></fills>'
                         '<cellXfs><xf/><xf fontId="1" fillId="2"><alignment horizontal="center" vertical="center"/></xf></cellXfs></styleSheet>',
        'xl/sharedStrings.xml': f'<sst xmlns="{ns}"><si><r><t>旧句</t></r>'
                                '<r><rPr><color rgb="FFFF0000"/><strike/></rPr><t>新句</t></r><rPh sb="0" eb="2"><t>注音</t></rPh></si></sst>',
        'xl/worksheets/s.xml': f'<worksheet xmlns="{ns}"><cols><col min="2" max="2" width="40"/></cols><sheetData>'
                               '<row r="1" ht="30"><c r="A1" s="1" t="inlineStr"><is><t>广告脚本</t></is></c></row>'
                               '<row r="2" hidden="1"><c r="A2" s="1" t="inlineStr"><is><t>隐藏私稿</t></is></c></row>'
                               '<row r="3"><c r="A3" t="inlineStr"><is><t>口播</t></is></c><c r="B3" t="s"><v>0</v></c></row>'
                               '</sheetData><mergeCells><mergeCell ref="A1:F1"/><mergeCell ref="A2:B2"/></mergeCells></worksheet>',
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for name, xml in parts.items():
            archive.writestr(name, xml)
    return output.getvalue()


class SheetLayoutTests(unittest.TestCase):
    def test_xlsx_preview_keeps_geometry_cell_and_inline_styles_through_saved_version(self):
        result = import_script('视频脚本.xlsx', workbook())
        sheet, = result['sheets']
        layout = sheet['layout']
        self.assertEqual(sheet['rows'][2][:2], ['口播','旧句新句'])
        self.assertEqual(len(sheet['rows'][0]), 6)
        self.assertEqual(layout['merges'], [[0,0,1,6]])
        self.assertEqual(layout['widths'], {'1':280})
        self.assertEqual(layout['heights'], {'0':40})
        self.assertEqual(layout['cells']['0,0'], dict(color='#FFFFFF', bg='#59616D', bold=True, align='center', valign='middle'))
        self.assertEqual(layout['cells']['2,1']['runs'], [dict(text='旧句'),dict(text='新句',color='#FF0000',strike=True)])
        self.assertNotIn('1,0', layout['cells'])
        self.assertNotIn('隐藏私稿', json.dumps(sheet, ensure_ascii=False))
        self.assertIn('B3：旧句新句', result['content'])
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'script.sqlite', seed=False)
            project = store.create_project('演示项目')
            creator = store.create_creator(project['id'], '拍摄达人')
            package = dict(sheets=result['sheets'], source=result['source'])
            script = store.create_script(project['id'], creator['id'], '视频脚本', result['content'], package)
            saved = store.script(script['id'])['versions'][0]['package']
            self.assertEqual(saved['sheets'], [sheet])

    def test_model_sees_cells_without_layout_and_an_edit_discards_only_stale_runs(self):
        sheet, = import_script('视频脚本.xlsx', workbook())['sheets']
        package = normalise_package(dict(sheets=[sheet]))
        visible, _ = note_for_rewrite(package)
        self.assertNotIn('layout', visible['sheets'][0])
        self.assertEqual(visible['sheets'][0]['rows'], sheet['rows'])
        snapshot = dict(note_package=package, approved_script=dict(package=package))
        self.assertNotIn('"layout"', json.dumps(without_sheet_layout(snapshot)))
        edited = apply_sheet_rewrite(package, dict(cell_edits=[dict(sheet=1,cell='B3',before='旧句新句',after='台词')]))
        self.assertNotIn('2,1', edited['sheets'][0]['layout']['cells'])
        self.assertEqual(edited['sheets'][0]['layout']['merges'], sheet['layout']['merges'])
        self.assertIn('2,1', package['sheets'][0]['layout']['cells'])

    def test_invalid_presentation_cannot_hide_text_or_supply_unrelated_runs(self):
        raw = dict(name='脚本', rows=[['标题','正文','']], layout=dict(
            merges=[[0,0,1,2],[0,1,1,2],[0,2,2,1]], cells={
                '0,1':dict(color='url(example)',bold=True,runs=[dict(text='其他稿件')]),
                '4,0':dict(bg='#FF0000')}, widths={'0':-5}, heights={'99':48}))
        sheet, = normalise_sheets([raw])
        self.assertEqual(sheet['layout'], dict(merges=[[0,1,1,2]], cells={'0,1':dict(bold=True)}))
        legacy, = normalise_sheets([dict(name='脚本',rows=[['旧版']])])
        self.assertNotIn('layout',legacy)


if __name__ == '__main__':
    unittest.main()
