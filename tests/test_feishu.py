import json,tempfile,unittest,time
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
from unittest.mock import patch
from domain import ValidationError
try:
 from feishu import Feishu
except ImportError: Feishu=None

class FeishuTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
 def tearDown(self):self.tmp.cleanup()
 def client(self,transport):
  self.assertIsNotNone(Feishu,'Feishu connector missing')
  f=Feishu(Path(self.tmp.name)/'feishu.json',8847,transport=transport)
  f.save(dict(app_id='cli_test',app_secret='secret'))
  return f
 def test_create_separate_red_paragraphs_at_sibling_index(self):
  def transport(url,method,headers,body):
   endpoint=urlsplit(url)
   self.assertEqual((method,endpoint.path),('POST','/open-apis/docx/v1/documents/Document1/blocks/Parent1/children'))
   self.assertEqual(parse_qs(endpoint.query),dict(document_revision_id=['7'],client_token=['retry-token']))
   self.assertEqual(headers['Authorization'],'Bearer test-token')
   data=json.loads(body)
   self.assertEqual(data['index'],3)
   for child, note in zip(data['children'], ['前一段','后一段'], strict=True):
    self.assertEqual(child,{'block_type':2,'text':{'elements':[{'text_run':{'content':note,'text_element_style':{'background_color':8}}}]}})
   return dict(code=0,data=dict(document_revision_id=8,children=[{'block_id':'B1'},{'block_id':'B2'}]))
  client=Feishu(Path(self.tmp.name)/'feishu.json',8847,transport=transport)
  self.assertEqual(client.insert_annotation_paragraphs('Document1',7,'retry-token','Parent1',3,['前一段','后一段'],'test-token'),(8,['B1','B2']))

 def test_incomplete_creation_receipt_preserves_uncertainty(self):
  client=Feishu(Path(self.tmp.name)/'feishu.json',8847,transport=lambda *_:dict(code=0,data=dict(document_revision_id=8,children=[])))
  with self.assertRaisesRegex(ValidationError,'回执不完整'):
   client.insert_annotation_paragraphs('Doc',7,'retry-token','Root',1,['新增'],'test-token')

 def test_clean_suggestion_uses_native_heading_and_updates_only_managed_body(self):
  calls = []
  def transport(url, method, headers, body):
   calls.append((method, urlsplit(url), json.loads(body)))
   if method == 'POST':
    return dict(code=0, data=dict(document_revision_id=9, children=[{'block_id':'Title'}, {'block_id':'Body'}]))
   return dict(code=0, data=dict(document_revision_id=10, blocks=[{'block_id':'Body'}]))
  client = Feishu(Path(self.tmp.name)/'client.json', 8847, transport=transport)
  paragraphs = ['改写后的标题', '', '这是正文。' * 420, '新增结尾☕']
  rev, ids = client.create_suggestion_blocks('Doc', 8, 'create-token', 'Doc', 6, '第7篇 · 建议稿', paragraphs, 'test')
  self.assertEqual((rev, ids), (9, ['Title','Body']))
  method, url, data = calls[0]
  self.assertEqual((method, url.path, data['index']), ('POST', '/open-apis/docx/v1/documents/Doc/blocks/Doc/children', 6))
  heading, body = data['children']
  self.assertEqual(heading, dict(block_type=5, heading3=dict(elements=[dict(text_run=dict(content='第7篇 · 建议稿'))])))
  elements = body['text']['elements']
  self.assertEqual(''.join(e['text_run']['content'] for e in elements), '\n'.join(paragraphs))
  self.assertTrue(all(set(e['text_run']) == {'content'} for e in elements))
  self.assertEqual(client.update_suggestion_body('Doc', rev, 'update-token', ids[1], ['新标题', '', '改短了。'], 'test'), 10)
  method, url, data = calls[1]
  self.assertEqual((method, url.path), ('PATCH', '/open-apis/docx/v1/documents/Doc/blocks/batch_update'))
  self.assertEqual(parse_qs(url.query)['document_revision_id'], ['9'])
  self.assertEqual(data['requests'], [dict(block_id='Body', update_text_elements=dict(elements=[
      dict(text_run=dict(content='新标题\n\n改短了。'))]))])

 def test_wrong_update_receipt_is_not_recorded_as_a_success(self):
  response = dict(code=0, data=dict(document_revision_id=9, blocks=[{'block_id':'Different'}]))
  client = Feishu(Path(self.tmp.name)/'client.json', 8847, transport=lambda *_: response)
  with self.assertRaisesRegex(ValidationError, '回执不完整'):
   client.update_suggestion_body('Doc', 8, 'token', 'Body', ['建议'], 'user')

 def test_all_comment_and_reply_pages_and_flags(self):
  calls=[]
  def transport(url,method,headers,body):
   calls.append(url)
   if 'tenant_access_token' in url:return dict(code=0,tenant_access_token='T',expire=7200)
   if '/replies' in url:
    return dict(code=0,data=dict(items=[dict(reply_id='r2' if 'page_token=' in url else 'r1',user_id='u',content=dict(elements=[dict(type='text_run',text_run=dict(text='Second' if 'page_token=' in url else 'First'))]))],has_more='page_token=' not in url,page_token='next'))
   return dict(code=0,data=dict(items=[dict(comment_id='c1',quote='original',is_solved=False)],has_more=False))
  f=self.client(transport);result=f.comments(dict(file_type='docx',file_token='doc',identity='app'))
  self.assertEqual(len(result),1);self.assertIn('First',result[0]['text']);self.assertIn('Second',result[0]['text'])
  for whole in ('true','false'):
   for solved in ('true','false'):self.assertTrue(any('is_whole='+whole in c and 'is_solved='+solved in c for c in calls))
 def test_partial_read_is_error_not_empty_success(self):
  def transport(url,*args):
   if 'tenant_access_token' in url:return dict(code=0,tenant_access_token='T',expire=7200)
   if 'page_token=' in url:raise ValidationError('Network interrupted')
   return dict(code=0,data=dict(items=[],has_more=True,page_token='next'))
  with self.assertRaises(ValidationError):self.client(transport).comments(dict(file_type='docx',file_token='doc',identity='app'))
 def test_oauth_state_single_use_and_rotated_refresh_persisted(self):
  exchanges=[]
  def transport(url,method,headers,body):
   exchanges.append(body)
   return dict(code=0,access_token='A',expires_in=7200,refresh_token='R2',refresh_token_expires_in=86400)
  f=self.client(transport);url=f.authorize_url()
  import urllib.parse
  state=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)['state'][0]
  with self.assertRaises(ValidationError):f.callback('wrong','code')
  f.callback(state,'code');self.assertTrue(f.public()['user_connected'])
  with self.assertRaises(ValidationError):f.callback(state,'code')
  self.assertIn('code_verifier=',exchanges[0].decode())
  f.vault['expires_at']=0;f.vault['refresh_token']='R1'
  self.assertEqual(f.token('user'),'A');self.assertEqual(f.vault['refresh_token'],'R2')
  self.assertNotIn('R2',str(f.public()));self.assertNotIn('secret',str(f.public()))

if __name__=='__main__':unittest.main()
