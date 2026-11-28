import io
import json
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from domain import ValidationError
from feishu import Feishu
from feishu_api import APIConnection, READ_SCOPES
from feishu_images import download_media, read_doc_images


class FeishuReauthorizationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        codec = patch('feishu_api.protect_secret', side_effect=lambda v, decrypt=False: v[4:] if decrypt else 'enc:'+v)
        codec.start(); self.addCleanup(codec.stop)
        self.calls = []
        def request(url, method, headers, body):
            self.calls.append((url, body))
            if url.endswith('/device_authorization'):
                return dict(device_code='device', verification_uri_complete='https://accounts.feishu.cn/authorize', expires_in=60)
            if url.endswith('/token'): return dict(error='access_denied')
            return dict(code=0, data=dict(open_id='user'))
        self.connection = APIConnection(Path(self.tmp.name)/'api.json', 8859, request=request)
        self.connection.client.save(dict(app_id='app', app_secret='secret', script_enabled=True))
        self.connection.client._accept_tokens(dict(access_token='old-token', expires_in=7200, scope=' '.join(READ_SCOPES)))

    def test_old_text_authorization_remains_usable_without_media_scope(self):
        self.assertTrue(self.connection.check()['connected'])
        self.assertEqual(self.connection.client.token('user'), 'old-token')
        self.assertFalse(any(url.endswith('/device_authorization') for url, _ in self.calls))

    def test_expired_saved_identity_reports_reauthorization_without_changing_credentials(self):
        self.connection.client.vault['expires_at'] = 0
        before = dict(self.connection.client.vault)
        state = self.connection.check()
        self.assertEqual(state['state'], 'reauthorization_required')
        self.assertEqual(state['error_code'], 'authorization_expired')
        self.assertTrue(state['configured'])
        self.assertEqual(self.connection.client.vault, before)
        self.assertEqual(self.calls, [])

    def test_explicit_reauthorization_requests_media_scope_and_keeps_old_token_when_denied(self):
        with patch.object(self.connection, '_wait', return_value=False):
            self.connection._connect(reauthorize=True)
        self.assertTrue(self.calls[0][0].endswith('/device_authorization'))
        scope = urllib.parse.parse_qs(self.calls[0][1].decode())['scope'][0].split()
        self.assertIn('docs:document.media:download', scope)
        self.assertFalse(any('write' in item for item in scope))
        self.assertEqual(self.connection.client.token('user'), 'old-token')
        self.assertFalse(any('/registration' in url for url, _ in self.calls))

    def test_explicit_reauthorization_replaces_old_pending_request_but_keeps_tokens(self):
        self.connection._save_pending(dict(kind='authorization',device_code='old-device',url='https://accounts.feishu.cn/old',deadline=10**20,interval=1))
        with patch.object(self.connection,'_wait',return_value=False):self.connection._connect(reauthorize=True)
        self.assertTrue(self.calls[0][0].endswith('/device_authorization'))
        self.assertNotIn(b'old-device',self.calls[-1][1])
        self.assertEqual(self.connection.client.token('user'),'old-token')

    def test_sheet_and_document_consent_are_independent_and_retain_existing_write_access(self):
        f = self.connection.client
        read = 'sheets:spreadsheet:readonly docx:document:readonly'
        for request, grants, expect_sheet, expect_doc in [
            (False, read, False, False),
            ('sheet', read, True, False),
            (True, read, False, True),
            (True, read+' sheets:spreadsheet', True, True),
            ('sheet', read+' docx:document:write_only', True, True),
        ]:
            with self.subTest(request=request, grants=grants):
                f.vault['granted_scope'] = grants
                self.assertEqual(f.public()['sheet_write_authorized'], 'sheets:spreadsheet' in grants.split())
                scope = urllib.parse.parse_qs(urllib.parse.urlsplit(f.authorize_url(write=request)).query)['scope'][0].split()
                self.assertEqual('sheets:spreadsheet' in scope, expect_sheet)
                self.assertEqual('docx:document:write_only' in scope, expect_doc)

    def test_manual_success_exposes_granted_media_permission_only_after_accepting_new_tokens(self):
        f=Feishu(Path(self.tmp.name)/'manual.json',8859)
        f.app_id='existing'; f.vault=dict(app_secret='secret',script_enabled=True,access_token='old',expires_at=10**20)
        self.assertFalse(f.public().get('media_authorized',False))
        with patch.object(f,'_persist'):
            f._accept_tokens(dict(access_token='new',expires_in=7200,scope='docs:document.media:download'))
        self.assertTrue(f.public().get('media_authorized',False))

    def test_manual_authorization_requests_media_without_losing_expired_identity(self):
        f = Feishu(Path(self.tmp.name)/'manual.json', 8859)
        f.app_id='existing'; f.vault=dict(app_secret='secret',script_enabled=True,access_token='old',expires_at=0)
        scope=urllib.parse.parse_qs(urllib.parse.urlsplit(f.authorize_url()).query)['scope'][0].split()
        self.assertIn('docs:document.media:download', scope)
        self.assertEqual(f.public()['user_authorization'], 'expired')
        self.assertEqual(f.vault['access_token'], 'old')

    def test_scope_failure_is_safe_specific_and_stops_repeating_for_every_image(self):
        payload=dict(code=99991672,msg='private-server-detail',error=dict(permission_violations=[dict(type='action_scope_required')]))
        def denied(*args, **kwargs):
            raise urllib.error.HTTPError('https://open.feishu.cn/',400,'Bad Request',{},io.BytesIO(json.dumps(payload).encode()))
        f=self.connection.client
        f._call=lambda *args,**kwargs:dict(data=dict(items=[dict(block_type=27,image=dict(token=f'image{i}')) for i in range(5)],has_more=False))
        with patch('feishu_images.urllib.request.OpenerDirector.open',side_effect=denied) as requests:
            result=read_doc_images(f,'document','private-token')
        self.assertEqual(result['image_total'],5)
        self.assertEqual(result['images'],[])
        self.assertTrue(result['image_auth_required'])
        self.assertEqual(len(result['image_errors']),1)
        self.assertEqual(requests.call_count,1)
        self.assertIn('docs:document.media:download',result['image_errors'][0])
        self.assertNotIn('private',str(result))

    def test_non_permission_http400_does_not_claim_reauthorization_will_fix_it(self):
        error=urllib.error.HTTPError('https://open.feishu.cn/',400,'Bad Request',{},io.BytesIO(b'{"code":1061002}'))
        with patch('feishu_images.urllib.request.OpenerDirector.open',side_effect=error):
            with self.assertRaises(ValidationError) as caught: download_media('image','doc','token')
        self.assertNotIn('重新授权',str(caught.exception))

    def test_connection_route_requires_literal_true_before_requesting_fresh_consent(self):
        from delivery_routes import post
        from feishu_cli import FeishuConnection
        wrapper=FeishuConnection(Path(self.tmp.name)/'manual.json',8859)
        wrapper.api=self.connection; wrapper.mode='api'
        server=SimpleNamespace(store=None,feishu=wrapper)
        with patch.object(self.connection,'_wait',return_value=False):
            for value in (None,False,'true',1):
                self.calls.clear()
                post(server,'/api/feishu/connect/start',dict(reauthorize=value))
                self.connection.worker.join(2)
                self.assertTrue(self.connection.public()['connected'])
                self.assertFalse(any(url.endswith('/device_authorization') for url,_ in self.calls))
            self.calls.clear()
            post(server,'/api/feishu/connect/start',dict(reauthorize=True))
            self.connection.worker.join(2)
            self.assertTrue(self.calls[0][0].endswith('/device_authorization'))
            self.assertEqual(self.connection.client.token('user'),'old-token')


if __name__ == '__main__': unittest.main()
