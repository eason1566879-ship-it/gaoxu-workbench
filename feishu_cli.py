"""Official CLI lifecycle, manuscript reads and confirmed annotation writes."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import urllib.parse

from domain import ValidationError
from feishu import Feishu, API, annotation_endpoint, SHEET_WRITE_SCOPES, write_scopes

ROOT=Path(__file__).resolve().parent
VERSION='1.0.99'
READ_SCOPES=('docx:document:readonly','sheets:spreadsheet:readonly','docs:document.comment:read','wiki:wiki:readonly')
SCOPES='offline_access '+' '.join(READ_SCOPES)+' docs:document.media:download sheets:spreadsheet:read'
STORAGE_ERROR='飞书凭证无法保存到 Windows。请在本机双击 Start-Current-Workbench.cmd，启动器会检查并恢复异常后台；随后回到这里检查修复结果。不要重复创建飞书应用。'
INSTALL_LOCK=threading.Lock()
ALLOWED_PATHS=(r'/docx/v1/documents/[A-Za-z0-9_-]+(?:/raw_content|/blocks)?',
               r'/sheets/v3/spreadsheets/[A-Za-z0-9_-]+/sheets/query',
               r'/sheets/v2/spreadsheets/[A-Za-z0-9_-]+/metainfo',
               r'/sheets/v2/spreadsheets/[A-Za-z0-9_-]+/values/[A-Za-z0-9_!:%.-]+',
               r'/wiki/v2/spaces/get_node',
               r'/drive/v1/files/[A-Za-z0-9_-]+/comments(?:/[A-Za-z0-9_-]+/replies)?')


class CredentialStoreError(ValidationError):
    code='credential_store_unavailable'

    def __init__(self):
        super().__init__(STORAGE_ERROR)


def official_url(url):
    try:
        p=urllib.parse.urlsplit(url)
        return url if p.scheme=='https' and p.hostname in ('open.feishu.cn','accounts.feishu.cn') and not p.username and not p.password and p.port in (None,443) else ''
    except (ValueError,TypeError):return ''


def unwrap_response(value):
    if not isinstance(value,dict) or value.get('ok') is not True:
        raise ValidationError('飞书读取失败，请检查连接、应用读取权限和文档共享权限')
    return dict(code=0,data=value.get('data',{}))


def parse_json(output):
    # CLI stdout is JSON; stderr may contain bounded progress or notifier lines.
    decoder=json.JSONDecoder()
    for i,char in enumerate(output):
        if char!='{':continue
        try:
            result,_=decoder.raw_decode(output[i:])
            if isinstance(result,dict):return result
        except ValueError:pass
    raise ValidationError('飞书连接器未返回有效结果，请重试')


class CLIRuntime:
    def __init__(self,data_dir):
        self.config_dir=(Path(data_dir)/'feishu-cli').resolve()
        self.package=ROOT/'.runtime/feishu-cli/node_modules/@larksuite/cli'
        self.binary=self.package/'bin'/('lark-cli.exe' if os.name=='nt' else 'lark-cli')
        self.lock=threading.RLock();self.stop=threading.Event();self.worker=None;self.process=None
        self.state='idle';self.message='';self.error_code='';self.url='';self.qr='';self.device_code=''
        self.connected=False;self.app_id='';self.user_name='';self.missing_scopes=[];self.checked_at=0
        self.granted_scopes=None
        self.storage_checked_at=0;self.storage_lock=threading.Lock()

    def environment(self):
        env={k:v for k,v in os.environ.items() if not k.startswith(('LARK_','LARKSUITE_','OPENCLAW_','HERMES_'))}
        env.update(LARKSUITE_CLI_CONFIG_DIR=str(self.config_dir),LARKSUITE_CLI_NO_UPDATE_NOTIFIER='1',LARKSUITE_CLI_NO_SKILLS_NOTIFIER='1',NO_COLOR='1')
        return env

    def _check_storage(self):
        if os.name!='nt' or not self.binary.is_file():return
        with self.storage_lock:
            if self.storage_checked_at and time.monotonic()-self.storage_checked_at<300:return
            # Probe the actual executable: Python registry access can succeed even
            # when the CLI child is denied. Use only synthetic credentials and an
            # isolated config, never the real app or account. Config is saved before
            # CLI's network probe; a rejected synthetic app is expected.
            probe=CLIRuntime(self.config_dir/'storage-check')
            app='cli_workbench_storage_'+hashlib.sha256(str(self.config_dir).encode()).hexdigest()[:16]
            config=probe.config_dir/'config.json'
            try:
                try:probe._run(['config','init','--app-id',app,'--app-secret-stdin','--brand','feishu'],15,input_data=b'workbench-storage-check-not-a-real-secret\n')
                except CredentialStoreError:raise
                except ValidationError:
                    if not config.is_file():raise
                if not config.is_file():raise ValidationError('飞书连接器未完成存储检查，请检查连接器后重试')
                self.storage_checked_at=time.monotonic()
            finally:
                if config.is_file():
                    try:probe._run(['config','remove'],15)
                    except ValidationError:pass

    def public(self):
        with self.lock:
            return dict(state=self.state,message=self.message,error_code=self.error_code,url=self.url,qr=self.qr,installed=self.binary.is_file(),
                        configured=(self.config_dir/'config.json').is_file(),connected=self.connected,
                        user_name=self.user_name,missing_scopes=list(self.missing_scopes),busy=bool(self.worker and self.worker.is_alive()),
                        media_authorized=None if self.granted_scopes is None else 'docs:document.media:download' in self.granted_scopes,
                        write_authorized=None if self.granted_scopes is None else bool(self.granted_scopes & {'docx:document','docx:document:write_only'}),
                        sheet_write_authorized=None if self.granted_scopes is None else bool(self.granted_scopes & SHEET_WRITE_SCOPES))

    def _set(self,**values):
        with self.lock:
            if not self.stop.is_set():
                for key,value in values.items():setattr(self,key,value)

    def _run(self,args,timeout=45,on_line=None,connection=False,command=None,input_data=None):
        self.config_dir.mkdir(parents=True,exist_ok=True)
        if connection and self.stop.is_set():raise ValidationError('连接已取消')
        flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
        try:
            proc=subprocess.Popen(command or [str(self.binary),*args],cwd=self.config_dir,env=self.environment(),
                                  stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=flags)
        except OSError:raise ValidationError('无法启动飞书连接器，请重试自动准备或使用高级配置') from None
        if connection:
            with self.lock:
                self.process=proc
                if self.stop.is_set():proc.kill()
        chunks=[];overflow=[]
        def collect():
            total=0
            for line in iter(proc.stdout.readline,b''):
                total+=len(line)
                if total>8_000_000:
                    overflow.append(True);proc.kill();break
                text=line.decode('utf-8',errors='replace');chunks.append(text)
                if on_line:on_line(text)
        reader=threading.Thread(target=collect,daemon=True);reader.start()
        if input_data is not None:
            try:proc.stdin.write(input_data);proc.stdin.flush()
            except BrokenPipeError:pass
            finally:proc.stdin.close()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill();proc.wait();raise ValidationError('飞书连接等待超时，请重新连接获取新链接') from None
        finally:
            reader.join(timeout=3);proc.stdout.close()
            if connection:
                with self.lock:
                    if self.process is proc:self.process=None
        if overflow:raise ValidationError('飞书返回内容过大，请缩小读取范围')
        if connection and self.stop.is_set():raise ValidationError('连接已取消')
        output=''.join(chunks)
        if proc.returncode:
            # Never put raw CLI output into UI/logs (it may contain credentials).
            try:detail=parse_json(output).get('error',{});category=detail.get('type','')
            except ValidationError:detail={};category=''
            if 'keychain' in str(detail.get('message','')).lower():raise CredentialStoreError()
            if category in ('authentication','authorization','config'):
                raise ValidationError('飞书授权不可用或缺少权限，请重新连接并完成官方页面的授权')
            raise ValidationError('飞书连接器执行未完成，请检查网络后重试；也可使用高级手动配置')
        return output

    def _ensure_installed(self):
        with INSTALL_LOCK:
            if self.binary.is_file():return
            node=shutil.which('node');npm=Path(node).parent/'node_modules/npm/bin/npm-cli.js' if node else None
            if not node or not npm.is_file():raise ValidationError('自动准备需要 Node.js（含 npm），请先安装后重试，或使用高级手动配置')
            self._set(state='installing',message='首次连接，正在准备飞书官方连接器…')
            prefix=ROOT/'.runtime/feishu-cli'
            self._run([],240,connection=True,command=[node,str(npm),'install','--prefix',str(prefix),'--cache',str(ROOT/'.runtime/npm-cache'),'--ignore-scripts','--no-audit','--no-fund','@larksuite/cli@'+VERSION])
            self._run([],180,connection=True,command=[node,str(self.package/'scripts/install.js')])
            if not self.binary.is_file():raise ValidationError('飞书连接器安装未完成，请检查网络后重试')

    def _publish_url(self,url,state):
        url=official_url(url)
        if not url:return
        self._set(url=url,qr='',state=state,message='请在飞书官方页面完成操作，工作台会自动检查结果。')
        def qr():
            name='connection-'+hashlib.sha256(url.encode()).hexdigest()[:16]+'.png'
            try:
                self._run(['auth','qrcode',url,'--output',name],20)
                blob=(self.config_dir/name).read_bytes()
                with self.lock:
                    if self.url==url and not self.stop.is_set() and len(blob)<300_000:
                        self.qr='data:image/png;base64,'+base64.b64encode(blob).decode()
            except (OSError,ValidationError):pass
        threading.Thread(target=qr,daemon=True).start()

    def accept_status(self,result,local_only=False):
        user=result.get('identities',{}).get('user',{})
        scopes=set(re.split(r'[ ,]+',user.get('scope','')))
        with self.lock:
            self.app_id=result.get('appId','');self.user_name=user.get('userName','')
            self.granted_scopes=scopes if user.get('scope') else None
            self.missing_scopes=[s for s in READ_SCOPES if s not in scopes]
            self.connected=bool(user.get('available') and (local_only or user.get('verified') is True) and not self.missing_scopes)
            self.checked_at=0 if local_only else time.monotonic()
        return self.connected

    def restore(self):
        # Read the CLI's own local status. The first actual read still verifies it.
        try:
            self.accept_status(parse_json(self._run(['auth','status','--json'],5)),local_only=True)
            if self.connected:self.state='connected'
        except ValidationError as error:
            self.state='error';self.message=str(error);self.error_code=getattr(error,'code','')

    def verify(self,connection=False):
        result=parse_json(self._run(['auth','status','--json','--verify'],45,connection=connection))
        with self.lock:
            if connection and self.stop.is_set():raise ValidationError('连接已取消')
            return self.accept_status(result)

    def start(self,reauthorize=False,write=False):
        with self.lock:
            if self.worker and self.worker.is_alive():return self.public()
            self.stop.clear();self.url='';self.qr='';self.message='正在准备连接…';self.error_code='';self.state='preparing'
            self.worker=threading.Thread(target=self._connect,kwargs=dict(reauthorize=reauthorize,write=write),daemon=True);self.worker.start()
            return self.public()

    def check(self):
        # A check must never create another app or replace an in-flight login.
        try:self._check_storage()
        except ValidationError as error:
            with self.lock:self.state='error';self.message=str(error);self.error_code=getattr(error,'code','');self.connected=False
            return self.public()
        with self.lock:
            if self.worker and self.worker.is_alive():return self.public()
            self.error_code='';self.stop.clear()
            if not (self.config_dir/'config.json').is_file():
                self.state='idle';self.connected=False
                self.message='尚未收到这次连接的应用凭证。若飞书已显示创建成功，请保留成功页，不要重复创建应用。'
                return self.public()
        try:
            if self.verify():self._set(state='connected',url='',qr='',message='飞书身份和审稿读取权限已验证。')
            else:self._set(state='idle',message='应用已保存，账号读取权限尚未验证通过。连接时会继续授权，不会重新创建应用。')
        except ValidationError as error:self._set(state='error',message=str(error),error_code=getattr(error,'code',''),connected=False)
        return self.public()

    def _connect(self,reauthorize=False,write=False):
        try:
            self._ensure_installed()
            self._check_storage()
            if (self.config_dir/'config.json').is_file():
                if not reauthorize and self.verify(connection=True):
                    self._set(state='connected',message='飞书身份和审稿读取权限已验证。');return
            else:
                self._set(state='creating',message='正在获取飞书官方创建页面…')
                def capture(line):
                    for url in re.findall(r'https://[^\s\x1b<>"\u2580-\u259f]+',line):
                        if official_url(url) and '/page/cli' in url:self._publish_url(url,'waiting_app')
                self._run(['config','init','--new','--brand','feishu','--lang','zh'],900,on_line=capture,connection=True)
                if not (self.config_dir/'config.json').is_file():raise ValidationError('飞书应用配置未完成，请重试')
            self._set(state='authorizing',url='',qr='',message='正在获取飞书账号授权页面…')
            login=parse_json(self._run(['auth','login','--scope',write_scopes(SCOPES,write,self.public()),'--no-wait','--json'],45,connection=True))
            url=official_url(login.get('verification_url',''));code=login.get('device_code','')
            if not url or not isinstance(code,str) or not code:raise ValidationError('飞书未返回有效授权链接，请重新连接')
            self.device_code=code;self._publish_url(url,'waiting_auth')
            self._run(['auth','login','--device-code',code,'--json'],900,connection=True)
            self.device_code='';self._set(state='checking',url='',qr='',message='正在验证账号和审稿读取权限…')
            if not self.verify(connection=True):raise ValidationError('账号尚未完成全部审稿读取授权，请重新连接并允许所需权限')
            self._set(state='connected',message='飞书身份和审稿读取权限已验证。',url='',qr='')
        except Exception as error:
            message=str(error) if isinstance(error,ValidationError) else '飞书连接未完成，请重试'
            self._set(state='error',message=message,error_code=getattr(error,'code',''),url='',qr='')
        finally:self.device_code=''

    def cancel(self):
        with self.lock:
            self.stop.set()
            if self.process and self.process.poll() is None:self.process.kill()
            self.state='idle';self.url='';self.qr='';self.message='连接已暂停，可重新连接。';self.error_code='';self.device_code=''
        if self.worker and self.worker is not threading.current_thread():self.worker.join(timeout=1)
        return self.public()

    def get(self,path,identity):
        parsed=urllib.parse.urlsplit(path)
        if parsed.scheme or parsed.netloc or '..' in urllib.parse.unquote(parsed.path) or not parsed.path.startswith('/open-apis/') or not any(re.fullmatch(p,parsed.path[len('/open-apis'):]) for p in ALLOWED_PATHS):
            raise ValidationError('工作台只允许读取稿件、表格和评论接口')
        if identity!='user':raise ValidationError('自动连接使用你的飞书身份；应用身份请使用高级手动配置')
        if not self.connected or time.monotonic()-self.checked_at>60:
            if not self.verify():raise ValidationError('请先完成飞书账号连接和审稿读取授权')
        args=['api','GET',parsed.path,'--as','user','--format','json']
        if parsed.query:args+=['--params',json.dumps(dict(urllib.parse.parse_qsl(parsed.query)),ensure_ascii=False)]
        try:return unwrap_response(parse_json(self._run(args,60)))
        except ValidationError:
            self.checked_at=0
            raise


class CLIReader(Feishu):
    def _sheet_write_request(self, workbook, operation, payload, token):
        methods = {'sheets_batch_update': 'POST', 'dimension_range': 'POST', 'values': 'PUT','values_batch_update':'POST'}
        if token != 'user' or operation not in methods or not re.fullmatch(r'[A-Za-z0-9_-]+', workbook):
            raise ValidationError('飞书表格写回参数无效')
        path = '/open-apis/sheets/v2/spreadsheets/' + workbook + '/' + operation
        args = ['api', methods[operation], path, '--data', '-', '--as', 'user', '--format', 'json']
        return unwrap_response(parse_json(self.cli._run(args, 60, input_data=json.dumps(payload).encode())))

    def _request_sheet_display(self,file_token,payload,token):
        if token!='user' or not re.fullmatch(r'[A-Za-z0-9_-]+',file_token) or payload.get('tool_name') not in ('get_cell_ranges','get_sheet_structure'):
            raise ValidationError('表格排版读取参数无效')
        path='/open-apis/sheet_ai/v2/spreadsheets/'+file_token+'/tools/invoke_read'
        args=['api','POST',path,'--data','-','--as','user','--format','json']
        return unwrap_response(parse_json(self.cli._run(args,60,input_data=json.dumps(payload).encode())))

    def _annotation_request(self, document, revision, client_token, payload, token, parent_id=None):
        if token!='user':
            raise ValidationError('请使用当前飞书用户的新版文档。')
        method, path = annotation_endpoint(document, parent_id)
        args=['api',method,'/open-apis'+path,
              '--params',json.dumps(dict(document_revision_id=revision,client_token=client_token)),
              '--data','-','--as','user','--format','json']
        return unwrap_response(parse_json(self.cli._run(args,60,input_data=json.dumps(payload).encode())))

    def __init__(self,cli):self.cli=cli;self.vault=dict(script_enabled=True,wiki_enabled=True)
    def token(self,identity):return identity
    def _download_media(self,*args):raise ValidationError('当前旧版 CLI 连接未支持图片下载，请使用工作台的 API 连接')
    def _call(self,url,method='GET',values=None,token=None,form=False):
        if method!='GET' or values is not None or not url.startswith(API+'/'):raise ValidationError('飞书稿件接入仅支持读取')
        return self.cli.get(url.removeprefix('https://open.feishu.cn'),token or 'user')


class FeishuConnection:
    def __init__(self,path,port):
        self.manual=Feishu(path,port);self.cli=CLIRuntime(Path(path).parent);self.reader=CLIReader(self.cli)
        from feishu_api import APIConnection
        self.api=APIConnection(Path(path).with_name('feishu-api.json'),port)
        self.choice=Path(path).with_name('feishu-connection.json')
        try:self.mode=json.loads(self.choice.read_text()).get('mode','manual')
        except (OSError,ValueError):self.mode='manual'
        # Keep functioning legacy connections. Empty/failed CLI setups use the
        # direct API flow; no registry store or CLI subprocess is needed.
        if self.mode=='cli' and not self.cli.public()['configured']:self.mode='api'
        if self.mode=='cli':self.cli.restore()
    @property
    def automatic(self):return self.cli if self.mode=='cli' else self.api
    def choose(self,mode):
        self.mode=mode;self.choice.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.choice.with_suffix('.tmp');tmp.write_text(json.dumps(dict(mode=mode)),encoding='utf-8');tmp.replace(self.choice)
    def public(self):
        manual=self.manual.public()
        result=manual.copy();cli=self.cli.public()
        if self.mode=='cli':result.update(configured=cli['configured'],user_connected=cli['connected'],user_authorization='available' if cli['connected'] else 'required',media_authorized=cli['media_authorized'],write_authorized=cli['write_authorized'],sheet_write_authorized=cli['sheet_write_authorized'],script_enabled=True,wiki_enabled=True,app_id=self.cli.app_id,storage='cli',message=cli['message'])
        if self.mode=='api':
            cli=self.api.public()
            result=self.api.client.public()
            result.update(script_enabled=True,wiki_enabled=True,message=result['message'] or cli['message'])
        result.update(mode=self.mode,cli=cli,manual=manual);return result
    def start_cli(self):self.choose('cli');return self.cli.start()
    def start_auto(self,reauthorize=False,write=False):
        if self.mode=='cli' and self.cli.public()['configured']:return self.cli.start(reauthorize=reauthorize,write=write)
        self.cli.cancel()
        if not self.api.client.public()['configured'] and self.manual.public()['configured']:
            self.api.client.save(dict(app_id=self.manual.app_id,app_secret=self.manual.vault['app_secret'],script_enabled=True,wiki_enabled=True))
        self.choose('api');return self.api.start(reauthorize=reauthorize,write=write)
    def save(self,data):
        result=self.manual.save(data);self.cli.cancel();self.api.cancel();self.choose('manual');return self.public()
    def authorize_url(self,write=False):return self.manual.authorize_url(write=write)
    def callback(self,state,code):return self.manual.callback(state,code)
    def disconnect(self):
        if self.mode=='api':self.api.disconnect()
        elif self.mode=='cli':
            self.cli.cancel();self.cli._run(['auth','logout','--json']);self.cli.connected=False
        else:self.manual.disconnect()
        return self.public()
    def read_script(self,*args,**kwargs):return (self.api.client if self.mode=='api' else self.reader if self.mode=='cli' else self.manual).read_script(*args,**kwargs)
    def comments(self,*args,**kwargs):return (self.api.client if self.mode=='api' else self.reader if self.mode=='cli' else self.manual).comments(*args,**kwargs)
