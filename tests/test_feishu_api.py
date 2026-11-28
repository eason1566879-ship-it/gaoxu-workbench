import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from domain import ValidationError


class FeishuAPITests(unittest.TestCase):
    def setUp(self):
        from feishu_api import APIConnection
        self.tmp = tempfile.TemporaryDirectory()
        self.calls = []
        self.answers = []
        def transport(url, method, headers, body):
            self.calls.append((url, method, headers, body))
            result = self.answers.pop(0)
            if isinstance(result, Exception): raise result
            return result
        # Reversible test codec isolates OS availability; production roundtrip is
        # separately exercised on Windows, never with actual account secrets.
        self.codec = patch('feishu_api.protect_secret', side_effect=lambda value, decrypt=False: value[4:] if decrypt else 'enc:'+value)
        self.codec.start()
        self.connection = APIConnection(Path(self.tmp.name)/'feishu-api.json', 8859, request=transport)

    def tearDown(self):
        self.connection.cancel()
        self.codec.stop()
        self.tmp.cleanup()

    def configured(self):
        self.connection.client.save(dict(app_id='app', app_secret='private-secret', script_enabled=True, wiki_enabled=True))

    def token(self, scope=None):
        from feishu_api import SCOPES
        return dict(access_token='private-access', refresh_token='private-refresh', expires_in=7200,
                    refresh_token_expires_in=86400, token_type='Bearer', scope=SCOPES if scope is None else scope)

    def test_existing_app_goes_to_authorization_without_registration(self):
        self.configured()
        self.answers = [dict(device_code='private-device',verification_uri_complete='https://accounts.feishu.cn/authorize',expires_in=60,interval=1), self.token(), dict(code=0,data=dict(open_id='user',name='Reviewer'))]
        with patch.object(self.connection, '_wait', return_value=False): self.connection._connect()
        self.assertTrue(self.connection.public()['connected'])
        self.assertTrue(self.calls[0][0].endswith('/device_authorization'))
        self.assertNotIn('private', json.dumps(self.connection.public()))

    def test_missing_scopes_never_counts_as_connected(self):
        self.configured()
        with self.assertRaises(ValidationError): self.connection.client._accept_tokens(self.token('offline_access'))
        self.assertFalse(self.connection.public()['connected'])

    def test_dpop_token_is_not_misused_as_bearer(self):
        self.configured()
        with self.assertRaises(ValidationError): self.connection.client._accept_tokens(dict(self.token(), token_type='DPoP'))
        self.assertNotIn('access_token',self.connection.client.vault)

    def test_failed_encryption_preserves_previous_file(self):
        self.configured()
        before=self.connection.client.path.read_bytes()
        with patch('feishu_api.protect_secret',side_effect=ValidationError('denied')):
            with self.assertRaises(ValidationError): self.connection.client._accept_tokens(self.token())
        self.assertEqual(before,self.connection.client.path.read_bytes())
        self.assertNotIn('access_token',self.connection.client.vault)

    def test_storage_failure_does_not_request_registration(self):
        with patch.object(self.connection, '_check_storage',side_effect=ValidationError('storage unavailable')):
            self.connection._connect()
        self.assertFalse(self.calls)
        self.assertFalse(self.connection.public()['connected'])

    def test_check_without_app_never_creates_app(self):
        self.connection.check()
        self.assertEqual(self.calls,[])
        self.assertFalse(self.connection.public()['configured'])

    def test_cancelled_response_cannot_save_application(self):
        def request(*args):
            self.connection.cancel()
            return dict(client_id='app',client_secret='private-secret')
        self.connection.request=request
        self.connection.pending=dict(kind='registration',device_code='private-device',url='https://open.feishu.cn/page/cli',deadline=10**20,interval=1)
        with patch.object(self.connection, '_wait',return_value=False): self.connection._connect()
        self.assertFalse(self.connection.public()['configured'])

    def test_slow_down_and_pending_continue_same_attempt(self):
        self.connection.pending=dict(kind='registration',device_code='private-device',url='https://open.feishu.cn/page/cli',deadline=10**20,interval=1)
        self.answers=[dict(error='authorization_pending'),dict(error='slow_down'),dict(error='access_denied')]
        waits=[]
        with patch.object(self.connection,'_wait',side_effect=lambda seconds:waits.append(seconds) or False): self.connection._connect()
        self.assertEqual(len(self.calls),3)
        self.assertGreater(waits[-1],waits[0])
        self.assertFalse(self.connection.public()['connected'])

    def test_restart_requires_remote_verification(self):
        from feishu_api import APIConnection
        self.configured();self.connection.client._accept_tokens(self.token())
        other=APIConnection(self.connection.client.path,8859,request=lambda *args:dict(code=0,data=dict(open_id='user',name='Reviewer')))
        self.assertFalse(other.public()['connected'])
        self.assertTrue(other.check()['connected'])

    def test_pending_registration_resumes_after_restart_without_begin(self):
        from feishu_api import APIConnection
        self.connection._save_pending(dict(kind='registration',device_code='private-device',url='https://open.feishu.cn/page/cli',deadline=10**20,interval=1))
        other=APIConnection(self.connection.client.path,8859,request=lambda *args:self.calls.append(args) or dict(error='access_denied'))
        with patch.object(other,'_wait',return_value=False):other._connect()
        self.assertEqual(len(self.calls),1)
        self.assertIn(b'action=poll',self.calls[0][3])

    def test_full_registration_saves_app_before_opening_account_authorization(self):
        self.answers=[dict(user_code='visible',device_code='private-registration',expire_in=60,interval=1),
                      dict(client_id='app',client_secret='private-secret'),
                      dict(device_code='private-device',verification_uri_complete='https://accounts.feishu.cn/authorize',expires_in=60,interval=1),
                      self.token(),dict(code=0,data=dict(open_id='user'))]
        with patch.object(self.connection,'_wait',return_value=False):self.connection._connect()
        self.assertTrue(self.connection.public()['connected'])
        self.assertEqual(len(self.calls),5)
        self.assertNotIn('connection_pending',self.connection.client.vault)

    def test_dead_or_denied_remote_identity_is_not_connected(self):
        self.configured();self.connection.client._accept_tokens(self.token())
        self.answers=[dict(code=99991663,msg='private-server-error'),dict(code=20037,error='invalid_grant')]
        self.assertFalse(self.connection.check()['connected'])
        self.assertEqual(self.connection.client.public()['user_authorization'],'expired')
        self.assertNotIn('private-server-error',str(self.connection.public()))

    def test_workbench_restores_active_account_and_permissions_before_check(self):
        from feishu_cli import FeishuConnection
        from feishu_api import SCOPES
        self.configured()
        self.connection.client._accept_tokens(self.token(SCOPES+' docx:document:write_only'))
        self.connection.client.vault['expires_at']=0
        self.connection.client._persist()
        path=self.connection.client.path.with_name('feishu.json')
        path.with_name('feishu-connection.json').write_text('{"mode":"api"}')
        restored=FeishuConnection(path,8859)
        state=restored.public()
        self.assertTrue(state['user_connected'])
        self.assertTrue(state['write_authorized'])
        self.assertTrue(state['media_authorized'])
        self.assertFalse(state['manual']['user_connected'])
        renewed=self.token(SCOPES+' docx:document:write_only')
        renewed.pop('refresh_token')
        restored.api.client.request=lambda *args:self.calls.append(args) or renewed
        self.assertEqual(restored.api.client.token('user'),renewed['access_token'])
        self.assertEqual(len(self.calls),1)
        self.assertIn(b'grant_type=refresh_token',self.calls[0][3])
        self.assertEqual(restored.api.client.vault['refresh_token'],'private-refresh')

    def test_unavailable_service_does_not_start_consent_again(self):
        self.configured();self.connection.client._accept_tokens(self.token())
        self.answers=[ValidationError('network unavailable')]
        self.connection._connect()
        self.assertEqual(len(self.calls),1)
        self.assertTrue(self.connection.client.public()['user_connected'])
        self.assertEqual(self.connection.public()['state'],'error')

    def test_existing_edit_scope_is_retained_when_renewing_consent(self):
        from feishu_api import SCOPES
        self.configured();self.connection.client._accept_tokens(self.token(SCOPES+' docx:document:write_only'))
        self.answers=[dict(error='access_denied')]
        self.connection._connect(reauthorize=True)
        self.assertIn(b'docx%3Adocument%3Awrite_only',self.calls[0][3])
        self.assertTrue(self.connection.client.public()['write_authorized'])

    def test_failed_application_save_does_not_switch_to_session_credentials(self):
        with patch('feishu_api.protect_secret',side_effect=ValidationError('denied')):
            with self.assertRaises(ValidationError):self.configured()
        self.assertFalse(self.connection.public()['configured'])


if __name__ == '__main__': unittest.main()
