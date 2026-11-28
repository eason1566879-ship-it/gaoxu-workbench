import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent import Provider
from domain import ValidationError


class StreamHandler(BaseHTTPRequestHandler):
    def log_message(self, *_): pass

    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if not data.get('stream'):
            self.send_response(400);self.end_headers();return
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream; charset=utf-8')
        self.end_headers()
        events=[dict(choices=[dict(index=0,delta=dict(reasoning_content='内部推理不要显示'),finish_reason=None)]),
                dict(choices=[dict(index=0,delta=dict(content='保留口吻，'),finish_reason=None)]),
                dict(choices=[dict(index=0,delta=dict(content='修改第二段。'),finish_reason=None)])]
        if data['model']=='error':events.append(dict(error=dict(message='remote error')))
        elif data['model']!='cut':events.append(dict(choices=[dict(index=0,delta={},finish_reason='length' if data['model']=='length' else 'stop')]))
        for event in events:self.wfile.write(('data: '+json.dumps(event,ensure_ascii=False)+'\n\n').encode())
        if data['model']!='cut':self.wfile.write(b'data: [DONE]\n\n')


class ProviderStreamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http=ThreadingHTTPServer(('127.0.0.1',0),StreamHandler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()

    def provider(self,model):
        return Provider(dict(model=model,api_key='test',base_url=f'http://127.0.0.1:{self.http.server_port}/v1'))

    def test_complete_stream_joins_only_answer_content(self):
        self.assertEqual(self.provider('ok').complete('审稿','稿件'),'保留口吻，修改第二段。')

    def test_disconnect_truncation_and_error_never_return_partial_success(self):
        for model, message in [('cut','中断'),('length','输出长度上限'),('error','流式服务')]:
            with self.subTest(model=model),self.assertRaisesRegex(ValidationError,message):
                self.provider(model).complete('审稿','稿件')


if __name__=='__main__':unittest.main()
