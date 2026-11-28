"""Feishu manuscript reader and confirmed annotation writes."""
import base64,hashlib,json,re,secrets,threading,time,urllib.parse,urllib.request,urllib.error
from pathlib import Path
from domain import ValidationError,required
from agent import protect_secret,NoRedirect
from feishu_scripts import ScriptReaderMixin

API='https://open.feishu.cn/open-apis'
TOKEN='https://accounts.feishu.cn/oauth/v3/token'
SCOPES='offline_access docs:document.comment:read'
SHEET_WRITE_SCOPES={'sheets:spreadsheet','drive:drive'}

def write_scopes(base, requested, permissions):
    scopes=base.split()
    if requested is True or permissions.get('write_authorized'):
        scopes.append('docx:document:write_only')
    if requested=='sheet' or permissions.get('sheet_write_authorized'):
        scopes.append('sheets:spreadsheet')
    return ' '.join(scopes)

class AnnotationRejected(ValidationError):
    """Feishu explicitly rejected the revision-bound batch."""


def annotation_endpoint(document, parent_id=None):
    for block_id in [document] if parent_id is None else [document, parent_id]:
        if not isinstance(block_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', block_id):
            raise ValidationError('飞书文档或段落标识无效，请重新预览。')
    base = '/docx/v1/documents/' + document + '/blocks/'
    return ('PATCH', base + 'batch_update') if parent_id is None else ('POST', base + parent_id + '/children')

def transport(url,method,headers,body):
    try:
        req=urllib.request.Request(url,body,headers,method=method)
        with urllib.request.build_opener(NoRedirect).open(req,timeout=30) as response:raw=response.read(8_000_001)
        if len(raw)>8_000_000:raise ValidationError('飞书单页返回过大，本次未同步；请缩小文档范围')
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        if e.code in (400,401,403):
            with e:
                try:
                    payload=json.loads(e.read(64000))
                    if isinstance(payload,dict) and (payload.get('error') or payload.get('code')):return payload
                except (OSError,ValueError):pass
        raise ValidationError(f'飞书返回 HTTP {e.code}，请核对应用权限、文档共享权限与读取身份') from None
    except (urllib.error.URLError,TimeoutError,OSError,ValueError):raise ValidationError('飞书连接中断或响应无效，本次未同步；可稍后重试') from None

class Feishu(ScriptReaderMixin):
    def __init__(self,path,port,transport=transport):
        self.path=Path(path);self.port=port;self.request=transport;self.lock=threading.RLock();self.pending={};self.vault={};self.app_id='';self.storage='none';self.load_error=''
        if self.path.exists():
            try:
                saved=json.loads(self.path.read_text(encoding='utf-8'));self.app_id=saved.get('app_id','')
                if saved.get('encrypted'):
                    self.vault=json.loads(protect_secret(saved['encrypted'],True));self.storage='encrypted'
            except (ValueError,OSError,ValidationError):self.load_error='已保存的授权无法解密，请重新填写应用密钥并授权'
    @property
    def redirect_uri(self):return f'http://127.0.0.1:{self.port}/api/feishu/callback'
    def public(self):
        with self.lock:
            connected=bool(self.vault.get('access_token') and (self.vault.get('expires_at',0)>time.time() or (self.vault.get('refresh_token') and self.vault.get('refresh_expires_at',0)>time.time())))
            media_authorized='docs:document.media:download' in str(self.vault.get('granted_scope','')).replace(',',' ').split()
            grants=self.vault.get('granted_scope')
            granted=set(grants.replace(',',' ').split()) if grants else None
            write_authorized=bool({'docx:document','docx:document:write_only'} & granted) if granted is not None else None
            sheet_write_authorized=bool(SHEET_WRITE_SCOPES & granted) if granted is not None else None
            return dict(app_id=self.app_id,configured=bool(self.app_id and self.vault.get('app_secret')),user_connected=connected,user_authorization='available' if connected else 'expired' if self.vault.get('access_token') else 'required',media_authorized=media_authorized,write_authorized=write_authorized,sheet_write_authorized=sheet_write_authorized,storage=self.storage,redirect_uri=self.redirect_uri,scope=self.scope,wiki_enabled=bool(self.vault.get('wiki_enabled')),script_enabled=bool(self.vault.get('script_enabled')),message=self.load_error)
    @property
    def scope(self):return SCOPES+(' wiki:wiki:readonly' if self.vault.get('wiki_enabled') else '')+(' docx:document:readonly sheets:spreadsheet:readonly docs:document.media:download sheets:spreadsheet:read' if self.vault.get('script_enabled') else '')
    def _persist(self):
        encrypted=''
        try:encrypted=protect_secret(json.dumps(self.vault));self.storage='encrypted'
        except ValidationError:self.storage='session'
        self.path.parent.mkdir(parents=True,exist_ok=True);tmp=self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(app_id=self.app_id,encrypted=encrypted)),encoding='utf-8');tmp.replace(self.path)
    def save(self,data):
        with self.lock:
            app_id=required(data.get('app_id'),'App ID',200);secret=str(data.get('app_secret','')).strip()
            if app_id!=self.app_id and not secret:raise ValidationError('更换应用时请填写对应 App Secret')
            if secret and (app_id!=self.app_id or secret!=self.vault.get('app_secret')):
                self.vault=dict(app_secret=required(secret,'App Secret',1000));self.pending.clear()
            if not self.vault.get('app_secret'):raise ValidationError('请填写 App Secret')
            wiki=bool(data.get('wiki_enabled',self.vault.get('wiki_enabled',False)))
            scripts=bool(data.get('script_enabled',self.vault.get('script_enabled',False)))
            if wiki!=self.vault.get('wiki_enabled',False) or scripts!=self.vault.get('script_enabled',False):
                for key in ('access_token','refresh_token','expires_at','refresh_expires_at'):self.vault.pop(key,None)
                self.pending.clear()
            self.vault['wiki_enabled']=wiki
            self.vault['script_enabled']=scripts
            self.app_id=app_id;self.load_error='';self._persist()
            return self.public()
    def disconnect(self):
        with self.lock:
            self.vault={};self.app_id='';self.pending.clear();self._persist();return self.public()
    def _call(self,url,method='GET',values=None,token=None,form=False,renew=True):
        if not (url.startswith(API+'/') or url==TOKEN):raise ValidationError('不支持的飞书接口地址')
        headers={'Content-Type':'application/x-www-form-urlencoded' if form else 'application/json; charset=utf-8'}
        if token:headers['Authorization']='Bearer '+token
        body=(urllib.parse.urlencode(values).encode() if form else json.dumps(values).encode()) if values is not None else None
        result=self.request(url,method,headers,body)
        if not isinstance(result,dict) or result.get('code',0)!=0 or result.get('error'):
            code=result.get('code','authorization_failed') if isinstance(result,dict) else 'invalid_response'
            rejected_token=(code==99991677 or (url.endswith('/authen/v1/user_info') and code in (99991663,99991668)))
            if method=='GET' and token and rejected_token:
                with self.lock:
                    if token==self.vault.get('access_token'):
                        self.vault['expires_at']=0
                        self._persist()
                        if renew and self.public()['user_connected']:
                            return self._call(url,method,values,self.token('user'),form,renew=False)
            if (url==TOKEN and isinstance(values,dict) and values.get('grant_type')=='refresh_token'
                    and isinstance(result,dict) and (result.get('error')=='invalid_grant' or code in (20026,20037,99991669))):
                self.vault.update(expires_at=0,refresh_expires_at=0)
                self._persist()
                raise ValidationError('飞书账号授权已失效，请重新授权。')
            block_write = method == 'PATCH' or (method == 'POST' and url.startswith(API+'/docx/v1/documents/'))
            if block_write and isinstance(result,dict) and result.get('code'):
                raise AnnotationRejected(f'飞书未接受本次标注（{code}）。请重新定位原句；如缺少权限，请授权新版文档编辑并确认可编辑该文档。')
            if method in ('POST','PUT') and url.startswith(API+'/sheets/v2/spreadsheets/'):
                raise ValidationError(f'飞书未接受工作表写入（{code}）。请核对表格编辑授权及当前身份对这份表格的编辑权限。')
            raise ValidationError(f'飞书拒绝请求（{code}）。请核对应用已发布的读取权限、用户授权以及文档共享范围；失效授权需重新连接。')
        return result
    def _annotation_request(self, document, revision, client_token, payload, token, parent_id=None):
        method, path = annotation_endpoint(document, parent_id)
        query = urllib.parse.urlencode(dict(document_revision_id=revision, client_token=client_token))
        return self._call(API+path+'?'+query, method, payload, token=token)

    def write_annotations(self, document, revision, client_token, requests, token):
        result = self._annotation_request(document, revision, client_token, {'requests':requests}, token)
        data = result.get('data') or {}
        returned = [b.get('block_id') for b in data.get('blocks') or [] if isinstance(b,dict)]
        if len(returned) != len(requests) or set(returned) != {r['block_id'] for r in requests}:
            raise ValidationError('飞书未返回完整写回回执，请重新打开确认窗口核对。')
        return data.get('document_revision_id')

    def insert_annotation_paragraphs(self, document, revision, client_token, parent_id, index, notes, token):
        children = [
            {'block_type': 2, 'text': {'elements': [{'text_run': {
                'content': note, 'text_element_style': {'background_color': 8}
            }}]}} for note in notes
        ]
        return self._create_blocks(document, revision, client_token, parent_id, index, children, token)

    def _create_blocks(self, document, revision, client_token, parent_id, index, children, token):
        if not parent_id or type(index) is not int or index < 0 or not children:
            raise ValidationError('请选择要插入新增文字的段落位置。')
        result = self._annotation_request(document, revision, client_token, {'children':children, 'index':index},
                                          token, parent_id)
        data = result.get('data') or {}
        new_revision = data.get('document_revision_id')
        ids = [b.get('block_id') for b in data.get('children') or [] if isinstance(b, dict)]
        if (type(new_revision) is not int or new_revision <= revision or len(ids) != len(children)
                or not all(isinstance(b, str) and b for b in ids) or len(set(ids)) != len(ids)):
            raise ValidationError('飞书新增段落的回执不完整，请重新预览并核对写入结果。')
        return new_revision, ids

    @staticmethod
    def _suggestion_elements(paragraphs):
        text = '\n'.join(paragraphs)
        if not text.strip():
            raise ValidationError('建议稿正文为空，请重新预览。')
        # Keep paragraph breaks, including blank lines, when updating this same body block.
        return [{'text_run': {'content': text[i:i+1000]}} for i in range(0, len(text), 1000)]

    def create_suggestion_blocks(self, document, revision, client_token, parent_id, index, title, paragraphs, token):
        children = [
            {'block_type': 5, 'heading3': {'elements': [{'text_run': {'content': title}}]}},
            {'block_type': 2, 'text': {'elements': self._suggestion_elements(paragraphs)}},
        ]
        return self._create_blocks(document, revision, client_token, parent_id, index, children, token)

    def update_suggestion_body(self, document, revision, client_token, body_id, paragraphs, token):
        update = {'block_id': body_id, 'update_text_elements': {'elements': self._suggestion_elements(paragraphs)}}
        result = self._annotation_request(document, revision, client_token, {'requests': [update]}, token)
        data = result.get('data') or {}
        blocks = data.get('blocks') or []
        new_revision = data.get('document_revision_id')
        if (type(new_revision) is not int or new_revision <= revision or len(blocks) != 1
                or not isinstance(blocks[0], dict) or blocks[0].get('block_id') != body_id):
            raise ValidationError('飞书更新建议稿的回执不完整，请重新预览并核对写入结果。')
        return new_revision

    def authorize_url(self,write=False):
        with self.lock:
            if not self.public()['configured']:raise ValidationError('请先保存飞书应用配置')
            self.pending={k:v for k,v in self.pending.items() if v[1]>time.time()}
            state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(48);self.pending[state]=(verifier,time.time()+600)
            challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
            return 'https://accounts.feishu.cn/open-apis/authen/v1/authorize?'+urllib.parse.urlencode(dict(client_id=self.app_id,redirect_uri=self.redirect_uri,scope=write_scopes(self.scope,write,self.public()),state=state,response_type='code',code_challenge=challenge,code_challenge_method='S256'))
    def _accept_tokens(self,result):
        if not isinstance(result.get('access_token'),str) or not result['access_token']:raise ValidationError('飞书未返回有效用户令牌，请重新授权')
        try:
            access_expiry=time.time()+int(result['expires_in']);refresh_expiry=time.time()+int(result.get('refresh_token_expires_in',0))
        except (ValueError,TypeError,KeyError):raise ValidationError('飞书授权有效期无效，请重新授权') from None
        self.vault.update(access_token=result['access_token'],expires_at=access_expiry)
        # Rotated refresh tokens must be persisted before another refresh can run.
        self.vault.update(refresh_token=result.get('refresh_token',''),refresh_expires_at=refresh_expiry)
        if isinstance(result.get('scope'),str):self.vault['granted_scope']=result['scope']
        self._persist()
    def callback(self,state,code):
        with self.lock:
            pending=self.pending.pop(state,None)
            if not pending or pending[1]<time.time():raise ValidationError('授权链接已过期或来源无效，请从工作台重新发起授权')
            result=self._call(TOKEN,'POST',dict(grant_type='authorization_code',client_id=self.app_id,client_secret=self.vault['app_secret'],code=required(code,'授权码',2000),redirect_uri=self.redirect_uri,code_verifier=pending[0]),form=True)
            self._accept_tokens(result)
    def token(self,identity):
        with self.lock:
            if not self.public()['configured']:raise ValidationError('尚未配置飞书应用，请到模型与连接设置填写 App ID 和 App Secret')
            if identity=='app':
                if self.vault.get('tenant_expires_at',0)<time.time()+60:
                    result=self._call(API+'/auth/v3/tenant_access_token/internal','POST',dict(app_id=self.app_id,app_secret=self.vault['app_secret']))
                    if not result.get('tenant_access_token'):raise ValidationError('飞书没有返回应用令牌')
                    self.vault.update(tenant_access_token=result['tenant_access_token'],tenant_expires_at=time.time()+int(result.get('expire',0)))
                return self.vault['tenant_access_token']
            if identity!='user':raise ValidationError('未知读取身份')
            if self.vault.get('expires_at',0)<time.time()+60:
                if not self.vault.get('refresh_token') or self.vault.get('refresh_expires_at',0)<=time.time():
                    if self.vault.get('expires_at',0)>time.time():return self.vault['access_token']
                    raise ValidationError('请先连接飞书用户身份，或重新授权已过期的连接')
                result=self._call(TOKEN,'POST',dict(grant_type='refresh_token',client_id=self.app_id,client_secret=self.vault['app_secret'],refresh_token=self.vault['refresh_token']),form=True)
                if 'refresh_token' not in result:
                    result=dict(result,refresh_token=self.vault['refresh_token'],
                                refresh_token_expires_in=max(0,int(self.vault['refresh_expires_at']-time.time())))
                self._accept_tokens(result)
            return self.vault['access_token']
    def _pages(self,path,query,token):
        items=[];seen=set()
        for _ in range(100):
            result=self._call(API+path+'?'+urllib.parse.urlencode(query),token=token);data=result.get('data')
            if not isinstance(data,dict) or not isinstance(data.get('items'),list) or not isinstance(data.get('has_more'),bool):raise ValidationError('飞书分页响应不完整，本次未同步')
            items.extend(data['items'])
            if not data['has_more']:return items
            next_page=data.get('page_token')
            if not next_page or next_page in seen:raise ValidationError('飞书分页游标缺失或重复，本次未同步')
            seen.add(next_page);query=dict(query,page_token=next_page)
        raise ValidationError('飞书评论超过单次读取范围，本次未同步，请拆分文档')
    def comments(self,source):
        token=self.token(source['identity']);kind=source['file_type'];file_token=source['file_token']
        if kind=='wiki':
            if not self.vault.get('wiki_enabled'):raise ValidationError('知识库链接需要在飞书配置中启用知识库读取权限；使用用户身份时需重新授权')
            result=self._call(API+'/wiki/v2/spaces/get_node?'+urllib.parse.urlencode(dict(token=file_token)),token=token)
            node=result.get('data',{}).get('node',{});kind=node.get('obj_type');file_token=node.get('obj_token')
        if kind not in ('doc','docx','sheet','file','slides') or not file_token:raise ValidationError('该知识库节点类型暂不支持评论读取')
        path='/drive/v1/files/'+urllib.parse.quote(file_token,safe='')+'/comments';comments={}
        for whole in ('false','true'):
            for solved in ('false','true'):
                for comment in self._pages(path,dict(file_type=kind,is_whole=whole,is_solved=solved,page_size=100),token):
                    if not comment.get('comment_id'):raise ValidationError('飞书评论缺少编号，本次未同步')
                    comments[comment['comment_id']]=comment
        output=[]
        for comment in comments.values():
            replies=self._pages(path+'/'+urllib.parse.quote(comment['comment_id'],safe='')+'/replies',dict(file_type=kind,page_size=100),token)
            lines=[];readable=True
            for reply in replies:
                chunks=[]
                for element in reply.get('content',{}).get('elements',[]):
                    element_type=element.get('type');value=element.get(element_type,{})
                    if element_type=='text_run':chunks.append(value.get('text',''))
                    elif element_type=='docs_link':chunks.append(value.get('url',''))
                    elif element_type=='person':chunks.append('@'+value.get('user_id',''))
                    else:chunks.append('[附件或非文字内容，需打开飞书原文核对]');readable=False
                if not chunks:readable=False
                lines.append((reply.get('user_id','')+'：' if reply.get('user_id') else '')+(''.join(chunks) or '[空回复或内容不可读，请核对原文]'))
            output.append(dict(external_id=comment['comment_id'],text='\n'.join(lines) or '[未返回可读回复，请打开飞书核对]',quote=comment.get('quote',''),location='全文评论' if comment.get('is_whole') else '局部批注（具体位置请核对引用原文）',resolved=bool(comment.get('is_solved')),confirmed=readable and bool(lines),author=comment.get('user_id',''),raw=dict(comment=comment,replies=replies)))
        return output
