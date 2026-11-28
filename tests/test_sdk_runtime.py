"""Exercise the actual SDK over a local OpenAI-compatible HTTP endpoint."""
import base64
import io
import json
import threading
import unittest
import tempfile
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from agent import Provider
from domain import ValidationError


class Endpoint(BaseHTTPRequestHandler):
    requests = []
    def log_message(self, *_): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.requests.append(body)
        if body['model'] in ('over-window','relay-over-window'):
            self.send_response(400 if body['model']=='over-window' else 200)
            self.send_header('Content-Type','application/json'); self.end_headers()
            self.wfile.write(json.dumps({'error':{'code':'context_length_exceeded','message':'PRIVATE input too long'}}).encode())
            return
        if body['model'] == 'redirect':
            self.send_response(307)
            self.send_header('Location', '/credential-leak')
            self.end_headers()
            return
        self.send_response(200)
        if body['model']=='lookup-source':
            self.send_header('Content-Type','application/json');self.end_headers()
            message=dict(role='assistant',content='核对完毕。')
            finish='stop'
            if body.get('tools') and not any(m['role']=='tool' for m in body['messages']):
                message=dict(role='assistant',content=None,tool_calls=[dict(id='source1',type='function',function=dict(
                    name='read_project_reference',arguments='{"source":"brief","query":"tone"}'))])
                finish='tool_calls'
            self.wfile.write(json.dumps(dict(choices=[dict(message=message,finish_reason=finish)])).encode());return
        if body['model']=='json-usage':
            self.send_header('Content-Type','application/json');self.end_headers()
            self.wfile.write(json.dumps(dict(choices=[dict(message=dict(role='assistant',content='JSON answer'),finish_reason='stop')],usage={'completion_tokens':20})).encode());return
        if body['model'] in ('json-tool','repeated-history','paged-history','invalid-tool'):
            self.send_header('Content-Type','application/json');self.end_headers()
            message=dict(role='assistant',content='JSON tool answer');finish='stop'
            pages=sum(m['role']=='tool' for m in body['messages'])
            if body['model']=='invalid-tool' or (body.get('tools') and (not pages or body['model']!='json-tool')):
                offset=8000*pages if body['model']=='paged-history' else 0
                name='read_review_material' if body['model']=='invalid-tool' else 'read_review_history'
                message=dict(role='assistant',content=None,tool_calls=[dict(id=f'call-{pages}',type='function',function=dict(name=name,arguments=json.dumps(dict(query='old question',offset=offset))))])
                finish='tool_calls'
            self.wfile.write(json.dumps(dict(choices=[dict(message=message,finish_reason=finish)])).encode());return
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        event = dict(id='chatcmpl-test', object='chat.completion.chunk', created=1, model=body['model'],
                     choices=[dict(index=0, delta=dict(role='assistant', content='SDK answer'), finish_reason=None)])
        if body['model']=='tool' and body.get('tools') and not any(m['role']=='tool' for m in body['messages']):
            event['choices'][0]['delta']=dict(role='assistant',tool_calls=[dict(index=0,id='call-test',type='function',function=dict(name='read_review_history',arguments='{"query":"old question","offset":0}'))])
            event['choices'][0]['finish_reason']='tool_calls'
            self.wfile.write(('data: '+json.dumps(event)+'\n\ndata: [DONE]\n\n').encode());return
        self.wfile.write(('data: '+json.dumps(event)+'\n\n').encode())
        if body['model'] == 'cut': return
        event['choices'][0].update(delta={}, finish_reason='length' if body['model']=='length' else 'stop')
        if body['model']=='usage':event['usage']=dict(prompt_tokens=100,completion_tokens=20,total_tokens=120,prompt_tokens_details={'cached_tokens':60})
        self.wfile.write(('data: '+json.dumps(event)+'\n\ndata: [DONE]\n\n').encode())


class SDKRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http=ThreadingHTTPServer(('127.0.0.1',0), Endpoint)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
    def setUp(self): Endpoint.requests.clear()
    def provider(self, model='test'):
        return Provider(dict(base_url=f'http://127.0.0.1:{self.http.server_port}/v1', model=model,api_key='test'))
    def test_real_runner_with_image_and_local_execution_metadata(self):
        provider=self.provider()
        self.assertEqual(provider.complete('review', 'current draft', [dict(label='image 1',data=b'jpeg')]), 'SDK answer')
        self.assertEqual(getattr(provider,'last_execution',{}).get('engine'), 'openai-agents')
        self.assertEqual(provider.last_execution['model'], 'test')
        self.assertNotIn('test', str(provider.last_execution.get('api_key','')))
        content=Endpoint.requests[-1]['messages'][-1]['content']
        self.assertTrue(any(p.get('image_url',{}).get('url')=='data:image/jpeg;base64,'+base64.b64encode(b'jpeg').decode() for p in content))
    def test_redirect_is_not_followed(self):
        with self.assertRaisesRegex(ValidationError,'重定向'):self.provider('redirect').complete('review','text')
        self.assertEqual(len(Endpoint.requests),1)

    def test_pasted_image_reaches_real_sdk_only_on_the_attached_turn(self):
        from PIL import Image
        from agent import Agent
        from core import Store
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / 'workbench.sqlite3', seed=False)
            project = store.create_project('项目')
            creator = store.create_creator(project['id'], '作者')
            script = store.create_script(project['id'], creator['id'], '稿件', '原文')
            blob = io.BytesIO()
            Image.new('RGB',(8,4),'blue').save(blob,'PNG')
            sid = script['id']
            chat = store.add_media(sid,'chat_image','clipboard.png',blob.getvalue())['asset']
            run = store.create_run(sid,'review','test',[],dialogue=True,chat_image_ids=[chat['id']],vision_enabled=True)
            agent = Agent(store)
            try:
                config = dict(self.provider().config, vision_enabled=True)
                agent.execute(run['id'],config)
                saved = store.run(run['id'])
                self.assertEqual(saved['status'], 'completed', saved['error'])
                current = Endpoint.requests[-1]['messages'][-1]['content']
                self.assertTrue(any(p.get('text')=='本轮对话附图 1' for p in current))
                url, = [p['image_url']['url'] for p in current if p['type']=='image_url']
                with Image.open(io.BytesIO(base64.b64decode(url.split(',',1)[1]))) as image:
                    self.assertEqual(image.size, (8,4))
                    red, _, blue = image.getpixel((0,0))
                    self.assertGreater(blue, red)
                follow = store.create_run(sid,'review','test',[],instruction='概括这篇文章的要点',dialogue=True)
                agent.execute(follow['id'],config)
                self.assertEqual(store.run(follow['id'])['status'], 'completed')
                following = json.dumps(Endpoint.requests[-1]['messages'],ensure_ascii=False)
                self.assertIn('SDK answer', following)
                self.assertNotIn('data:image/', following)
            finally:
                agent.pool.shutdown(wait=True)

    def test_same_chat_after_feishu_refresh_sends_latest_text_and_picture(self):
        from PIL import Image
        from agent import Agent
        from core import Store
        from review_routes import post, read_feishu
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / 'workbench.sqlite3', seed=False)
            project = store.create_project('测试项目')
            creator = store.create_creator(project['id'], '作者')
            source = dict(kind='feishu', url='https://example.feishu.cn/docx/book123', name='脚本')
            def remote_version(text, color):
                image = io.BytesIO()
                Image.new('RGB', (6, 6), color).save(image, 'PNG')
                return dict(content=text, sheets=[], source=source,
                            images=[dict(name='配图.png', content=image.getvalue())], image_total=1)

            feishu = Mock()
            feishu.read_script.side_effect = [remote_version('校园场景', 'red'), remote_version('地铁场景', 'blue')]
            feishu.comments.return_value = []
            server = SimpleNamespace(store=store, feishu=feishu)
            first = read_feishu(server, dict(url=source['url']))
            package = dict(body=first['content'], sheets=first['sheets'], source=first['source'])
            script = store.create_script(project['id'], creator['id'], '脚本', first['content'], package)
            sid, base = script['id'], script['current_version_id']
            earlier = store.create_run(sid, 'review', 'test', [], instruction='梳理开场', dialogue=True)
            store.add_step(earlier['id'], '审核对话', '旧稿开场在校园。')
            store.finish_run(earlier['id'])

            updated = post(server, '/api/review/refresh', dict(script_id=sid, base_version_id=base))
            self.assertTrue(updated['changed'])
            run = store.create_run(sid, 'review', 'test', [], base_version_id=updated['version_id'],
                                   instruction='这篇的主要内容是什么？', dialogue=True)
            agent = Agent(store)
            try:
                agent.execute(run['id'], dict(self.provider().config, vision_enabled=True))
            finally:
                agent.pool.shutdown(wait=True)
            saved = store.run(run['id'])
            self.assertEqual(saved['status'], 'completed', saved['error'])
            messages = Endpoint.requests[-1]['messages']
            history = next(i for i, m in enumerate(messages) if m['content'] == '旧稿开场在校园。')
            self.assertIn('[历史稿件 V1]', messages[history-1]['content'])
            data = next(m['content'] for m in messages[history+1:]
                        if isinstance(m['content'], str) and m['content'].startswith('本轮稿件资料'))
            current = json.loads(data.split('\n', 1)[1])['note_package']
            self.assertEqual(current['body'], '地铁场景')
            self.assertIn('当前稿件为 V2', messages[0]['content'])
            self.assertIn('审阅范围由用户本轮说明和实际提供的材料决定', messages[0]['content'])
            current_input = messages[-1]['content']
            self.assertTrue(any('[当前稿件 V2]' in part.get('text', '') for part in current_input))
            urls = [part['image_url']['url'] for part in current_input if part['type'] == 'image_url']
            self.assertEqual(len(urls), 1)
            with Image.open(io.BytesIO(base64.b64decode(urls[0].split(',', 1)[1]))) as picture:
                red, _, blue = picture.getpixel((0, 0))
            self.assertGreater(blue, red)

    def test_review_without_session_strips_share_links_before_request(self):
        self.provider().complete('source https://example.invalid/a', 'review https://example.invalid/x?share_id=fixture')

        messages = json.dumps(Endpoint.requests[-1]['messages'], ensure_ascii=False)
        self.assertNotIn('example.invalid', messages)

        self.assertIn('[链接已省略]', messages)
        with self.assertRaisesRegex(ValidationError, '分享参数'):
            self.provider().complete('review', 'share_id=sample')
        self.assertEqual(len(Endpoint.requests), 1)

    def test_project_lookup_sends_only_requested_evidence_after_model_tool_call(self):
        with tempfile.TemporaryDirectory() as directory:
            calls=[]
            def lookup(source,query):
                calls.append((source,query))
                return 'fixture evidence from Brief'
            p=self.provider('lookup-source')
            p.review_binding=dict(db_path=Path(directory)/'session.db',snapshot=dict(script=dict(id='s',project_id='p'),conversation=[]),
                                  context='{}',instruction='这个判断有什么依据？',lookup_reference=lookup,record_tool=lambda stage:None)
            p.complete('回答追问','')
            self.assertEqual(calls,[('brief','tone')])
            first,second=Endpoint.requests[-2:]
            self.assertNotIn('fixture evidence',json.dumps(first))
            self.assertIn('fixture evidence',next(m['content'] for m in second['messages'] if m['role']=='tool'))
            self.assertEqual(p.last_execution['requests'],2)

    def test_followup_then_provenance_over_actual_sdk(self):
        from agent import Agent
        from core import Store
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.sqlite3',seed=False)
            project=store.create_project('对话测试','tone：保留原本口吻。'*200)
            creator=store.create_creator(project['id'],'作者')
            script=store.create_script(project['id'],creator['id'],'日常','今天出门走了走。'*350)
            agent=Agent(store)
            try:
                for question,scope in [('帮我改写开头','full'),('把开头再短一点','reply'),('这个判断有什么依据？','lookup')]:
                    run=store.create_run(script['id'],'review','lookup-source',instruction=question,dialogue=True)
                    self.assertEqual(run['snapshot']['reference_scope'],scope)
                    with unittest.mock.patch.object(agent,'execute_learning'):
                        agent.execute(run['id'],self.provider('lookup-source').config)
                    done=store.run(run['id'])
                    self.assertEqual(done['status'],'completed',done['error'])
                first,short,lookup,after=Endpoint.requests
                size=lambda request:len(json.dumps(request['messages'],ensure_ascii=False).encode())
                self.assertLess(size(short),size(first)//2)
                self.assertNotIn('保留原本口吻',str(short['messages']))
                self.assertNotIn('保留原本口吻',str(lookup['messages']))
                self.assertIn('保留原本口吻',next(m['content'] for m in after['messages'] if m['role']=='tool'))
                self.assertIn('按需查阅：项目 Brief',[s['stage'] for s in done['steps']])
            finally:
                agent.pool.shutdown()

    def test_same_project_materials_keep_a_stable_prefix_as_history_grows(self):
        with tempfile.TemporaryDirectory() as folder:
            p=self.provider()
            answers=[]
            for n in (1,2):
                context=dict(project_brief='固定说明',creator={},content_form=None,general_skills=[],
                    note_package={'body':'这轮正文'},user_instruction=str(n),review_sources=[])
                p.review_binding=dict(db_path=Path(folder)/'session.db',stable_project_context=True,
                    snapshot=dict(script=dict(id='s',project_id='p'),conversation=[dict(version_number=1,user='问题',assistant='答案')]*n),
                    context=json.dumps(context,ensure_ascii=False),instruction='第'+str(n)+'轮',record_tool=lambda stage:None)
                p.complete('同一任务','')
                messages=Endpoint.requests[-1]['messages']
                answers.append(next(m for m in messages if isinstance(m['content'],str) and '固定说明' in m['content']))
                self.assertLess(messages.index(answers[-1]),next(i for i,m in enumerate(messages) if m['content']=='答案'))
                self.assertEqual(json.dumps(messages,ensure_ascii=False).count('固定说明'),1)
            self.assertEqual(answers[0],answers[1])

    def test_redaction_keeps_ipv6_and_parenthesized_paths_private(self):
        from sdk_sessions import clean_text
        self.assertEqual(clean_text('参考（http://[::1]:8888/test），核对。'), '参考（[链接已省略]），核对。')
        self.assertEqual(clean_text('[资料](https://example.invalid/info_(draft))。核对。'), '[资料]([链接已省略])。核对。')
        self.assertEqual(clean_text('参考 https://example.invalid/brief(务必保留样品色差说明)'), '参考 [链接已省略](务必保留样品色差说明)')

    def test_chinese_instructions_after_links_reach_the_model(self):
        text = '核对 https://example.invalid/brief。务必保留色差说明，参见（https://example.invalid/doc），最后核实。\n另见 [资料](https://example.invalid/info) 后的要求。'
        self.provider().complete('审稿', text)
        messages = json.dumps(Endpoint.requests[-1]['messages'], ensure_ascii=False)
        self.assertIn('[链接已省略]。务必保留色差说明', messages)
        self.assertIn('（[链接已省略]），最后核实。', messages)
        self.assertIn('[资料]([链接已省略]) 后的要求。', messages)
        self.assertNotIn('example.invalid', messages)

    def test_actual_sdk_preserves_provider_cache_usage_and_unknowns(self):
        provider=self.provider('usage');provider.complete('review','text')
        self.assertEqual(provider.last_execution['cache_hit_rate'],.6)
        self.assertEqual(provider.last_execution['context_input_tokens'],100)
        self.assertTrue(Endpoint.requests[-1]['stream_options']['include_usage'])
        unknown=self.provider();unknown.complete('review','text')
        self.assertIsNone(unknown.last_execution['cache_hit_rate']);self.assertIsNone(unknown.last_execution['input_tokens'])
        partial=self.provider('json-usage');partial.complete('review','text')
        self.assertIsNone(partial.last_execution['input_tokens']);self.assertEqual(partial.last_execution['output_tokens'],20)
    def test_partial_outputs_are_not_success(self):
        for model in ('cut','length'):
            with self.subTest(model=model),self.assertRaises(ValidationError):
                self.provider(model).complete('review','text')

    def test_context_overflow_is_actionable_and_never_replays_the_paid_request(self):
        for model in ('over-window','relay-over-window'):
            with self.subTest(model=model):
                Endpoint.requests.clear()
                with self.assertRaisesRegex(ValidationError,'模型的上下文窗口') as caught:
                    self.provider(model).complete('编辑','test')
                self.assertNotIn('PRIVATE',str(caught.exception))
                self.assertEqual(len(Endpoint.requests),1)

    def test_switching_to_smaller_window_summarizes_earlier_turns_and_keeps_current_manuscript(self):
        history=[dict(version_number=1,user='旧问题'+str(i),assistant='答'+str(i)+'文'*300) for i in range(8)]
        with tempfile.TemporaryDirectory() as directory:
            binding = dict(db_path=Path(directory)/'history.db',
                           snapshot=dict(script=dict(id='a',project_id='p'),conversation=history),
                           instruction='接上文',context='原稿开头'+'字'*1000+'原稿结尾')
            for window, expected in [(32000,False),(4096,True)]:
                provider=self.provider()
                if expected:
                    # The same ID on a different compatible gateway also inherits the manuscript chat.
                    provider.config['base_url']=provider.config['base_url'].replace('/v1','/gateway/v1')
                provider.config['context_window']=window
                provider.review_binding=binding
                provider.complete('编辑','unused')
                self.assertIs(provider.last_execution['history_summarized'],expected)
                self.assertEqual(provider.last_execution['history_turns'],8)
                sent=Endpoint.requests[-1]['messages']
                self.assertIn(binding['context'],str(sent))
                self.assertIn('旧问题7',str(sent))
                self.assertEqual('旧问题0' in str(sent), not expected)

    def test_tiny_reported_window_and_very_long_history_never_start_an_unbounded_summary(self):
        history=[dict(version_number=1,user='old question '+str(i),assistant='旧'*3500) for i in range(100)]
        current='原稿开头'+'文'*600+'原稿结尾'
        for window,expected_requests in [(1,1),(16000,2)]:
            with self.subTest(window=window),tempfile.TemporaryDirectory() as directory:
                Endpoint.requests.clear()
                provider=self.provider('json-tool');provider.config['context_window']=window
                provider.review_binding=dict(db_path=Path(directory)/'local.db',context=current,
                    snapshot=dict(script=dict(id='a',project_id='p'),conversation=history),instruction='继续修改')
                provider.complete('编辑','unused')
                info=provider.last_execution
                self.assertEqual(info['summary_requests'],0)
                self.assertEqual(len(Endpoint.requests),expected_requests)
                self.assertGreater(info['history_omitted_turns'],0)
                self.assertIn(info['history_notice'],Endpoint.requests[0]['messages'][0]['content'])
                self.assertIn(current,str(Endpoint.requests[-1]['messages']))
                if window==1:
                    self.assertIn('100 轮历史未带入',info['history_notice'])
                    self.assertNotIn('tools',Endpoint.requests[0])
                else:
                    self.assertIn('按需查阅',info['history_notice'])
                    self.assertIn('old question 0',next(m['content'] for m in Endpoint.requests[-1]['messages'] if m['role']=='tool'))

    def test_oversized_json_response_stops_reading_at_limit(self):
        from sdk_runtime import CheckedStream
        class Response:
            headers={'content-type':'application/json'}
            reads=0
            async def aread(self):
                self.reads=100
                return b'x'*1600
            async def aiter_bytes(self):
                for _ in range(100):
                    self.reads+=1
                    yield b'x'*16
        response=Response()
        async def consume():
            async for _ in CheckedStream(SimpleNamespace(response=response))._chunks():pass
        with patch('sdk_runtime.MAX_OUTPUT_BYTES',20),self.assertRaises(ValidationError):
            asyncio.run(consume())
        self.assertEqual(response.reads,2)

    def test_short_session_receives_current_evidence_and_history_in_one_request(self):
        from agents import SQLiteSession
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'local.sqlite3'
            provider=self.provider('tool')
            provider.review_binding=dict(db_path=path,
                snapshot=dict(script=dict(id='script-a',project_id='p'),review_workflow={},conversation=[dict(version_number=1,user='old question',assistant='old answer')]),
                context=json.dumps(dict(content_form={'name':'current-form-only'},note_package={'body':'current-body-only'})),
                instruction='[当前稿件 V2] review this version')
            self.assertEqual(provider.complete('review duties','unused', [dict(label='current picture',data=b'new-pixels')]),'SDK answer')
            self.assertEqual(len(Endpoint.requests),1)
            self.assertNotIn('tools',Endpoint.requests[0])
            sent=Endpoint.requests[-1]['messages']
            self.assertIn('current-form-only',str(sent))
            self.assertNotIn('current-body-only',sent[0]['content'])
            self.assertIn('old answer',str(sent))
            session=SQLiteSession(provider.last_execution['session_id'],db_path=path)
            try:
                stored=asyncio.run(session.get_items())
                self.assertNotIn('current-body-only',str(stored))
                self.assertNotIn('data:image',str(stored))
            finally:session.close()
            # Changing the model keeps the same scoped conversation.
            switched=self.provider('test');switched.review_binding=dict(provider.review_binding or {},db_path=path,
                snapshot=dict(script=dict(id='script-a',project_id='p'),review_workflow={},conversation=[dict(version_number=1,user='old question',assistant='old answer')]),
                context=json.dumps(dict(content_form={'name':'current-form-only'})),instruction='continue')
            switched.complete('review duties','unused')
            self.assertEqual(switched.last_execution['session_id'],provider.last_execution['session_id'])
            self.assertIn('old answer',str(Endpoint.requests[-1]['messages']))

    def test_review_with_no_prior_discussion_uses_frozen_materials_directly(self):
        for enabled in (True,False):
            with self.subTest(history_enabled=enabled),tempfile.TemporaryDirectory() as directory:
                Endpoint.requests.clear()
                provider=self.provider('json-tool')
                example=dict(title='matched sample',body='frozen example')
                context=dict(style_references=[example],project_brief='approved points',note_package={'body':'source'},
                             review_sources=[dict(source_type='project_brief_file',label='page 2',text='attachment facts')],
                             review_workflow=dict(confirmed_opinion='keep the voice'))
                activity=[]
                provider.review_binding=dict(db_path=Path(directory)/'local.db',context=json.dumps(context),
                    snapshot=dict(script=dict(id='a',project_id='p'),use_history=enabled,conversation=[]),
                    instruction='先检查卖点和表达，保留达人的日常口吻。',record_tool=activity.append)
                answer=provider.complete('review duties','unused',[dict(label='photo',data=b'jpeg')])
                self.assertEqual(answer,'JSON tool answer')
                request,=Endpoint.requests
                self.assertNotIn('tools',request)
                self.assertEqual(provider.last_execution['requests'],1)
                self.assertEqual(activity,[])
                materials=next(m['content'] for m in request['messages'] if isinstance(m['content'],str) and m['content'].startswith('本轮稿件资料'))
                self.assertEqual(json.loads(materials.split('\n',1)[1]),context)
                self.assertIn('image_url',str(request['messages'][-1]['content']))

    def test_summarized_history_tools_leave_room_for_an_answer(self):
        history=[dict(version_number=1,user='old question '+str(i),assistant='answer-'+str(i)+'x'*5000) for i in range(8)]
        for model,requests,reads in [('tool',2,1),('json-tool',2,1),('repeated-history',3,1),('paged-history',4,3)]:
            with self.subTest(model=model),tempfile.TemporaryDirectory() as directory:
                Endpoint.requests.clear()
                provider=self.provider(model);activity=[]
                provider.review_binding=dict(db_path=Path(directory)/'local.db',context=json.dumps(dict(note_package={'body':'current'})),
                    snapshot=dict(script=dict(id='a',project_id='p'),conversation=history),instruction='check prior wording',
                    record_tool=activity.append)
                self.assertIn('answer',provider.complete('review duties','unused'))
                review=[r for r in Endpoint.requests if r['messages'][0]['content'].startswith('review duties')]
                self.assertEqual(len(review),requests)
                self.assertEqual(provider.last_execution['requests'],requests)
                self.assertEqual([t['function']['name'] for t in review[0]['tools']],['read_review_history'])
                self.assertEqual(activity,['工具检索历史讨论']*reads)
                self.assertIn('answer-0',next(m['content'] for m in review[-1]['messages'] if m['role']=='tool'))
                if model in ('paged-history','repeated-history'):
                    self.assertNotIn('tools',review[-1])
                self.assertIn('check prior wording',str(review[-1]['messages']))

    def test_provider_requesting_unoffered_tool_fails_once_without_rerunning(self):
        with self.assertRaisesRegex(ValidationError,'未提供的工具'):
            self.provider('invalid-tool').complete('review','draft')
        self.assertEqual(len(Endpoint.requests),1)


if __name__=='__main__':unittest.main()
