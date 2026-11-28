"""Direct Feishu device authorization with Windows-encrypted file storage.

Protocol references (official CLI v1.0.99): internal/auth/app_registration.go,
device_flow.go and paths.go at https://github.com/larksuite/cli/tree/v1.0.99.
No CLI subprocess, registry credential backend, secret logging or remote writes
to documents. Application provisioning only follows an explicit Connect action.
"""
import base64
import json
from pathlib import Path
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from agent import NoRedirect, protect_secret
from domain import ValidationError
from feishu import Feishu, API, TOKEN, write_scopes

REGISTRATION = 'https://accounts.feishu.cn/oauth/v1/app/registration'
DEVICE = 'https://accounts.feishu.cn/oauth/v1/device_authorization'
USERINFO = API + '/authen/v1/user_info'
READ_SCOPES = ('docx:document:readonly', 'sheets:spreadsheet:readonly',
               'docs:document.comment:read', 'wiki:wiki:readonly')
# Request media permission on explicit authorization; older text-only grants
# stay usable during check/refresh until the user chooses to authorize again.
SCOPES = 'offline_access ' + ' '.join(READ_SCOPES) + ' docs:document.media:download sheets:spreadsheet:read'


def safe_url(value):
    try:
        url = urllib.parse.urlsplit(value)
        return value if (url.scheme == 'https' and url.hostname in ('open.feishu.cn', 'accounts.feishu.cn')
                         and not url.username and not url.password and url.port in (None, 443)) else ''
    except (ValueError, TypeError):
        return ''


def request_json(url, method, headers, body):
    if url not in (REGISTRATION, DEVICE, TOKEN, USERINFO) and not url.startswith(API + '/'):
        raise ValidationError('不支持的飞书接口')
    request = urllib.request.Request(url, body, headers, method=method)
    try:
        try:
            response = urllib.request.build_opener(NoRedirect).open(request, timeout=25)
        except urllib.error.HTTPError as error:
            if error.code not in (400, 401, 403, 429):
                raise ValidationError('飞书服务暂时不可用，请稍后重试') from None
            response = error
        with response:
            raw = response.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ValidationError('飞书响应超过读取限制')
        result = json.loads(raw)
        if not isinstance(result, dict): raise ValueError()
        return result
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise ValidationError('飞书连接暂时中断，请检查网络后重试') from None


def encrypted_write(path, value):
    """Fail closed and keep the previous file when encryption/write fails."""
    path = Path(path)
    plain = json.dumps(value, ensure_ascii=False)
    encrypted = protect_secret(plain)
    if protect_secret(encrypted, True) != plain:
        raise ValidationError('本机加密校验失败，尚未保存授权')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, prefix='.feishu-', suffix='.tmp', delete=False) as output:
            temporary = Path(output.name)
            json.dump(dict(app_id=value.get('app_id',''), encrypted=encrypted), output)
        temporary.replace(path)
    finally:
        if temporary and temporary.exists(): temporary.unlink()


class APIClient(Feishu):
    def __init__(self, path, port, request):
        super().__init__(path, port, transport=request)
        # Use the same codec for load/write, including OS-isolated unit tests.
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding='utf-8'))
                self.vault = json.loads(protect_secret(saved['encrypted'], True))
                self.app_id = self.vault.pop('app_id', saved.get('app_id',''))
                self.storage = 'encrypted'; self.load_error = ''
            except (ValueError, OSError, KeyError, ValidationError):
                self.vault = {}; self.load_error = '本机保存的飞书授权无法读取，请重新连接。'

    def _persist(self):
        encrypted_write(self.path, dict(self.vault, app_id=self.app_id))
        self.storage = 'encrypted'

    def save(self, data):
        before, app_id = dict(self.vault), self.app_id
        try: return super().save(data)
        except Exception:
            self.vault, self.app_id = before, app_id
            raise

    def _accept_tokens(self, result):
        if str(result.get('token_type', 'Bearer')).lower() != 'bearer':
            raise ValidationError('飞书返回了不兼容的授权类型，本次未保存，请使用原有连接方式。')
        scope = result.get('scope', self.vault.get('granted_scope',''))
        if any(item not in str(scope).replace(',', ' ').split() for item in READ_SCOPES):
            raise ValidationError('尚未授予全部稿件读取权限，请在飞书授权页面确认所需权限。')
        before = dict(self.vault)
        try:
            self.vault['granted_scope'] = scope
            super()._accept_tokens(result)
        except Exception:
            self.vault = before
            raise


class APIConnection:
    def __init__(self, path, port, request=request_json):
        self.client = APIClient(path, port, request)
        self.request = request
        self.lock = self.client.lock
        self.stop = threading.Event()
        self.worker = None
        self.state = 'idle'; self.message = ''; self.error_code = ''
        self.connected = False; self.user_name = ''; self.url = ''
        self.pending = self.client.vault.get('connection_pending')

    def public(self):
        with self.lock:
            return dict(state=self.state, message=self.message, error_code=self.error_code,
                        configured=self.client.public()['configured'], connected=self.connected,
                        user_name=self.user_name, busy=bool(self.worker and self.worker.is_alive()),
                        url=self.url, qr='', installed=True, missing_scopes=[], transport='api')

    def _check_storage(self):
        path = self.client.path.with_name('.feishu-storage-check.json')
        marker = secrets.token_hex(12)
        try:
            encrypted_write(path, dict(probe=marker))
            data = json.loads(path.read_text(encoding='utf-8'))
            if json.loads(protect_secret(data['encrypted'], True)).get('probe') != marker:
                raise ValidationError('本机授权存储校验失败')
        finally:
            if path.exists(): path.unlink()

    def _post(self, url, values, basic=False):
        headers = {'Content-Type':'application/x-www-form-urlencoded'}
        if basic:
            pair = self.client.app_id + ':' + self.client.vault['app_secret']
            headers['Authorization'] = 'Basic ' + base64.b64encode(pair.encode()).decode()
        return self.request(url, 'POST', headers, urllib.parse.urlencode(values).encode())

    def _wait(self, seconds):
        return self.stop.wait(seconds)

    def _set(self, **values):
        with self.lock:
            if self.stop.is_set(): return
            for key, value in values.items(): setattr(self, key, value)

    def _save_pending(self, pending):
        with self.lock:
            if self.stop.is_set(): return
            self.client.vault['connection_pending'] = pending
            self.client._persist()
            self.pending = pending

    def _forget_pending(self):
        self.pending = None
        self.client.vault.pop('connection_pending', None)
        self.client._persist()

    def _begin(self, kind, write=False):
        if kind == 'registration':
            data = self._post(REGISTRATION, dict(action='begin', archetype='PersonalAgent', auth_method='client_secret', request_user_info='open_id tenant_brand'))
            user_code = data.get('user_code')
            url = 'https://open.feishu.cn/page/cli?' + urllib.parse.urlencode({'user_code':user_code,'from':'cli','lpv':'1.0.99','ocv':'1.0.99'}) if user_code else ''
            expiry = data.get('expire_in', data.get('expires_in',600))
        else:
            data = self._post(DEVICE, dict(client_id=self.client.app_id,scope=write_scopes(SCOPES,write,self.client.public())), basic=True)
            url = data.get('verification_uri_complete') or data.get('verification_uri')
            expiry = data.get('expires_in',240)
        if data.get('error'): raise ValidationError('飞书暂未允许发起授权，请稍后重试或使用已有应用配置。')
        if not safe_url(url) or not isinstance(data.get('device_code'),str) or not data['device_code']:
            raise ValidationError('飞书未返回有效授权页面，请稍后重试。')
        pending = dict(kind=kind,device_code=data['device_code'],url=url,
                       deadline=time.time()+max(1,min(int(expiry),1800)),interval=max(1,min(int(data.get('interval',5)),60)))
        self._save_pending(pending)

    def _poll(self):
        pending = self.pending
        self._set(state='waiting_app' if pending['kind']=='registration' else 'waiting_auth', url=pending['url'],
                  message='请在飞书官方页面完成操作，完成后这里会自动继续。')
        interval = pending['interval']
        while time.time() < pending['deadline'] and not self.stop.is_set():
            if self._wait(interval): return None
            try:
                if pending['kind']=='registration':
                    data = self._post(REGISTRATION,dict(action='poll',device_code=pending['device_code']))
                else:
                    data = self._post(TOKEN,dict(grant_type='urn:ietf:params:oauth:grant-type:device_code',device_code=pending['device_code'],client_id=self.client.app_id,client_secret=self.client.vault['app_secret']))
            except ValidationError:
                interval=min(interval+2,60)
                continue
            if self.stop.is_set(): return None
            brand = data.get('user_info',{}).get('tenant_brand')
            if brand and brand != 'feishu':
                raise ValidationError('当前连接支持飞书账号，请使用飞书账号完成授权。')
            error = data.get('error')
            if error in ('authorization_pending','slow_down'):
                if error=='slow_down': interval=min(interval+5,60)
                continue
            if error:
                with self.lock: self._forget_pending()
                raise ValidationError('授权已取消或过期，请重新连接。' if error in ('access_denied','expired_token','invalid_grant') else '飞书未接受本次授权，请重新连接。')
            complete = (data.get('client_id') and data.get('client_secret')) if pending['kind']=='registration' else data.get('access_token')
            if complete: return data
        if not self.stop.is_set():
            with self.lock: self._forget_pending()
            raise ValidationError('飞书授权页面已过期，请重新连接。')
        return None

    def verify(self):
        token = self.client.token('user')
        scope = self.client.vault.get('granted_scope','').replace(',',' ').split()
        if any(item not in scope for item in READ_SCOPES):
            raise ValidationError('请重新授权稿件、表格和评论的读取权限。')
        data = self.client._call(USERINFO, token=token).get('data',{})
        if not data.get('open_id'): raise ValidationError('飞书账号校验未通过，请重新授权。')
        self._set(connected=True, state='connected',error_code='',url='', user_name=str(data.get('name','')),message='飞书账号和稿件读取权限已验证，授权已加密保存。')
        return True

    def _connect(self, reauthorize=False, write=False):
        try:
            self._check_storage()
            if self.client.load_error: raise ValidationError(self.client.load_error)
            if reauthorize and self.pending and self.pending.get('kind') == 'authorization':
                with self.lock: self._forget_pending()
            if not reauthorize and self.client.public()['user_connected']:
                try:
                    if self.verify(): return
                except ValidationError:
                    if self.client.public()['user_authorization'] != 'expired': raise
            if self.pending and self.pending['deadline'] <= time.time():
                with self.lock: self._forget_pending()
            if not self.client.public()['configured']:
                if not self.pending: self._begin('registration')
                data = self._poll()
                if data is None: return
                with self.lock:
                    if self.stop.is_set(): return
                    self.client.save(dict(app_id=data['client_id'],app_secret=data['client_secret'],script_enabled=True,wiki_enabled=True))
                    self.pending = None
            if not self.pending: self._begin('authorization',write=write)
            data = self._poll()
            if data is None: return
            with self.lock:
                if self.stop.is_set(): return
                self.client._accept_tokens(data)
                self._forget_pending()
            self.verify()
        except Exception as error:
            self._set(state='error',connected=False,url='',message=str(error) if isinstance(error,ValidationError) else '飞书连接未完成，已有配置已保留，请重试。')

    def start(self, reauthorize=False, write=False):
        with self.lock:
            if self.worker and self.worker.is_alive(): return self.public()
            self.stop.clear(); self.state='preparing'; self.message='正在连接飞书…'; self.error_code=''; self.url=''
            self.worker=threading.Thread(target=self._connect,kwargs=dict(reauthorize=reauthorize,write=write),daemon=True);self.worker.start()
            return self.public()

    def check(self):
        with self.lock:
            if self.worker and self.worker.is_alive(): return self.public()
            self.stop.clear()
            if self.pending and self.pending['deadline']>time.time(): return self.start()
            if not self.client.public()['configured']:
                self.state='idle';self.message='尚未完成飞书绑定。点击连接后，在飞书官方页面确认即可。'
                return self.public()
        try: self.verify()
        except ValidationError as error:
            expired = self.client.public()['user_authorization'] == 'expired'
            self._set(state='reauthorization_required' if expired else 'idle', connected=False,
                      error_code='authorization_expired' if expired else '',
                      message='飞书账号授权已过期，请重新授权；已有应用和稿件记录会保留。' if expired else str(error))
        return self.public()

    def cancel(self):
        with self.lock:
            self.stop.set();self.state='idle';self.url='';self.message='连接已暂停，重新连接可继续本次授权。'
        return self.public()

    def disconnect(self):
        self.cancel()
        with self.lock:
            self.client.disconnect(); self.pending=None; self.connected=False
        return self.public()
