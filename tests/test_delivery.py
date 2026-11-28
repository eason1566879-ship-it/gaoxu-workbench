import tempfile,unittest,json,io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from core import Store,Conflict,ValidationError

class DeliveryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(self.tmp.name)/'db',seed=False)
  p=self.s.create_project('A');c=self.s.create_creator(p['id'],'Creator');self.script=self.s.create_script(p['id'],c['id'],'Task','Original')
 def tearDown(self):self.tmp.cleanup()
 def test_feedback_origin_follows_selected_versions_adopted_source_and_identity(self):
  sid=self.script['id'];v1=self.script['current_version_id']
  self.s.new_round(sid,'script',v1)
  def adopt(version,token,body,identity):
   package={'body':body,'source':{'kind':'feishu','url':'https://example.feishu.cn/docx/'+token}}
   return self.s.capture_review_read(sid,package,version,identity=identity,adopt=True)['version_id']
  v2=adopt(v1,'Old','原稿 A','app')
  self.s.new_round(sid,'script',v2)
  v3=self.s.save_version(sid,'本地修改','编辑',v2)['id']
  self.s.new_round(sid,'script',v3)
  v4=adopt(v3,'New','原稿 B','user')
  self.s.new_round(sid,'script',v4)
  rounds=self.s.delivery(sid)['rounds']
  self.assertEqual([r['origin'] for r in rounds],[
   {'url':'https://example.feishu.cn/docx/New','identity':'user'},
   {'url':'https://example.feishu.cn/docx/Old','identity':'app'},
   {'url':'https://example.feishu.cn/docx/Old','identity':'app'},None])
  url=rounds[0]['origin']['url']
  source=self.s.add_source(sid,url,'ours','user')
  self.s.sync_feedback(source['id'],rounds[0]['id'],[{'external_id':'c','text':'请核对'}])
  replay=self.s.add_source(sid,url+'/','ours','user')
  self.assertEqual(replay['id'],source['id'])
  self.assertEqual(replay['status'],'connected')
  self.assertEqual(len(self.s.delivery(sid)['sources']),1)
 def test_quick_feedback_racing_for_same_source_joins_once_per_request(self):
  sid=self.script['id'];version=self.script['current_version_id']
  def submit(text):
   return self.s.new_round(sid,'script',version,{'text':text},version,text,join_collecting=True)
  with ThreadPoolExecutor(max_workers=3) as workers:
   results=list(workers.map(submit,['甲意见','乙意见','甲意见']))
  self.assertEqual(len({result['id'] for result in results}),1)
  stored=self.s.delivery(sid)['rounds']
  self.assertEqual(len(stored),1)
  self.assertCountEqual([item['text'] for item in stored[0]['items']],['甲意见','乙意见'])
  with self.assertRaises(Conflict):
   self.s.new_round(sid,'production',version,{'text':'另一个阶段'},version,'阶段不同',join_collecting=True)
 def test_parallel_rounds_sync_same_comment_and_keep_its_own_attachments(self):
  sid=self.script['id'];v1=self.script['current_version_id']
  one=self.s.new_round(sid,'script',v1)
  v2=self.s.save_version(sid,'改后的原稿','修改',v1)['id']
  two=self.s.new_round(sid,'script',v2)
  source=self.s.add_source(sid,'https://example.feishu.cn/docx/Abc123','client','user')['id']
  def sync(round_id,text):
   return self.s.sync_feedback(source,round_id,[dict(external_id='note',text=text)])
  self.assertEqual(sync(one['id'],'原批注')['added'],1)
  self.assertEqual(sync(two['id'],'原批注')['unchanged'],1)
  self.assertEqual(sync(two['id'],'新版批注')['added'],1)
  old=self.s.delivery(sid)['rounds'][1]['items'][0]
  file=self.s.add_evidence(one['id'],'证明.txt',b'one','text/plain')
  self.s.edit_feedback(old['id'],old['revision_id'],{'evidence_id':file['id']})
  self.assertEqual(sync(one['id'],'客户补充原批注')['updated'],1)
  two_saved,one_saved=self.s.delivery(sid)['rounds']
  self.assertEqual([(i['id'],i['text'],i['evidence_id']) for i in one_saved['items']],[(old['id'],'客户补充原批注',file['id'])])
  self.assertEqual([i['text'] for i in two_saved['items']],['新版批注'])
  with self.assertRaises(ValidationError):
   self.s.add_feedback(two['id'],dict(text='证据选错',evidence_id=file['id']))
 def test_open_rounds_follow_customer_version_in_upgraded_workspace(self):
  sid=self.script['id'];v1=self.script['current_version_id']
  first=self.s.new_round(sid,'script',v1,first_feedback={'text':'针对 V1 的开场'})
  with self.s.db(True) as db:
   db.execute('DROP INDEX collecting_round_per_version')
   db.execute("CREATE UNIQUE INDEX collecting_round ON feedback_rounds(script_id) WHERE status='collecting'")
  store=Store(self.s.path,seed=False)
  v2=store.save_version(sid,'修改开场','内部返稿',v1)['id']
  second=store.new_round(sid,'script',v2,first_feedback={'text':'针对 V2 的结尾'},source_version_id=v2)
  store.add_feedback(first['id'],dict(text='补充 V1 意见'))
  with self.assertRaises(Conflict):
   store.new_round(sid,'script',v2,source_version_id=v1)
  store.seal_round(second['id'],second['revision'])
  second_run=store.create_run(sid,'review','test',feedback_round_id=second['id'])
  self.assertEqual(second_run['snapshot']['feedback_round']['source_version_id'],v2)
  self.assertEqual([i['text'] for i in second_run['snapshot']['feedback_round']['items']],['针对 V2 的结尾'])
  store.finish_run(second_run['id'])
  stored=Store(self.s.path,seed=False).delivery(sid)['rounds']
  self.assertEqual([(r['source_version_id'],r['status']) for r in stored],[(v2,'ready'),(v1,'collecting')])
  store.seal_round(first['id'],stored[1]['revision'])
  first_run=store.create_run(sid,'review','test',feedback_round_id=first['id'])
  self.assertEqual(first_run['snapshot']['version']['id'],v2)
  self.assertEqual(first_run['snapshot']['feedback_round']['source_version_id'],v1)
  self.assertEqual([i['text'] for i in first_run['snapshot']['feedback_round']['items']],['针对 V1 的开场','补充 V1 意见'])
 def test_final_confirmation_rechecks_round_contents_and_freeze(self):
  sid=self.script['id'];version=self.script['current_version_id']
  r=self.s.new_round(sid,'production')
  first=self.s.add_feedback(r['id'],dict(text='修改片尾'))
  self.s.edit_feedback(first['id'],first['revision_id'],dict(text='价格有误，暂缓交付'))
  with self.assertRaises(Conflict):
   self.s.confirm_delivery(sid,'final',version,'当前窗口的说明',0,base_feedback=[[r['id'],'collecting',1]])
  self.s.seal_round(r['id'],2)
  with self.assertRaises(Conflict):
   self.s.confirm_delivery(sid,'final',version,'当前窗口的说明',0,base_feedback=[[r['id'],'collecting',2]])
  self.assertEqual(self.s.delivery(sid)['confirmations'],[])
  self.s.confirm_delivery(sid,'final',version,'已核对更正与冻结内容',0,base_feedback=[[r['id'],'ready',2]])
  self.assertTrue(self.s.script(sid)['archived_at'])
 def test_evidence_retries_match_round_filename_and_contents(self):
  sid=self.script['id'];r=self.s.new_round(sid,'script')
  a=self.s.add_evidence(r['id'],'a.txt',b'one','text/plain')
  retry=self.s.add_evidence(r['id'],'a.txt',b'one','text/plain')
  self.assertEqual(a['id'],retry['id'])
  self.assertTrue(retry['already_saved'])
  self.s.add_evidence(r['id'],'a.txt',b'two','text/plain')
  self.s.add_evidence(r['id'],'b.txt',b'one','text/plain')
  self.assertEqual(self.s.delivery(sid)['rounds'][0]['revision'],3)

 def test_manual_feedback_receipt_replays_first_and_existing_item_once(self):
  sid=self.script['id'];v=self.script['current_version_id']
  args=(sid,'script',v,dict(text='首次意见'),v)
  first=self.s.new_round(*args,request_id='first')
  self.assertEqual(self.s.new_round(*args,request_id='first')['id'],first['id'])
  item=self.s.add_feedback(first['id'],dict(text='新的意见'),request_id='add')
  self.s.seal_round(first['id'],2)
  reopened=type(self.s)(self.s.path,seed=False)
  self.assertEqual(reopened.add_feedback(first['id'],dict(text='新的意见'),request_id='add')['id'],item['id'])
  with self.assertRaises(Conflict):self.s.add_feedback(first['id'],dict(text='不同意见'),request_id='add')
  self.assertEqual(len(self.s.delivery(sid)['rounds'][0]['items']),2)

 def test_shortcut_archive_rechecks_rounds_including_frozen_items(self):
  sid=self.script['id'];v=self.script['current_version_id']
  r=self.s.new_round(sid,'production',first_feedback=dict(text='暂缓'))
  with self.assertRaises(Conflict):self.s.set_script_lifecycle(sid,'finish',v,0,[])
  self.s.seal_round(r['id'],1)
  with self.assertRaises(Conflict):self.s.set_script_lifecycle(sid,'finish',v,0,[[r['id'],'collecting',1]])
  self.assertTrue(self.s.set_script_lifecycle(sid,'finish',v,0,[[r['id'],'ready',1]])['archived_at'])
 def test_final_confirmation_and_archive_share_revision_and_active_run_guard(self):
  sid=self.script['id'];version=self.script['current_version_id']
  run=self.s.create_run(sid,'review','test')
  with self.assertRaises(Conflict):self.s.confirm_delivery(sid,'final',version,'成片已确认',0)
  self.assertEqual(self.s.delivery(sid)['confirmations'],[])
  self.s.finish_run(run['id'])
  self.s.confirm_delivery(sid,'final',version,'成片已确认',0)
  detail=self.s.script(sid)
  self.assertEqual(detail['finalized_version_id'],version)
  self.assertTrue(detail['archived_at'])
  self.assertEqual(detail['lifecycle_revision'],1)
  with self.assertRaises(Conflict):self.s.set_script_lifecycle(sid,'delete',version,0)
  self.s.set_script_lifecycle(sid,'reopen',version,1)
  with self.assertRaises(Conflict):self.s.confirm_delivery(sid,'final',version,'旧窗口',0)
  self.assertEqual(len(self.s.delivery(sid)['confirmations']),1)

 def test_existing_item_can_bind_late_evidence_and_preserves_previous_revision(self):
  sid=self.script['id'];round=self.s.new_round(sid,'script')
  item=self.s.add_feedback(round['id'],dict(text='客户意见'))
  evidence=self.s.add_evidence(round['id'],'feedback.txt',b'note','text/plain')
  self.s.edit_feedback(item['id'],item['revision_id'],dict(evidence_id=evidence['id']))
  updated=self.s.delivery(sid)['rounds'][0]
  self.assertEqual([h['payload']['evidence_id'] for h in updated['items'][0]['history']],[None,evidence['id']])
  with self.assertRaises(Conflict):self.s.edit_feedback(item['id'],item['revision_id'],dict(evidence_id=None))
  sealed=self.s.seal_round(round['id'],updated['revision'])
  self.assertEqual(sealed['snapshot']['items'][0]['evidence_id'],evidence['id'])
  with self.assertRaises(ValidationError):self.s.edit_feedback(item['id'],updated['items'][0]['revision_id'],dict(evidence_id=None))

 def test_resync_keeps_attached_local_evidence_within_its_round(self):
  sid=self.script['id'];r=self.s.new_round(sid,'script')
  src=self.s.add_source(sid,'https://example.feishu.cn/docx/Abc123','client','user')
  comment=dict(external_id='first',text='初次意见')
  self.s.sync_feedback(src['id'],r['id'],[comment])
  item=self.s.delivery(sid)['rounds'][0]['items'][0]
  evidence=self.s.add_evidence(r['id'],'补充.txt',b'note','text/plain')
  self.s.edit_feedback(item['id'],item['revision_id'],dict(evidence_id=evidence['id']))
  self.s.sync_feedback(src['id'],r['id'],[dict(comment,text='补充意见')])
  current=self.s.delivery(sid)['rounds'][0]
  self.assertEqual(current['items'][0]['evidence_id'],evidence['id'])
  self.s.seal_round(r['id'],current['revision'])
  second=self.s.new_round(sid,'production')
  self.s.sync_feedback(src['id'],second['id'],[dict(comment,text='下一轮意见')])
  next_item=self.s.delivery(sid)['rounds'][0]['items'][0]
  self.assertIsNone(next_item['evidence_id'])
  with self.assertRaises(ValidationError):self.s.edit_feedback(next_item['id'],next_item['revision_id'],dict(evidence_id=evidence['id']))
 def test_first_feedback_and_round_commit_together(self):
  script_id=self.script['id'];version=self.script['current_version_id']
  with self.assertRaises(ValidationError):
   self.s.new_round(script_id,'script',version,first_feedback={'text':''})
  self.assertEqual(self.s.delivery(script_id)['rounds'],[])
  with self.assertRaises(Conflict):
   self.s.new_round(script_id,'script','stale',first_feedback={'text':'client feedback'})
  self.assertEqual(self.s.delivery(script_id)['rounds'],[])
  r=self.s.new_round(script_id,'production',version,first_feedback={'text':'client feedback'})
  stored=self.s.delivery(script_id)['rounds'][0]
  self.assertEqual((r['id'],r['revision']),(stored['id'],1))
  self.assertEqual((stored['source_version_id'],stored['phase']),(version,'production'))
  self.assertEqual([i['text'] for i in stored['items']],['client feedback'])
  with self.assertRaises(Conflict):
   self.s.new_round(script_id,'production',version,first_feedback={'text':'client feedback'})
  self.assertEqual(len(self.s.delivery(script_id)['rounds']),1)
 def test_round_freezes_feedback_and_rejects_stale_submission(self):
  self.assertTrue(hasattr(self.s,'new_round'),'feedback rounds missing')
  r=self.s.new_round(self.script['id'],'script');item=self.s.add_feedback(r['id'],dict(text='Delete opening',location='title'))
  with self.assertRaises(Conflict):self.s.seal_round(r['id'],0)
  r=self.s.seal_round(r['id'],1)
  with self.assertRaises(ValidationError):self.s.add_feedback(r['id'],dict(text='Late request'))
  run=self.s.create_run(self.script['id'],'review','test',feedback_round_id=r['id'])
  self.assertEqual(run['snapshot']['feedback_round']['items'][0]['text'],'Delete opening')
  self.s.set_feedback_status(item['id'],'done',item['revision_id'])
  self.assertEqual(self.s.run(run['id'])['snapshot']['feedback_round']['items'][0]['status'],'pending')
 def test_sync_deduplicates_and_updates_with_history_and_late_changes(self):
  self.assertTrue(hasattr(self.s,'sync_feedback'),'feedback synchronization missing')
  r=self.s.new_round(self.script['id'],'script');src=self.s.add_source(self.script['id'],'https://example.feishu.cn/docx/Abc123','client','user')
  a=dict(external_id='c1',text='First request',quote='Opening',resolved=False)
  self.assertEqual(self.s.sync_feedback(src['id'],r['id'],[a])['added'],1)
  self.assertEqual(self.s.sync_feedback(src['id'],r['id'],[a])['unchanged'],1)
  b=dict(a,text='Updated request',resolved=True)
  self.assertEqual(self.s.sync_feedback(src['id'],r['id'],[b])['updated'],1)
  r=self.s.delivery(self.script['id'])['rounds'][0];self.assertEqual(r['items'][0]['status'],'pending')
  self.assertEqual(len(r['items'][0]['history']),2)
  self.s.seal_round(r['id'],r['revision'])
  newer=self.s.new_round(self.script['id'],'production')
  self.s.sync_feedback(src['id'],newer['id'],[dict(b,text='Late reply')])
  self.assertEqual(self.s.delivery(self.script['id'])['rounds'][1]['snapshot']['items'][0]['text'],'Updated request')
 def test_source_and_round_cannot_cross_tasks(self):
  self.assertTrue(hasattr(self.s,'new_round'),'round isolation missing')
  p=self.s.create_project('B');c=self.s.create_creator(p['id'],'Other');other=self.s.create_script(p['id'],c['id'],'Other','Text')
  r=self.s.new_round(other['id'],'script');src=self.s.add_source(self.script['id'],'https://x.feishu.cn/sheets/XYZ','ours','app')
  with self.assertRaises(ValidationError):self.s.sync_feedback(src['id'],r['id'],[dict(external_id='1',text='No')])
  with self.assertRaises(ValidationError):self.s.create_run(self.script['id'],'review','test',feedback_round_id=r['id'])
 def test_baseline_and_evidence_survive_later_versions(self):
  self.assertTrue(hasattr(self.s,'confirm_delivery'),'delivery baseline missing')
  self.s.confirm_delivery(self.script['id'],'script',self.script['current_version_id'],'Customer confirmed in Feishu')
  r=self.s.new_round(self.script['id'],'production');e=self.s.add_evidence(r['id'],'feedback.txt',b'customer feedback','text/plain')
  self.s.save_version(self.script['id'],'New','edit',self.script['current_version_id'])
  detail=self.s.delivery(self.script['id']);self.assertEqual(detail['confirmations'][0]['version_id'],self.script['current_version_id'])
  self.assertEqual(self.s.evidence(e['id'])[1],b'customer feedback')
  self.assertEqual(self.s.script(self.script['id'])['versions'][-1]['package']['asset_ids'],[])

 def test_review_without_round_still_contains_approved_script(self):
  self.s.confirm_delivery(self.script['id'],'script',self.script['current_version_id'],'Confirmed')
  self.s.save_version(self.script['id'],'Production content','New',self.script['current_version_id'])
  run=self.s.create_run(self.script['id'],'review','test')
  self.assertEqual(run['snapshot'].get('approved_script',{}).get('version_id'),self.script['current_version_id'])

 def test_round_creation_checks_the_version_shown_in_dialog(self):
  self.s.save_version(self.script['id'],'New content','New',self.script['current_version_id'])
  with self.assertRaises(Conflict):self.s.new_round(self.script['id'],'script',base_version_id=self.script['current_version_id'])

 def test_round_baseline_is_frozen_but_human_dispositions_are_captured_at_run(self):
  self.s.confirm_delivery(self.script['id'],'script',self.script['current_version_id'],'Approved V1')
  r=self.s.new_round(self.script['id'],'production');item=self.s.add_feedback(r['id'],dict(text='Request later waived'))
  self.s.seal_round(r['id'],1)
  new=self.s.save_version(self.script['id'],'New approved baseline','New',self.script['current_version_id'])
  self.s.confirm_delivery(self.script['id'],'script',new['id'],'Approved V2')
  self.s.set_feedback_status(item['id'],'ignored',item['revision_id'])
  run=self.s.create_run(self.script['id'],'review','test',feedback_round_id=r['id'])
  self.assertEqual(run['snapshot']['feedback_round']['approved_script']['version_id'],self.script['current_version_id'])
  self.assertEqual(run['snapshot']['feedback_round']['current_statuses'][item['id']],'ignored')
