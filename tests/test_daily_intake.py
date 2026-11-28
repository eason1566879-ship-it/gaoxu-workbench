import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from core import Store
from manuscript_fields import prepare_import_package
from script_intake import import_script


def archive(parts):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        for path, text in parts.items():
            z.writestr(path, text)
    return output.getvalue()


class DailyIntakeTests(unittest.TestCase):
    def test_windows_text_files_and_csv_preserve_chinese_and_coordinates(self):
        for encoding in ('utf-16', 'utf-8-sig', 'gb18030'):
            with self.subTest(encoding=encoding):
                text = '活动安排\n周六'
                self.assertEqual(import_script('稿件.txt', text.encode(encoding))['content'], text)
                csv_data = '门店,日期\r\n上海,周六'.encode(encoding)
                self.assertEqual(import_script('排期.csv', csv_data)['sheets'][0]['rows'],
                                 [['门店', '日期'], ['上海', '周六']])

    def word(self, body):
        return archive({
            'word/document.xml': '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>' + body + '<w:sectPr><w:footerReference w:type="default" r:id="f1"/></w:sectPr></w:body></w:document>',
            'word/_rels/document.xml.rels': '<Relationships><Relationship Id="f1" Type="rels/footer" Target="footer1.xml"/></Relationships>',
            'word/footer1.xml': '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>只限指定门店</w:t><w:br/><w:t>活动截止周日</w:t></w:r></w:p></w:ftr>',
        })

    def test_manual_word_breaks_preserve_title_tags_and_body(self):
        result = import_script('手动换行.docx', self.word('<w:p><w:r><w:t>标题：秋季茶饮</w:t><w:br/><w:t>话题：#秋季限定</w:t><w:cr/><w:t>请核对档期</w:t></w:r></w:p>'))
        self.assertIn('标题：秋季茶饮\n话题：#秋季限定\n请核对档期', result['content'])
        package = prepare_import_package(dict(body=result['content'], source=result['source']))
        self.assertEqual(package['publish_title'], '秋季茶饮')
        self.assertEqual(package['tags'], ['秋季限定'])

    def test_footer_reaches_preview_saved_manuscript_and_review_snapshot(self):
        result = import_script('分段稿.docx', self.word('<w:p><w:r><w:t>正文：秋季活动</w:t></w:r></w:p>'))
        self.assertIn('[页脚]\n只限指定门店\n活动截止周日', result['content'])
        self.assertIn('页脚', result['source']['warning'])
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'test.db', seed=False)
            project = store.create_project('测试项目')
            creator = store.create_creator(project['id'], '测试达人')
            script = store.create_script(project['id'], creator['id'], '稿件', result['content'], dict(body=result['content'], source=result['source']))
            run = store.create_run(script['id'], 'review', 'test', instruction='检查活动范围', dialogue=True, base_version_id=script['current_version_id'])
            self.assertIn('只限指定门店', run['snapshot']['version']['content'])

    def test_excel_comments_keep_sheet_cell_and_author_through_review_context(self):
        ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        parts = {
            'xl/workbook.xml': '<workbook xmlns="' + ns + '" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="门店版" sheetId="1" r:id="r1"/><sheet name="电商版" sheetId="2" r:id="r2"/></sheets></workbook>',
            'xl/_rels/workbook.xml.rels': '<Relationships><Relationship Id="r1" Target="worksheets/sheet1.xml"/><Relationship Id="r2" Target="worksheets/sheet2.xml"/></Relationships>',
        }
        for i, author, text in [(1, '门店客户', '改为周六'), (2, '电商客户', '改为周日')]:
            parts[f'xl/worksheets/sheet{i}.xml'] = f'<worksheet xmlns="{ns}"><sheetData><row r="2"><c r="A2" t="inlineStr"><is><t>活动安排</t></is></c></row></sheetData></worksheet>'
            parts[f'xl/worksheets/_rels/sheet{i}.xml.rels'] = f'<Relationships><Relationship Type="rels/comments" Target="../comments{i}.xml"/></Relationships>'
            parts[f'xl/comments{i}.xml'] = f'<comments xmlns="{ns}"><authors><author>{author}</author></authors><commentList><comment ref="A2" authorId="0"><text><t>{text}</t></text></comment></commentList></comments>'
        result = import_script('渠道稿.xlsx', archive(parts))
        expected = [('门店版!A2', '门店客户', '改为周六'), ('电商版!A2', '电商客户', '改为周日')]
        self.assertEqual([(c['location'], c.get('author'), c['text']) for c in result['comments']], expected)
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'test.db', seed=False)
            project = store.create_project('测试项目')
            creator = store.create_creator(project['id'], '测试达人')
            script = store.create_script(project['id'], creator['id'], '稿件', '待接稿')
            read = store.capture_review_read(script['id'], dict(body=result['content'], sheets=result['sheets'], source=result['source']), script['current_version_id'], comments=result['comments'])
            store.adopt_review_read(script['id'], read['id'], script['current_version_id'])
            run = store.create_run(script['id'], 'review', 'test', instruction='检查档期', dialogue=True, base_version_id=store.script(script['id'])['current_version_id'])
            self.assertEqual([(c['location'], c['author'], c['text']) for c in run['snapshot']['review_workflow']['source_comments']], expected)


if __name__ == '__main__':
    unittest.main()
