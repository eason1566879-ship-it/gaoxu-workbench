import json
import os
from pathlib import Path
import tempfile
import threading
import socket
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from server import make_server


class RuntimeRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = make_server(0, Path(self.tmp.name), seed=False)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.server.feishu.cli.error_code = 'credential_store_unavailable'
        self.payload = dict(data_path=self.tmp.name, pid=os.getpid())

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.agent.pool.shutdown(wait=True)
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def post(self, data=None, token=True):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['X-Workbench-Token'] = self.server.token
        req = urllib.request.Request(self.url+'/api/runtime/recover',
            json.dumps(data or self.payload).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=3) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_idle_faulty_workspace_exits_after_accepting_recovery(self):
        code, result = self.post()
        self.assertEqual(code, 200)
        self.assertTrue(result['recovering'])
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive())

    def test_recovery_requires_local_token(self):
        self.assertEqual(self.post(token=False)[0], 403)
        self.assertTrue(self.thread.is_alive())

    def test_slow_remote_read_allows_local_save_but_prevents_recovery(self):
        entered, release = threading.Event(), threading.Event()
        def slow_read(*args):
            entered.set()
            release.wait(8)
            return {'choices': []}

        def request(path, payload):
            headers = {'Content-Type':'application/json', 'X-Workbench-Token':self.server.token}
            req = urllib.request.Request(self.url + path, json.dumps(payload).encode(), headers)
            with urllib.request.urlopen(req, timeout=5) as response:
                return json.load(response)

        with patch('server.read_feishu', side_effect=slow_read), ThreadPoolExecutor() as pool:
            read = pool.submit(request, '/api/intake/feishu', {})
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(self.post()[0], 409)
                saved = request('/api/projects', {'name':'独立项目'})
                self.assertEqual(saved['name'], '独立项目')
            finally:
                release.set()
            self.assertEqual(read.result()['choices'], [])

    def test_handoff_keeps_listener_until_existing_worker_finishes(self):
        release = threading.Event()
        entered = threading.Event()
        def finishing_worker():
            entered.set()
            release.wait(5)
        self.server.agent.pool.submit(finishing_worker)
        self.assertTrue(entered.wait(1))
        try:
            self.assertEqual(self.post()[0], 200)
            self.thread.join(timeout=0.8)
            self.assertTrue(self.thread.is_alive())
            with socket.create_connection(('127.0.0.1', self.server.server_port), timeout=1):
                pass
        finally:
            release.set()
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive())

    def test_wrong_workspace_or_process_is_not_stopped(self):
        for data in [dict(self.payload, data_path=self.tmp.name+'/other'),
                     dict(self.payload, pid=os.getpid()+1)]:
            self.assertEqual(self.post(data)[0], 400)
            self.assertTrue(self.thread.is_alive())

    def test_healthy_service_is_not_stopped(self):
        self.server.feishu.cli.error_code = ''
        self.assertEqual(self.post()[0], 400)
        self.assertTrue(self.thread.is_alive())

    def test_review_in_progress_prevents_recovery(self):
        store = self.server.store
        project = store.create_project('test')
        creator = store.create_creator(project['id'], 'test')
        script = store.create_script(project['id'], creator['id'], 'test', 'text')
        store.create_run(script['id'], 'review', 'test')
        self.assertEqual(self.post()[0], 400)
        self.assertTrue(self.thread.is_alive())

    def test_public_runtime_identifies_recoverable_workspace(self):
        with urllib.request.urlopen(self.url+'/api/state') as response:
            state = json.load(response)
        self.assertEqual(state.get('runtime', {}).get('app'), 'creator-workbench')
        self.assertEqual(state['runtime']['pid'], os.getpid())
        self.assertTrue(state['runtime']['recovery_supported'])


if __name__ == '__main__':
    unittest.main()
