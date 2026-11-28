import base64
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from domain import ValidationError
from server import make_server


class ReviewWorkflowHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.http = make_server(0, Path(self.tmp.name), seed=False)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.http.server_port}'
        s = self.http.store
        p = s.create_project('测试')
        c = s.create_creator(p['id'], '作者')
        self.script = s.create_script(p['id'], c['id'], '标题', '原文')
        self.sid, self.base = self.script['id'], self.script['current_version_id']

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.http.agent.pool.shutdown(wait=True)
        self.thread.join()
        self.tmp.cleanup()

    def request(self, path, data=None):
        if isinstance(data,dict):
            data={'expected_model_revision':self.http.settings.public()['model_revision'],**data}
        req = urllib.request.Request(self.url+path, json.dumps(data).encode() if data is not None else None,
             {'Content-Type': 'application/json', 'X-Workbench-Token': self.http.token})
        with urllib.request.urlopen(req) as response:
            return json.loads(response.read())

    def complete_review(self):
        run = self.http.store.create_run(self.sid, 'review', 'local test', instruction='请审核正文与批注', dialogue=True)
        self.http.store.add_step(run['id'], '审核对话', '人工复核价格')
        self.http.store.finish_run(run['id'])
        return run['id']

    def test_link_opens_its_current_project_manuscript_and_sheet(self):
        store = self.http.store
        url = 'https://example.feishu.cn/sheets/sample'
        def find(link, **filters):
            return self.request('/api/review/find-link', dict(url=link, **filters))['matches']
        source = dict(kind='feishu', url=url, sheet_id='sheet1')
        read = store.capture_review_read(self.sid, dict(body='稿件一', source=source), self.base)
        self.assertEqual(find(url), [])
        adopted = store.adopt_review_read(self.sid, read['id'], self.base)
        self.assertEqual([m['id'] for m in find(url+'?sheet=sheet1')], [self.sid])
        self.assertEqual(find(url+'?sheet=sheet2'), [])
        self.assertEqual(find(url, project_id='other'), [])
        next_source = dict(kind='feishu', url='https://example.feishu.cn/docx/new')
        read = store.capture_review_read(self.sid, dict(body='稿件二', source=next_source), adopted['version_id'])
        store.adopt_review_read(self.sid, read['id'], adopted['version_id'])
        self.assertEqual(find(url), [])
        self.assertEqual(find(next_source['url']+'/?from=share')[0]['id'], self.sid)

    def test_project_retries_are_one_submission_and_new_forms_are_independent(self):
        payload = dict(name='夏季上新', brief='已核对', request_id='first-project-form')
        first = self.request('/api/projects', payload)
        self.assertEqual(self.request('/api/projects', payload)['id'], first['id'])
        with self.assertRaises(urllib.error.HTTPError) as changed:
            self.request('/api/projects', dict(payload, brief='修改的要求'))
        self.assertEqual(changed.exception.code, 409)
        second = self.request('/api/projects', dict(payload, request_id='another-project-form'))
        self.assertNotEqual(first['id'], second['id'])
        projects = [p for p in self.http.store.state()['projects'] if p['name']==payload['name']]
        self.assertEqual(len(projects), 2)

    def test_find_chat_receipt_without_submitting_or_connecting_to_a_model(self):
        lookup = dict(script_id=self.sid, request_id='lost-ui-receipt')
        self.assertIsNone(self.request('/api/review/receipt', lookup)['run_id'])
        run = self.http.store.create_run(self.sid,'review','local',skill_ids=[],instruction='核对价格',
            dialogue=True,base_version_id=self.base,request_id=lookup['request_id'])
        self.assertEqual(self.request('/api/review/receipt', lookup)['run_id'], run['id'])
        self.assertIsNone(self.request('/api/review/receipt', dict(lookup, script_id='another-script'))['run_id'])

    def test_lost_chat_receipt_reuses_run_but_a_new_submission_can_run_again(self):
        payload = dict(script_id=self.sid, base_version_id=self.base, message='核对价格', request_id='one-submit')
        with patch.object(self.http.settings, 'checked_runtime', return_value={'model':'local'}), patch.object(self.http.agent, 'submit') as submit:
            first = self.request('/api/review/chat', payload)
            self.assertEqual(self.request('/api/review/chat', payload)['id'], first['id'])
            self.http.store.finish_run(first['id'])
            self.assertEqual(self.request('/api/review/chat', payload)['id'], first['id'])
            with self.assertRaises(urllib.error.HTTPError) as mismatch:
                self.request('/api/review/chat', dict(payload, message='另一条要求'))
            self.assertEqual(mismatch.exception.code, 409)
            second = self.request('/api/review/chat', dict(payload, request_id='another-submit'))
            self.assertNotEqual(second['id'], first['id'])
            self.assertEqual(submit.call_count, 2)

    def test_chat_images_commit_with_one_turn_and_survive_retry_and_reload(self):
        from PIL import Image
        original = io.BytesIO()
        Image.new('RGB', (8, 4), 'blue').save(original, 'PNG')
        upload = urllib.request.Request(self.url+'/api/media?script='+self.sid, original.getvalue(), {
            'Content-Type':'application/octet-stream', 'X-Workbench-Token':self.http.token,
            'X-Asset-Kind':'chat_image', 'X-File-Name':'clipboard.png'})
        with urllib.request.urlopen(upload) as response:
            image_id = json.load(response)['asset']['id']
        payload = dict(script_id=self.sid, base_version_id=self.base, message='', chat_image_ids=[image_id],
                       request_id='image-only')
        with patch.object(self.http.settings, 'checked_runtime', return_value=dict(model='local')) as settings, \
                patch.object(self.http.agent, 'submit') as submit:
            with self.assertRaises(urllib.error.HTTPError) as disabled:
                self.request('/api/review/chat',payload)
            self.assertIn('图片输入', disabled.exception.read().decode())
            settings.return_value['vision_enabled'] = True
            with self.assertRaises(urllib.error.HTTPError):
                self.request('/api/review/chat',dict(payload, chat_image_ids=[image_id,'missing']))
            with self.http.store.db() as db:
                self.assertIsNone(db.execute('SELECT id FROM assets WHERE id=?',(image_id,)).fetchone())
            first = self.request('/api/review/chat',payload)
            self.assertEqual(self.request('/api/review/chat',payload)['id'], first['id'])
            self.assertIsNone(self.http.store.media_uploads.summary(image_id))
            with self.assertRaises(urllib.error.HTTPError) as mismatch:
                self.request('/api/review/chat',dict(payload, chat_image_ids=[]))
            self.assertEqual(mismatch.exception.code, 409)
            submit.assert_called_once()
            detail = self.request('/api/scripts/'+self.sid)
            self.assertEqual(detail['runs'][0]['snapshot']['chat_images'], [dict(id=image_id,name='clipboard.png')])
            self.assertEqual((detail['media'],detail['current_media']), ([],[]))
            self.assertEqual(detail['current_version_id'], self.base)
            with urllib.request.urlopen(self.url+'/api/assets/'+image_id+'?preview=1') as response:
                self.assertEqual(response.headers.get_content_type(), 'image/jpeg')
                with Image.open(io.BytesIO(response.read())) as preview:
                    self.assertEqual(preview.size, (8, 4))
            self.http.store.finish_run(first['id'],error='本地重试测试')
            next_run = self.request('/api/review/chat',dict(payload, request_id='retry', message='再读一下'))
            self.assertEqual(next_run['snapshot']['chat_images'], first['snapshot']['chat_images'])
            other = self.http.store.create_script(self.script['project_id'],self.script['creator_id'],'另一稿','独立正文')
            with self.assertRaises(urllib.error.HTTPError):
                self.request('/api/review/chat',dict(payload,request_id='cross-script',script_id=other['id'],
                                                     base_version_id=other['current_version_id']))
            self.http.store.finish_run(next_run['id'], error='测试结束')
            self.http.store.set_script_lifecycle(self.sid,'delete',self.base,0)
            with self.assertRaises(ValidationError):
                self.http.store.asset(image_id)

    def test_chat_model_and_context_are_frozen_per_submission_without_changing_defaults(self):
        settings = self.http.settings
        base = 'https://models.example/v1'
        settings.save(dict(base_url=base,model='default',clear_key=True))
        settings.session_key = 'test-only'
        self.complete_review()
        chosen = dict(base_url=base,model='another',vision_enabled=True,context_window=25000)
        payload = dict(script_id=self.sid,base_version_id=self.base,message='解释这句话',
                       request_id='same-turn',model_override=chosen,use_history=False,use_project_memory=False)
        with patch.object(self.http.agent,'submit') as submit:
            first=self.request('/api/review/chat',payload)
            self.assertEqual(first['model'],'another')
            self.assertEqual(first['snapshot']['model_override'],chosen)
            self.assertEqual(first['snapshot']['conversation'],[])
            self.assertFalse(first['snapshot']['use_project_memory'])
            config=submit.call_args.args[1]
            self.assertEqual({k:config[k] for k in chosen},chosen)
            self.assertEqual(self.request('/api/review/chat',payload)['id'],first['id'])
            submit.assert_called_once()
            for options in (dict(use_history=True),dict(use_project_memory=True),
                            dict(model_override=dict(chosen,model='third'))):
                with self.subTest(options=options),self.assertRaises(urllib.error.HTTPError) as exc:
                    self.request('/api/review/chat',dict(payload,**options))
                self.assertEqual(exc.exception.code,409)
            self.assertEqual(settings.public()['model'],'default')
            self.http.store.finish_run(first['id'])

            for override,code in ((dict(chosen,base_url='https://different.invalid'),409),
                                  (dict(chosen,api_key='replacement'),400),(dict(chosen,context_window=-1),400)):
                with self.subTest(override=override),self.assertRaises(urllib.error.HTTPError) as exc:
                    self.request('/api/review/chat',dict(payload,request_id='invalid',model_override=override))
                self.assertEqual(exc.exception.code,code)
            with self.assertRaises(urllib.error.HTTPError):
                self.request('/api/review/chat',dict(payload,use_project_memory='false',request_id='wrong-type'))
            submit.assert_called_once()
            next_run=self.request('/api/review/chat',dict(script_id=self.sid,base_version_id=self.base,message='继续'))
            self.assertEqual(next_run['model'],'default')
            self.assertTrue(next_run['snapshot']['use_project_memory'])
            self.assertIn('人工复核价格',str(next_run['snapshot']['conversation']))


    def test_switching_connections_keeps_same_manuscript_conversation_and_its_own_key(self):
        with patch('agent.protect_secret',side_effect=ValidationError('session only')):
            one=self.request('/api/settings',dict(create_provider=True,provider_name='甲',
                             base_url='https://one.invalid/v1',model='shared',api_key='secret-a'))
            two=self.request('/api/settings',dict(create_provider=True,provider_name='乙',
                             base_url='https://two.invalid/v1',model='shared',api_key='secret-b'))
            self.assertEqual(one['provider_id'],two['provider_id'])
            providers=[p['id'] for p in two['providers']]
            self.assertEqual(len(providers),2)
            with patch.object(self.http.agent,'submit') as submit:
                for ident,key,message in zip(providers,['secret-a','secret-b'],['留一句星星暗号','刚才的暗号是什么']):
                    run=self.request('/api/review/chat',dict(script_id=self.sid,base_version_id=self.base,
                                     message=message,model_override=dict(provider_id=ident,model='shared')))
                    config=submit.call_args.args[1]
                    self.assertEqual(config['api_key'],key)
                    self.assertEqual(run['snapshot']['model_override']['provider_id'],ident)
                    self.assertNotIn(key,json.dumps(run))
                    self.http.store.add_step(run['id'],'审核对话','星星')
                    self.http.store.finish_run(run['id'])
                self.assertEqual(run['snapshot']['conversation'][-1]['user'],'留一句星星暗号')

    def test_project_brief_change_revokes_open_confirmation_and_send(self):
        s=self.http.store
        run_id=self.complete_review()
        data=dict(script_id=self.sid,version_id=self.base,run_id=run_id,text='保留旧说法')
        opinion=self.request('/api/review/confirm',data)
        s.update_project(self.script['project_id'],'测试','客户已禁止旧说法')
        detail=self.request('/api/scripts/'+self.sid)
        self.assertEqual(detail['review_workflow']['queue']['code'],'recheck')
        self.assertFalse(detail['runs'][0]['snapshot']['requirements_current'])
        for path,payload in [('/api/review/confirm',dict(data,supersedes=opinion['id'])),
                             ('/api/review/sent',dict(script_id=self.sid,opinion_id=opinion['id'],base_version_id=self.base))]:
            with self.assertRaises(urllib.error.HTTPError) as stale:self.request(path,payload)
            self.assertEqual(stale.exception.code,409)
        newer=self.complete_review()
        self.assertEqual(self.request('/api/scripts/'+self.sid)['review_workflow']['queue']['run_id'],newer)

    def test_late_script_approval_and_current_final_use_separate_versions(self):
        s=self.http.store
        v2=s.save_version(self.sid,'V2尚未发出','改稿',self.base)['id']
        data=dict(script_id=self.sid,phase='script',version_id=self.base,base_version_id=v2,note='客户明确批准 V1 拍摄',base_revision=0,base_confirmation_id='')
        confirmed=self.request('/api/feedback/confirm',data)
        self.assertEqual(confirmed['version_id'],self.base)
        self.assertEqual(s.snapshot(self.sid)['approved_script']['package']['body'],'原文')
        with self.assertRaises(urllib.error.HTTPError) as stale:self.request('/api/feedback/confirm',data)
        self.assertEqual(stale.exception.code,409)
        data.update(phase='final',base_confirmation_id=confirmed['id'],base_feedback=[])
        with self.assertRaises(urllib.error.HTTPError) as historical:self.request('/api/feedback/confirm',data)
        self.assertEqual(historical.exception.code,409)
        data['version_id']=v2
        self.request('/api/feedback/confirm',data)
        self.assertEqual(s.script(self.sid)['finalized_version_id'],v2)

    def test_discard_only_empty_round_and_run_independent_chat_while_collecting(self):
        s=self.http.store
        empty=s.new_round(self.sid,'production',self.base)
        self.assertTrue(self.request('/api/feedback/discard-empty',dict(id=empty['id'],base_revision=0))['discarded'])
        correct=s.new_round(self.sid,'script',self.base)
        s.add_evidence(correct['id'],'a.txt',b'A','text/plain')
        for revision in (0,1):
            with self.assertRaises(urllib.error.HTTPError) as busy:
                self.request('/api/feedback/discard-empty',dict(id=correct['id'],base_revision=revision))
            self.assertEqual(busy.exception.code,409)
        s.add_feedback(correct['id'],dict(text='保留反馈附件'))
        with self.assertRaises(urllib.error.HTTPError) as populated:
            self.request('/api/feedback/discard-empty',dict(id=correct['id'],base_revision=2))
        self.assertEqual(populated.exception.code,409)
        run=s.create_run(self.sid,'review','local',instruction='独立审稿',dialogue=True)
        self.assertIsNone(run['snapshot']['feedback_round'])
        s.finish_run(run['id'])
        standalone=s.create_run(self.sid,'review','local')
        self.assertIsNone(standalone['snapshot']['feedback_round'])
        s.finish_run(standalone['id'])
        with self.assertRaises(ValidationError):s.create_run(self.sid,'pipeline','local')
        with self.assertRaises(ValidationError):s.create_run(self.sid,'review','local',feedback_round_id=correct['id'])

    def test_rewritten_feedback_rejects_stale_resolution_and_resets_previous_decision(self):
        run_id = self.complete_review()
        data = dict(script_id=self.sid,version_id=self.base,run_id=run_id,items=[dict(text='核对价格')])
        opinion = self.request('/api/review/confirm',data)
        def current():
            return self.request('/api/scripts/'+self.sid)['review_workflow']['feedback_items'][0]
        original = current()
        form = dict(script_id=self.sid,base_version_id=self.base,item_id=original['id'],
                    base_item_revision_id=original['revision_id'],base_decision_id=None,status='done',note='价格已核对')
        with self.assertRaises(urllib.error.HTTPError) as old_client:
            self.request('/api/review/resolve',{k:v for k,v in form.items() if k!='base_item_revision_id'})
        self.assertEqual(old_client.exception.code,409)
        decision = self.request('/api/review/resolve',form)
        self.request('/api/review/confirm',dict(data,supersedes=opinion['id'],base_decision_id=decision['id'],
                     items=[dict(original,text='删除过期折扣码')]))
        with self.assertRaises(urllib.error.HTTPError) as failure:
            self.request('/api/review/resolve',form)
        self.assertEqual(failure.exception.code,409)
        item = json.load(failure.exception)['current_review_item']
        self.assertEqual((item['text'],item['status'],item['decision_id']),('删除过期折扣码','open',None))
        self.assertNotIn('resolution_note',item)
        self.assertEqual(current(),item)
        self.request('/api/review/resolve',dict(form,base_item_revision_id=item['revision_id'],note='折扣码已删除'))
        self.assertEqual(current()['resolution_note'],'折扣码已删除')
        with self.assertRaises(urllib.error.HTTPError) as stale_decision:
            self.request('/api/review/resolve',dict(form,base_item_revision_id=item['revision_id']))
        self.assertEqual(stale_decision.exception.code,409)

    def test_adopted_comment_change_requires_new_review_to_confirm_or_send(self):
        document = dict(content='原文',sheets=[],source=dict(kind='feishu',url='https://example.feishu.cn/docx/abc123',name='标题'))
        comments = [dict(external_id='1',text='主推399元',resolved=False)]
        base = dict(script_id=self.sid,base_version_id=self.base)
        with patch.object(self.http.feishu,'read_script',return_value=document),patch.object(self.http.feishu,'comments',return_value=comments):
            read = self.request('/api/intake/feishu',dict(base,url=document['source']['url']))
            self.request('/api/review/adopt',dict(base,read_id=read['read_id']))
            run = self.complete_review()
            confirm = dict(script_id=self.sid,version_id=self.base,run_id=run,text='按399元确认')
            opinion = self.request('/api/review/confirm',confirm)
            comments[0]['raw']={'last_view_time':'2026-11-23'}
            self.request('/api/review/refresh',base)
            self.assertEqual(self.request('/api/scripts/'+self.sid)['review_workflow']['queue']['code'],'handoff')
            with patch.object(self.http.feishu,'comments',side_effect=ValidationError('暂未授权读取批注')):
                self.request('/api/review/refresh',base)
                denied = self.request('/api/scripts/'+self.sid)['review_workflow']
                self.assertEqual(denied['queue']['code'],'recheck')
                self.assertEqual(denied['context']['source_comments_warning'],'暂未授权读取批注')
                permission_limited_run = self.complete_review()
                with self.assertRaises(urllib.error.HTTPError) as unavailable:
                    self.request('/api/review/sent',dict(base,opinion_id=opinion['id']))
                self.assertEqual(unavailable.exception.code,409)
            self.request('/api/review/refresh',base)
            restored = self.request('/api/scripts/'+self.sid)['review_workflow']
            self.assertEqual(restored['queue']['run_id'],run)
            with self.assertRaises(urllib.error.HTTPError) as recovered:
                self.request('/api/review/confirm',dict(confirm,run_id=permission_limited_run,supersedes=opinion['id']))
            self.assertEqual(recovered.exception.code,409)
            comments[0]['text']='改为299元'
            self.assertFalse(self.request('/api/review/refresh',base)['changed'])
            for endpoint,payload in [('confirm',dict(confirm,supersedes=opinion['id'])),('sent',dict(base,opinion_id=opinion['id']))]:
                with self.subTest(endpoint=endpoint),self.assertRaises(urllib.error.HTTPError) as failure:
                    self.request('/api/review/'+endpoint,payload)
                self.assertEqual(failure.exception.code,409)
        detail = self.request('/api/scripts/'+self.sid)
        self.assertEqual(detail['review_workflow']['queue']['code'],'recheck')
        self.assertEqual(detail['review_workflow']['sent'],[])
        new = self.request('/api/review/confirm',dict(confirm,run_id=self.complete_review(),text='按299元确认',supersedes=opinion['id']))
        self.request('/api/review/sent',dict(base,opinion_id=new['id']))

    def test_customer_selected_historical_version_reaches_frozen_review(self):
        store = self.http.store
        updated = store.save_version(self.sid,'内部新版','内部修改',self.base)['id']
        data = dict(script_id=self.sid,phase='script',base_version_id=updated,source_version_id=self.base,text='针对客户收到的初稿')
        for path in ('rounds','first-item'):
            for change,code in [(dict(base_version_id=self.base),409),(dict(base_version_id=None),400),(dict(source_version_id='unknown'),400)]:
                with self.subTest(path=path,change=change),self.assertRaises(urllib.error.HTTPError) as failure:
                    self.request('/api/feedback/'+path,dict(data,**change))
                self.assertEqual(failure.exception.code,code)
        round = self.request('/api/feedback/first-item',data)
        self.assertEqual(round['source_version_id'],self.base)
        sealed = store.seal_round(round['id'],round['revision'])
        with store.db() as c:
            snapshot = store.feedback_snapshot(c,self.sid,sealed['id'])
        self.assertEqual(snapshot['source_package']['body'],'原文')
        self.assertEqual(self.request('/api/scripts/'+self.sid)['current_version_id'],updated)

    def test_archived_customer_evidence_download_keeps_manuscript_read_only(self):
        r = self.request('/api/feedback/first-item',dict(script_id=self.sid,phase='production',text='调整片尾',base_version_id=self.base))
        evidence = self.http.store.add_evidence(r['id'],'approval.txt',b'original approval','text/plain')
        data=dict(script_id=self.sid,version_id=self.base,phase='final',note='客户验收通过',base_revision=0)
        with self.assertRaises(urllib.error.HTTPError) as missing:self.request('/api/feedback/confirm',data)
        self.assertEqual(missing.exception.code,409)
        with self.assertRaises(urllib.error.HTTPError) as stale:self.request('/api/feedback/confirm',dict(data,base_feedback=[]))
        self.assertEqual(stale.exception.code,409)
        self.assertFalse(self.http.store.script(self.sid)['archived_at'])
        self.request('/api/feedback/confirm',dict(data,base_feedback=[[r['id'],'collecting',r['revision']+1]]))
        before = self.request('/api/scripts/'+self.sid)
        with urllib.request.urlopen(self.url+'/api/feedback/evidence/'+evidence['id']) as downloaded:
            self.assertEqual(downloaded.read(),b'original approval')
            self.assertIn('attachment',downloaded.headers['Content-Disposition'])
        with self.assertRaises(urllib.error.HTTPError) as readonly:
            self.request('/api/feedback/items',dict(round_id=r['id'],text='归档后的改动'))
        self.assertEqual(readonly.exception.code,409)
        after = self.request('/api/scripts/'+self.sid)
        self.assertTrue(after['archived_at'])
        self.assertEqual((before['delivery'],before['lifecycle_revision']),(after['delivery'],after['lifecycle_revision']))

    def test_feishu_capture_comments_refresh_and_no_automatic_model_run(self):
        result = dict(content='远端初稿', sheets=[], source=dict(kind='feishu', url='https://example.feishu.cn/docx/abc123', name='标题'))
        comments = [dict(external_id='c1', text='保留口吻', resolved=False)]
        with patch.object(self.http.feishu, 'read_script', return_value=result), patch.object(self.http.feishu, 'comments', return_value=comments):
            read = self.request('/api/intake/feishu', dict(script_id=self.sid, base_version_id=self.base, url=result['source']['url']))
            self.assertIn('read_id', read)
            self.assertEqual(read['coverage']['comments'], 'read')
            self.assertEqual(read['coverage']['comment_count'], 1)
            self.assertFalse(read['coverage']['images'])
            self.request('/api/review/adopt', dict(script_id=self.sid, read_id=read['read_id'], base_version_id=self.base))
            base = self.http.store.script(self.sid)['current_version_id']
            refreshed = self.request('/api/review/refresh', dict(script_id=self.sid, base_version_id=base))
        self.assertFalse(refreshed['changed'])
        self.assertEqual(len(self.http.store.review_workflow(self.sid)['reads']), 2)
        self.assertEqual(self.http.store.script(self.sid)['runs'], [])

    def test_ordinary_chat_uses_current_source_comments_with_history_and_memory_off(self):
        store = self.http.store
        source = dict(kind='feishu', url='https://example.feishu.cn/docx/DocA')
        package = dict(body='原文', source=source)
        old = store.new_round(self.sid,'script',self.base,first_feedback={'text':'之前的轮次'})
        store.seal_round(old['id'],old['revision'])
        store.capture_review_read(self.sid,package,self.base,[
            dict(external_id='open',text='ou_ab12：文末加上签到时间',resolved=False),
            dict(external_id='resolved',text='上周的信息',resolved=True),
            dict(external_id='image',text='附件不可读',confirmed=False)],adopt=True)
        run = store.create_run(self.sid,'review','test',instruction='帮我改一下',dialogue=True,
                               base_version_id=self.base,use_history=False,use_project_memory=False)
        snap = store.run(run['id'])['snapshot']
        self.assertFalse(snap['feedback_round'])
        self.assertEqual(len(store.script(self.sid)['delivery']['rounds']),1)
        comments = {c['external_id']: c for c in snap['review_workflow']['source_comments']}
        self.assertEqual(comments['open']['text'],'文末加上签到时间')
        self.assertTrue(comments['resolved']['resolved'])
        self.assertFalse(comments['image']['readable'])

    def test_handoff_assets_and_word_export_available_over_http(self):
        for path in ('/static/review-handoff.js','/static/handoff.css'):
            with urllib.request.urlopen(self.url+path) as response:
                self.assertEqual(response.status,200)
        run=self.http.store.create_run(self.sid,'review','test')
        self.http.store.add_step(run['id'],'审核报告','测试')
        self.http.store.finish_run(run['id'])
        o=self.request('/api/review/confirm',dict(script_id=self.sid,version_id=self.base,run_id=run['id'],items=[dict(text='保留口吻',kind='preserve')]))
        with urllib.request.urlopen(self.url+'/api/review/export?opinion='+o['id']+'&format=docx') as response:
            self.assertIn('wordprocessingml',response.headers['Content-Type'])
            self.assertTrue(zipfile.is_zipfile(io.BytesIO(response.read())))
        result=self.request('/api/review/sent',dict(script_id=self.sid,opinion_id=o['id'],base_version_id=self.base))
        self.assertEqual(result['opinion_id'],o['id'])

    def test_feishu_images_are_archived_previewable_and_stable_across_reads(self):
        from PIL import Image
        image = io.BytesIO(); Image.new('RGB', (4, 5), 'blue').save(image, 'PNG')
        result = dict(content='正文\npicture.png\n结尾', sheets=[],
                      source=dict(kind='feishu', url='https://example.feishu.cn/docx/abc123', name='标题'),
                      images=[dict(name='picture.png', content=image.getvalue())], image_total=1, image_errors=[])
        with patch.object(self.http.feishu, 'read_script', return_value=result), patch.object(self.http.feishu, 'comments', return_value=[]):
            read = self.request('/api/intake/feishu', dict(script_id=self.sid, base_version_id=self.base, url=result['source']['url']))
            self.assertTrue(read['coverage']['images'])
            self.assertNotIn('images', read)
            self.request('/api/review/adopt', dict(script_id=self.sid, read_id=read['read_id'], base_version_id=self.base))
            script = self.http.store.script(self.sid)
            self.assertEqual(len(script['current_media']), 1)
            media = script['current_media'][0]
            self.assertEqual(media['metadata']['placeholder'], 'picture.png')
            with urllib.request.urlopen(self.url+media['preview_url']) as response:
                self.assertEqual(response.headers['Content-Type'], 'image/jpeg')
                self.assertEqual(Image.open(io.BytesIO(response.read())).size, (4, 5))
            self.assertTrue(self.http.store.review_image(media))
            repeated = self.request('/api/review/refresh', dict(script_id=self.sid, base_version_id=script['current_version_id']))
            self.assertFalse(repeated['changed'])
            with self.http.store.db() as db:
                self.assertEqual(db.execute('select count(*) from review_files').fetchone()[0], 1)
            changed_image=io.BytesIO(); Image.new('RGB', (4, 5), 'red').save(changed_image, 'PNG')
            result['images']=[dict(name='picture.png',content=changed_image.getvalue())]
            changed = self.request('/api/review/refresh', dict(script_id=self.sid, base_version_id=script['current_version_id']))
            self.assertTrue(changed['changed'])
            self.assertNotEqual(self.http.store.script(self.sid)['current_media'][0]['sha256'],media['sha256'])
            self.assertTrue(self.http.store.review_image(media), 'Historical image must remain accessible')

    def test_restore_local_manuscript_cannot_refresh_the_later_feishu_source(self):
        s = self.http.store
        read = s.capture_review_read(self.sid, dict(body='另一份稿件', source=dict(kind='feishu', url='https://example.feishu.cn/docx/other')), self.base)
        s.adopt_review_read(self.sid, read['id'], self.base)
        current = s.script(self.sid)['current_version_id']
        restored = s.restore(self.sid, self.base, current)
        with patch.object(self.http.feishu, 'read_script') as remote:
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.request('/api/review/refresh', dict(script_id=self.sid, base_version_id=restored['id']))
            self.assertEqual(raised.exception.code, 400)
            remote.assert_not_called()
        self.assertEqual(s.script(self.sid)['current_version_id'], restored['id'])

    def test_comment_failure_keeps_body_readable_and_previous_comments(self):
        package = dict(body='原文', source=dict(kind='feishu', url='https://example.feishu.cn/docx/abc123'))
        read = self.http.store.capture_review_read(self.sid, package, self.base, comments=[dict(text='之前的意见')])
        self.http.store.adopt_review_read(self.sid, read['id'], self.base)
        result = dict(content='原文', sheets=[], source=package['source'])
        with patch.object(self.http.feishu, 'read_script', return_value=result), patch.object(self.http.feishu, 'comments', side_effect=ValidationError('无评论读取权限')):
            response = self.request('/api/review/refresh', dict(script_id=self.sid, base_version_id=self.base))
        self.assertIn('无评论读取权限', response['read']['comments_error'])
        self.assertIn('之前的意见', str(response['read']['comments']))

    def test_refresh_preserves_local_edits_and_retains_unadopted_source_snapshot(self):
        package = dict(body='原文', source=dict(kind='feishu', url='https://example.feishu.cn/docx/abc123'))
        read = self.http.store.capture_review_read(self.sid, package, self.base)
        self.http.store.adopt_review_read(self.sid, read['id'], self.base)
        local = self.http.store.save_version(self.sid, '本地编辑', '人工修改', self.base)
        result = dict(content='远端修改', sheets=[], source=package['source'])
        with patch.object(self.http.feishu, 'read_script', return_value=result), patch.object(self.http.feishu, 'comments', return_value=[]):
            response = self.request('/api/review/refresh', dict(script_id=self.sid, base_version_id=local['id']))
        self.assertTrue(response['needs_adoption'])
        self.assertEqual(self.http.store.script(self.sid)['current_version_id'], local['id'])
        self.assertEqual(len(self.http.store.review_workflow(self.sid)['reads']), 2)

    def test_comment_only_refresh_after_local_edit_preserves_body_and_future_conflict_detection(self):
        store = self.http.store
        source = dict(kind='feishu', url='https://example.feishu.cn/docx/abc123')
        package = dict(body='原文', source=source)
        store.capture_review_read(self.sid, package, self.base, [], adopt=True)
        local = store.save_version(self.sid, '本地编辑', '修改用词', self.base)
        args = dict(script_id=self.sid, base_version_id=local['id'])
        result = dict(content='原文', sheets=[], source=source)
        comments = [dict(external_id='c2', text='保持两段', resolved=False)]
        with patch.object(self.http.feishu, 'read_script', return_value=result), patch.object(self.http.feishu, 'comments', return_value=comments):
            reply = self.request('/api/review/refresh', args)
            self.assertFalse(reply['needs_adoption'])
            self.assertFalse(reply['changed'])
            script = store.script(self.sid)
            self.assertEqual(script['versions'][-1]['content'], '本地编辑')
            self.assertEqual(script['review_workflow']['context']['source_comments'][0]['text'], '保持两段')
            result['content'] = '飞书又改了正文'
            self.assertTrue(self.request('/api/review/refresh', args)['needs_adoption'])
            self.assertEqual(store.script(self.sid)['current_version_id'], local['id'])

    def test_export_contains_only_human_confirmed_opinion(self):
        s = self.http.store
        run = s.create_run(self.sid, 'review', 'test')
        s.add_step(run['id'], '审核报告', '冗长诊断不要导出')
        s.finish_run(run['id'])
        saved = self.request('/api/review/confirm', dict(script_id=self.sid, version_id=self.base, run_id=run['id'], text='请修改第二段，保留开场。'))
        with urllib.request.urlopen(self.url+'/api/review/export?opinion='+saved['id']) as response:
            text = response.read().decode('utf-8')
        self.assertIn('请修改第二段', text)
        self.assertNotIn('冗长诊断', text)
        self.assertNotIn('snapshot', text)

    def test_large_word_import_preserves_original_and_separates_comments(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_STORED) as z:
            z.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>这是正文</w:t></w:r></w:p></w:document>')
            z.writestr('word/comments.xml', '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:comment w:id="1"><w:p><w:r><w:t>客户意见</w:t></w:r></w:p></w:comment></w:comments>')
            z.writestr('padding.bin', b'a'*8_300_000)
        result = self.request('/api/import', dict(name='真实大稿.docx', data=base64.b64encode(stream.getvalue()).decode()))
        self.assertNotIn('客户意见', result['content'])
        self.assertIn('客户意见', str(result['comments']))
        self.assertIn('preview_token', result['source'])
        with self.http.store.db() as db:
            self.assertEqual(db.execute('select count(*) from review_files').fetchone()[0], 0)

    def test_preview_cancel_retry_and_atomic_quick_creator_and_form(self):
        import sqlite3
        from contextlib import closing
        data = dict(name='preview.txt', data=base64.b64encode(b'private test').decode(),
                    script_id=self.sid, base_version_id=self.base)
        result = self.request('/api/import', data)
        source = result['source']
        backup = Path(self.tmp.name)/'backup.sqlite3'
        self.http.store.backup(backup)
        with closing(sqlite3.connect(backup)) as db:
            for table in ('review_files', 'review_reads'):
                self.assertEqual(db.execute('select count(*) from '+table).fetchone()[0], 0)
        self.request('/api/intake/discard', dict(token=source['preview_token']))
        payload = dict(project_id=self.script['project_id'], new_creator_name='新达人', title='稿件',
                       content=result['content'], package=dict(body=result['content'], source=source),
                       new_content_form=dict(name='分镜测评', brief='按镜头核对'),
                       request_id='1'*32)
        with self.assertRaises(urllib.error.HTTPError):
            self.request('/api/scripts', payload)
        self.assertEqual(len(self.http.store.state()['creators']), 1)
        self.assertEqual(self.http.store.content_forms(), [])
        result = self.request('/api/import', data)
        payload['package']['source'] = result['source']
        payload['intake'] = dict(comments='invalid')
        with self.assertRaises(urllib.error.HTTPError):
            self.request('/api/scripts', payload)
        with self.http.store.db() as db:
            self.assertEqual(db.execute('select count(*) from review_files').fetchone()[0], 0)
        self.assertEqual(len(self.http.store.state()['creators']), 1)
        self.assertEqual(self.http.store.content_forms(), [])
        payload['intake'] = {}
        created = self.request('/api/scripts', payload)
        self.assertEqual(self.request('/api/scripts', payload)['id'], created['id'])
        self.assertEqual([f['id'] for f in self.http.store.content_forms()], [created['content_form_id']])
        self.assertEqual(self.http.store.script(created['id'])['content_form']['brief'], '按镜头核对')
        with self.assertRaises(urllib.error.HTTPError) as form_conflict:
            self.request('/api/scripts', dict(payload, new_content_form={'name':'其他'}))
        self.assertEqual(form_conflict.exception.code, 409)
        with self.assertRaises(urllib.error.HTTPError) as conflict:
            self.request('/api/scripts', dict(payload, title='更正标题'))
        self.assertEqual(conflict.exception.code, 409)
        self.assertEqual(json.load(conflict.exception)['existing_script'], dict(id=created['id'], title='稿件'))
        self.assertEqual(len(self.http.store.state()['creators']), 2)
        with self.http.store.db() as db:
            self.assertEqual(db.execute('select content from review_files').fetchone()[0], b'private test')
        saved = self.http.store.script(created['id'])
        self.assertNotIn('preview_token',saved['versions'][0]['package']['source'])

    def test_word_import_create_and_next_adoption_map_title_and_hashtags(self):
        from xml.sax.saxutils import escape
        def upload(title, tags, script=None):
            stream = io.BytesIO()
            body = '达人昵称：作者\n标题：'+title+'\n文案：\n正文不删减\n'+tags
            with zipfile.ZipFile(stream, 'w') as z:
                paragraphs = ''.join('<w:p><w:r><w:t>'+escape(line)+'</w:t></w:r></w:p>' for line in body.splitlines())
                z.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'+paragraphs+'</w:document>')
            data = dict(name='文件名.docx', data=base64.b64encode(stream.getvalue()).decode())
            if script:
                data.update(script_id=script['id'], base_version_id=script['current_version_id'])
            return self.request('/api/import', data)
        imported = upload('真实发布标题', '#旅行#生活\u00a0#日常')
        script = self.request('/api/scripts', dict(project_id=self.script['project_id'], creator_id=self.script['creator_id'],
            title='文件名.docx', content=imported['content'], package=dict(body=imported['content'], publish_title='文件名.docx',
            tags=[], source=imported['source'], sheets=imported['sheets']), intake={}))
        state = self.http.store.script(script['id'])
        package = state['versions'][-1]['package']
        self.assertEqual(package['publish_title'], '真实发布标题')
        self.assertEqual(package['tags'], ['旅行', '生活', '日常'])
        self.assertEqual(package['body'], imported['content'])
        next_read = upload('修改后的发布标题', '#旅行#新的话题', state)
        self.request('/api/review/adopt', dict(script_id=script['id'], base_version_id=state['current_version_id'], read_id=next_read['read_id']))
        state = self.http.store.script(script['id'])
        self.assertEqual(state['versions'][-1]['package']['publish_title'], '修改后的发布标题')
        self.assertEqual(state['versions'][-1]['package']['tags'], ['旅行', '新的话题'])
        self.assertEqual(state['versions'][0]['package']['body'], imported['content'])
        self.assertEqual(state['runs'], [])

    def test_stale_file_preview_cannot_attach_a_file_and_repeat_commit_is_idempotent(self):
        request = dict(name='next.txt', data=base64.b64encode(b'second').decode(),
                       script_id=self.sid, base_version_id=self.base)
        preview = self.request('/api/import', request)
        edited = self.http.store.save_version(self.sid, 'updated locally', 'edit', self.base)
        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.request('/api/review/adopt', dict(script_id=self.sid, read_id=preview['read_id'], base_version_id=self.base))
        self.assertEqual(stale.exception.code, 409)
        with self.http.store.db() as db:
            self.assertEqual(db.execute('select count(*) from review_files').fetchone()[0], 0)
            self.assertEqual(db.execute('select count(*) from review_reads').fetchone()[0], 0)
        request['base_version_id'] = edited['id']
        preview = self.request('/api/import', request)
        adoption = dict(script_id=self.sid, read_id=preview['read_id'], base_version_id=edited['id'])
        first = self.request('/api/review/adopt', adoption)
        self.assertEqual(self.request('/api/review/adopt', adoption)['version_id'], first['version_id'])
        with self.http.store.db() as db:
            self.assertEqual(db.execute('select count(*) from review_files').fetchone()[0], 1)
            self.assertEqual(db.execute('select count(*) from review_adoptions').fetchone()[0], 1)

    def test_confirmed_remote_refresh_failure_leaves_one_failure_record(self):
        store = self.http.store
        source = dict(kind='feishu', url='https://test.feishu.cn/docx/abc123')
        read = store.capture_review_read(self.sid, dict(body='initial', source=source), self.base)
        adopted = store.adopt_review_read(self.sid, read['id'], self.base)
        with patch.object(self.http.feishu, 'read_script', side_effect=ValidationError('连接失败')):
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.request('/api/review/refresh', dict(script_id=self.sid, base_version_id=adopted['version_id']))
        self.assertEqual(raised.exception.code, 400)
        self.assertEqual(store.review_workflow(self.sid)['reads'][0]['error'], '连接失败')

    def test_new_import_without_title_keeps_explicit_empty_and_never_reinserts_filename(self):
        script = self.request('/api/scripts', dict(project_id=self.script['project_id'], creator_id=self.script['creator_id'],
            title='内部文件名.docx', content='没有标题标记的正文', package=dict(body='没有标题标记的正文', publish_title='',
            source=dict(kind='file', name='内部文件名.docx'))))
        package = self.http.store.script(script['id'])['versions'][-1]['package']
        self.assertEqual(package['publish_title'], '')
        self.assertEqual(package['body'], '没有标题标记的正文')


if __name__ == '__main__':
    unittest.main()
