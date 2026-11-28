import unittest,io,zipfile
from domain import ValidationError
try:
 from feedback_ai import extract_text,parse_proposals,validate_recheck
except ImportError:extract_text=parse_proposals=validate_recheck=None

class FeedbackAITests(unittest.TestCase):
 def test_word_feedback_keeps_line_breaks_and_comment_paragraphs(self):
  out=io.BytesIO()
  ns='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
  with zipfile.ZipFile(out,'w') as z:
   z.writestr('word/document.xml',f'<w:document xmlns:w="{ns}"><w:p><w:r><w:t>标题</w:t><w:br/><w:t>正文</w:t></w:r></w:p></w:document>')
   z.writestr('word/comments.xml',f'<w:comments xmlns:w="{ns}"><w:comment w:id="1"><w:p><w:r><w:t>保留标题</w:t></w:r></w:p><w:p><w:r><w:t>删除价格</w:t></w:r></w:p></w:comment></w:comments>')
  text=extract_text('反馈.docx',out.getvalue())
  self.assertIn('标题\n正文',text)
  self.assertIn('保留标题\n删除价格',text)
 def test_invalid_or_missing_issue_results_rejected(self):
  self.assertIsNotNone(validate_recheck,'per issue review missing')
  with self.assertRaises(ValidationError):validate_recheck('{"items":[]}',[dict(id='a')])
  with self.assertRaises(ValidationError):validate_recheck('{"items":[{"id":"a","status":"passed","reason":"yes"}]}',[dict(id='a')])
  r=validate_recheck('{"items":[{"id":"a","status":"unclear","reason":"frames unavailable"}]}',[dict(id='a')])
  self.assertEqual(r['items'][0]['status'],'unclear')
 def test_proposals_are_bounded_and_must_be_readable(self):
  self.assertIsNotNone(parse_proposals,'feedback extraction missing')
  with self.assertRaises(ValidationError):parse_proposals('{"items":[{"text":""}]}')
  self.assertEqual(parse_proposals('{"items":[{"text":"shorten title","location":"title"}]}')[0]['text'],'shorten title')
 def test_excel_cells_include_sheet_and_position(self):
  self.assertIsNotNone(extract_text,'Excel extraction missing')
  out=io.BytesIO()
  with zipfile.ZipFile(out,'w') as z:
   z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="3"><c r="B3" t="inlineStr"><is><t>Remove this</t></is></c></row></sheetData></worksheet>')
  text=extract_text('feedback.xlsx',out.getvalue());self.assertIn('B3',text);self.assertIn('Remove this',text)
