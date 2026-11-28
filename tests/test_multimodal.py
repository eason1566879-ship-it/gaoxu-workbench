import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from PIL import Image
from core import Store
from agent import Agent,Provider
from tests.review_test_helpers import review_opinion

requests=[]
class ModelFixture(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def do_POST(self):
        body=self.rfile.read(int(self.headers['Content-Length']))
        if self.path.endswith('/audio/transcriptions'):
            requests.append({'path':self.path,'multipart':body})
            result={'text':'真实口播：三天见效不应作为事实承诺。'}
        else:
            data=json.loads(body);requests.append(data)
            content=data['messages'][-1]['content']
            text=content if isinstance(content,str) else '\n'.join(p.get('text','') for p in content)
            if data['model'].startswith('links-') and ('NOTE_PACKAGE_JSON' in text or '只输出完整改写后' in text):
                note=json.loads(text.split('\n资料：',1)[1].split('\n可执行意见：',1)[0])['note_package']
                fields={key:note[key] for key in ('body','cover_text','publish_title','visual_notes','tags')}
                fields['body']='已改：'+fields['body']
                if data['model']=='links-drop':fields['body']='遗漏链接的改稿'
                if data['model']=='links-move':
                    fields['body'],fields['cover_text']=fields['cover_text'],fields['body']
                result_text=json.dumps(fields,ensure_ascii=False) if 'NOTE_PACKAGE_JSON' in text else fields['body']
            elif 'NOTE_PACKAGE_JSON' in text:
                result_text=json.dumps(dict(publish_title='改稿标题',body='改稿正文',cover_text='日常体验',tags=['真实记录'],visual_notes='封面移除功效承诺'),ensure_ascii=False)
            elif 'REVIEW_ENVELOPE_JSON' in data['messages'][0].get('content',''):
                result_text=review_opinion('核查：引用案例；未覆盖的素材须人工确认。')
            else:result_text='核查：引用案例；未覆盖的素材须人工确认。'
            result={'choices':[{'finish_reason':'stop','message':{'content':result_text}}]}
        self.send_response(200);self.end_headers();self.wfile.write(json.dumps(result,ensure_ascii=False).encode())

class MultimodalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http=ThreadingHTTPServer(('127.0.0.1',0),ModelFixture)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):cls.http.shutdown();cls.http.server_close();cls.thread.join()
    def setUp(self):
        requests.clear();self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db.sqlite3',seed=False)
        p=self.store.create_project('测试','没有功效证据');c=self.store.create_creator(p['id'],'达人','小红书');self.s=self.store.create_script(p['id'],c['id'],'内部名','原始正文')
        self.cfg=dict(base_url=f'http://127.0.0.1:{self.http.server_port}/v1',model='local',api_key='test',vision_enabled=True,transcription_model='test-asr')
    def tearDown(self):self.tmp.cleanup()

    def test_regular_and_structured_notes_restore_field_links_locally_or_keep_original(self):
        urls=['https://notes.invalid/'+str(i)+'?share_id=synthetic' for i in range(6)]
        body='对照 [稿件链接1] [原链接1] [链接已省略] '+urls[0]+' ，再看 '+urls[1]
        version=self.store.save_version(self.s['id'],body,'普通稿',self.s['current_version_id'])
        agent=Agent(self.store)
        self.addCleanup(agent.pool.shutdown)
        def rewrite(model):
            run=self.store.create_run(self.s['id'],'pipeline',model)
            agent.execute(run['id'],dict(self.cfg,model=model))
            return self.store.run(run['id'])
        self.assertEqual(rewrite('links-ok')['status'],'completed')
        current=self.store.script(self.s['id'])['versions'][-1]
        self.assertEqual(current['content'],'已改：'+body)
        package=dict(content_type='image',body=body,cover_text=urls[2],publish_title=urls[3],
                     tags=['[稿件链接2]',urls[4]],visual_notes=urls[5],transcript=urls[0],subtitles=urls[1])
        self.store.save_package(self.s['id'],package,'整篇笔记',current['id'])
        self.assertEqual(rewrite('links-ok')['status'],'completed')
        restored=self.store.script(self.s['id'])['versions'][-1]
        for field,value in package.items():
            self.assertEqual(restored['package'][field],('已改：'+body) if field=='body' else value)
        for model in ('links-drop','links-move'):
            failed=rewrite(model)
            self.assertEqual(failed['status'],'failed')
            self.assertIn('链接',failed['error'])
            self.assertEqual(self.store.script(self.s['id'])['current_version_id'],restored['id'])
        self.assertNotIn('notes.invalid',json.dumps(requests))

    def test_actual_image_parts_and_full_package_rewrite_preserve_original_media(self):
        image=io.BytesIO();Image.new('RGB',(30,20),'green').save(image,'PNG')
        asset=self.store.add_media(self.s['id'],'cover','cover.png',image.getvalue())['asset']
        p=dict(content_type='image',publish_title='原始标题',body='原始正文',cover_text='三天见效',tags=['测试'],asset_ids=[asset['id']])
        v=self.store.save_package(self.s['id'],p,'补齐素材',self.s['current_version_id'])
        self.store.save_case(None,dict(project_id=self.s['project_id'],title='不能承诺功效',original='三天见效',reason='无证据',trigger_terms=['三天见效'],confirmed=True,source='brand'))
        run=self.store.create_run(self.s['id'],'pipeline','local');agent=Agent(self.store)
        agent.execute(run['id'],self.cfg);agent.pool.shutdown()
        result=self.store.run(run['id'])
        self.assertEqual(result['status'],'completed',result.get('error'))
        self.assertTrue(any(isinstance(r.get('messages',[{},{}])[-1].get('content'),list) for r in requests))
        first=requests[0]['messages'][-1]['content']
        self.assertTrue(any(part.get('image_url',{}).get('url','').startswith('data:image/jpeg;base64,') for part in first))
        latest=self.store.script(self.s['id'])['versions'][-1]['package']
        self.assertEqual(latest['publish_title'],'改稿标题');self.assertEqual(latest['asset_ids'],[asset['id']])
        self.assertEqual(self.store.script(self.s['id'])['versions'][-2]['package']['cover_text'],'三天见效')
        joined='\n'.join(s['content'] for s in result['steps'])
        self.assertIn('不能承诺功效',joined);self.assertIn('审核覆盖范围', ' '.join(s['stage'] for s in result['steps']))

    def test_transcription_uses_multipart_and_returns_actual_text(self):
        text=Provider(self.cfg).transcribe(b'RIFFtest-wave','audio.wav','audio/wav')
        self.assertIn('真实口播',text)
        self.assertIn(b'name="file"',requests[0]['multipart'])

    def test_video_sampling_retains_timestamps_and_coverage_is_partial(self):
        from unittest.mock import patch
        from content import coverage
        with patch('content_store.capabilities',return_value={'native_video_frames':False}):
            media=self.store.add_media(self.s['id'],'video','sample.webm',b'\x1aE\xdf\xa3'+b'local-upload-fixture',{'duration':3})
        image=io.BytesIO();Image.new('RGB',(20,20),'blue').save(image,'JPEG')
        frame=self.store.add_media(self.s['id'],'video_frame','frame.jpg',image.getvalue(),{'parent_id':media['asset']['id'],'timestamp':2.9})['asset']
        self.assertEqual(frame['metadata']['timestamp'],2.9)
        package=dict(content_type='video',body='视频',transcript='')
        result=coverage(package,[media['asset'],frame],True)
        self.assertEqual(result['sampled_timestamps'],[2.9])
        self.assertTrue(any('未采样片段' in gap for gap in result['gaps']))
        text_only=coverage(package,[media['asset'],frame],False)
        self.assertTrue(any('尚未检查' in gap for gap in text_only['gaps']))

if __name__=='__main__':unittest.main()
