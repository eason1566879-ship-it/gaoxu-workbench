"""Loopback-only application server. Run with Python 3.12 or newer."""
import argparse
import csv
import base64
import difflib
import io
import html
import json
import mimetypes
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import urllib.parse
import webbrowser
import zipfile
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from core import Store, ValidationError, Conflict, now, required
from domain import ScriptCreationConflict, ProjectConflict, ModelConnectionConflict
from domain import EditConflict, ReviewItemConflict
from agent import Agent, Settings, Provider
from content import package_text
from media import capabilities
from feishu import Feishu
from delivery_routes import post as delivery_post
from feedback_ai import extract_text
from script_intake import import_script
from manuscript_fields import prepare_import_package
from runtime_recovery import public_runtime, prepare_recovery, finish_recovery, require_idle
from workspace_restore import WorkspaceRestore
from review_routes import post as review_post, get as review_get, read_feishu

ROOT = Path(__file__).resolve().parent


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def internal_error(self, error):
        reference = secrets.token_hex(5)
        code = getattr(error, 'sqlite_errorname', None)
        categories = {'state', 'scripts', 'export', 'feedback', 'review', 'learning', 'runtime', 'run-progress',
                      'projects', 'media', 'assets', 'runs', 'settings', 'feishu', 'import', 'intake', 'versions'}
        path = urllib.parse.urlsplit(self.path).path.split('/')
        category = path[2] if len(path) > 2 and path[1] == 'api' and path[2] in categories else 'other'
        print(json.dumps(dict(time=now(), reference=reference, method=self.command, operation=category,
                              error=type(error).__name__, sqlite=code)), file=sys.stderr, flush=True)
        message = '请检查工作区和 Windows 临时目录的可用空间及读写权限。' if code in (
            'SQLITE_CANTOPEN', 'SQLITE_FULL', 'SQLITE_READONLY') else ''
        self.send({'error': f'操作未完成。{message} 诊断编号 {reference}。桌面版日志位于 '
                            r'%LOCALAPPDATA%\Gaoxu\CreatorWorkbench\logs\workbench-startup.log'}, 500)

    def send(self, data, status=200, mime='application/json; charset=utf-8', filename=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.response_headers(status, mime, len(data), filename)
        self.wfile.write(data)

    def response_headers(self, status, mime, length, filename=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'")
        if filename:
            self.send_header('Content-Disposition', f"attachment; filename*=UTF-8''{urllib.parse.quote(filename)}")
        self.end_headers()

    def allowed(self, write=False):
        port = self.server.server_port
        hosts = (f'127.0.0.1:{port}', f'localhost:{port}')
        # Following an external link is a legitimate top-level navigation.
        # Only the static app shell gets this exception, never data or writes.
        shell_navigation = (not write and self.command == 'GET'
                            and urllib.parse.urlsplit(self.path).path in ('/', '/index.html')
                            and self.headers.get('Sec-Fetch-Mode') == 'navigate'
                            and self.headers.get('Sec-Fetch-Dest') == 'document')
        if self.headers.get('Host') not in hosts or (self.headers.get('Sec-Fetch-Site') == 'cross-site' and not shell_navigation):
            self.send({'error':'仅允许本机工作台访问'}, 403)
            return False
        origin = self.headers.get('Origin')
        if origin and origin not in tuple('http://'+h for h in hosts):
            self.send({'error':'来源不受信任'}, 403)
            return False
        if write and not secrets.compare_digest(self.headers.get('X-Workbench-Token', ''), self.server.token):
            self.send({'error':'页面连接已过期，请刷新后再操作'}, 403)
            return False
        return True

    def do_GET(self):
        parsed=urllib.parse.urlsplit(self.path)
        if parsed.path=='/api/feishu/callback':
            if self.headers.get('Host')!=f'127.0.0.1:{self.server.server_port}':self.send({'error':'回调地址不正确'},403);return
            q=urllib.parse.parse_qs(parsed.query)
            try:
                self.server.feishu.callback(q.get('state',[''])[0],q.get('code',[''])[0]);message='飞书用户授权已保存。返回工作台，选择一个文档同步以验证访问权限。'
            except ValidationError as e:message=str(e)
            self.send(('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>飞书连接</title><p>'+html.escape(message)+'</p><a href="/\u0023settings">返回工作台</a></html>').encode(),mime='text/html; charset=utf-8');return
        if not self.allowed():
            return
        try:
            path = urllib.parse.urlsplit(self.path).path
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            store = self.server.store
            if path == '/api/state':
                self.send(dict(store.state(), token=self.server.token, settings=self.server.settings.public(), feishu=self.server.feishu.public(), data_path=str(store.path.parent),capabilities=capabilities(),runtime=public_runtime()))
            elif path == '/api/runtime':
                self.send(dict(token=self.server.token, data_path=str(store.path.parent), runtime=public_runtime(),
                               feishu=self.server.feishu.public()))
            elif path == '/api/project/brief-file':
                from project_brief import BRIEF_TYPES, CHUNK_BYTES
                with store.db() as c:
                    row = c.execute('SELECT rowid,name,length(content) size FROM project_brief_files WHERE project_id=? AND id=?',
                                    (query.get('project',[''])[0],query.get('id',[''])[0])).fetchone()
                    if row is None:
                        raise ValidationError('找不到该项目的 Brief 文件')
                    with c.blobopen('project_brief_files', 'content', row['rowid'], readonly=True) as blob:
                        self.response_headers(200, BRIEF_TYPES[Path(row['name']).suffix.lower()], row['size'], row['name'])
                        shutil.copyfileobj(blob, self.wfile, CHUNK_BYTES)
            elif path == '/api/workspace/status':
                self.send(self.server.workspace_restore.status())
            elif path == '/api/run-progress':
                ids = query.get('id', [])
                if not 1 <= len(ids) <= 64:
                    raise ValidationError('每次查询 1 至 64 个任务')
                with store.db() as db:
                    marks = ','.join('?' for _ in ids)
                    result = [dict(row) for row in db.execute(
                        f'SELECT id,script_id,status,stage,error,finished_at FROM runs WHERE id IN ({marks})', ids)]
                    store.attach_run_activity(db, result)
                    self.send(result)
            elif path.startswith('/api/review/'):
                review_get(self, path, query)
            elif path=='/api/project/memories':
                self.send(dict(memories=store.project_memories(query.get('project',[''])[0],query.get('include_disabled')==['1'])))
            elif path=='/api/learning':
                self.send(store.learning_state(query.get('script',[''])[0]))
            elif path.startswith('/api/memories/'):
                self.send(store.memory(path.split('/')[-1],query.get('script',[None])[0]))
            elif path.startswith('/api/feedback/evidence/'):
                evidence,blob=store.evidence(path.split('/')[-1])
                if query.get('preview',[''])[0]=='1' and evidence['mime'].startswith('image/'):
                    from media import image_preview
                    blob,_=image_preview(blob);self.send(blob,mime='image/jpeg')
                else:self.send(blob,mime='application/octet-stream',filename=evidence['name'])
            elif path=='/api/cases':
                self.send(store.cases(query.get('project',[''])[0] or None))
            elif path.startswith('/api/cases/'):
                self.send(store.case(path.split('/')[-1]))
            elif path=='/api/matches':
                snap=store.snapshot(query.get('script',[''])[0])
                self.send(snap['retrieval'])
            elif path.startswith('/api/assets/'):
                asset,data=store.asset(path.split('/')[-1],query.get('preview',[''])[0]=='1')
                mime='image/jpeg' if query.get('preview',[''])[0]=='1' and asset['kind'] in ('cover','image','video_frame','chat_image') else asset['mime']
                self.send(data,mime=mime)
            elif path.startswith('/api/scripts/'):
                self.send(store.script(path.split('/')[-1],compact=True,all_messages=query.get('history')==['all']))
            elif path.startswith('/api/runs/'):
                self.send(store.run(path.split('/')[-1]))
            elif path == '/api/diff':
                script = store.script(query.get('script', [''])[0],compact=True)
                left = next((v for v in script['versions'] if v['id'] == query.get('left',[''])[0]), None)
                right = next((v for v in script['versions'] if v['id'] == query.get('right',[''])[0]), None)
                if not left or not right:
                    raise ValidationError('请选择同一脚本的两个版本')
                diff = list(difflib.ndiff(package_text(left['package']).splitlines(), package_text(right['package']).splitlines()))
                if left['package']['asset_ids']!=right['package']['asset_ids']:diff+=['- 素材：'+','.join(left['package']['asset_ids']),'+ 素材：'+','.join(right['package']['asset_ids'])]
                self.send({'lines':[dict(type=line[:1], text=line[2:]) for line in diff if not line.startswith('? ')]})
            elif path == '/api/export':
                if parsed.query:
                    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                    if (set(query) not in ({'script'}, {'project'}) or
                            any(len(values) != 1 or not values[0].strip() for values in query.values())):
                        raise ValidationError('请选择一份稿件或一个项目导出。')
                if 'script' in query:
                    data = store.script(query['script'][0])
                    self.send(data, filename=data['title']+'.json')
                elif 'project' in query:
                    state = store.state()
                    project_id = query['project'][0]
                    project = next((p for p in state['projects'] if p['id'] == project_id), None)
                    if not project:
                        raise ValidationError('项目不存在')
                    data = dict(project=project, content_forms=[f for f in state['content_forms'] if f['project_id']==project_id], creators=[c for c in state['creators'] if c['project_id']==project_id],
                                scripts=[store.script(s['id']) for s in state['scripts'] if s['project_id']==project_id],
                                skills=[s for s in state['skills'] if s['project_id'] in (None,project_id)],cases=store.cases(project_id),style_references=store.style_references(project_id))
                    self.send(data, filename=project['name']+'.json')
                else:
                    self.send_workspace_backup()
            else:
                files = {'/':'index.html', '/index.html':'index.html', '/static/style.css':'style.css', '/static/app.js':'app.js','/static/media-client.js':'media-client.js', '/favicon.ico':'favicon.svg', '/static/favicon.svg':'favicon.svg'}
                files['/static/note-ui.js']='note-ui.js'
                files['/static/manuscript-fields.js']='manuscript-fields.js'
                files['/static/delivery-ui.js']='delivery-ui.js'
                files['/static/delivery.css']='delivery.css'
                files['/static/review-ui.js']='review-ui.js'
                files['/static/review-drafts.js']='review-drafts.js'
                files['/static/review-workflow.js']='review-workflow.js'
                files['/static/review-handoff.js']='review-handoff.js'
                files['/static/content-forms-ui.js']='content-forms-ui.js'
                files['/static/script-lifecycle-ui.js']='script-lifecycle-ui.js'
                files['/static/workspace-maintenance.js']='workspace-maintenance.js'
                files['/static/model-controls-ui.js']='model-controls-ui.js'
                files['/static/style-references-ui.js']='style-references-ui.js'
                files['/static/style-references.css']='style-references.css'
                for stylesheet in ('studio.css', 'desk-studio.css', 'chat-studio.css', 'tools-studio.css'):
                    files['/static/' + stylesheet] = stylesheet
                files['/static/handoff.css']='handoff.css'
                files['/static/feishu-connect.js']='feishu-connect.js'
                files['/static/learning-ui.js']='learning-ui.js'
                files['/static/feishu-annotations.js']='feishu-annotations.js'
                files['/static/skills-ui.js']='skills-ui.js'
                files['/static/skills.css']='skills.css'
                files['/static/review.css']='review.css'
                name = files.get(path)
                target = ROOT/'static'/name if name else None
                if target and target.is_file():
                    mime = mimetypes.guess_type(str(target))[0] or 'application/octet-stream'
                    self.send(target.read_bytes(), mime=mime+'; charset=utf-8')
                else:
                    self.send({'error':'未找到页面'}, 404)
        except ValidationError as e:
            self.send({'error':str(e)}, 400)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as error:
            self.internal_error(error)

    def send_workspace_backup(self):
        with self.server.recovery_lock:
            if self.server.recovering:
                self.send({'error':'工作台正在安全退出，请重新启动后备份。'},409)
                return
            self.server.active_backups += 1
        try:
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp)/'workbench.sqlite3'
                self.server.store.backup(target)
                with target.open('rb') as backup:
                    self.response_headers(200,'application/octet-stream',target.stat().st_size,'workbench-backup.sqlite3')
                    shutil.copyfileobj(backup,self.wfile,length=128 * 1024)
                    self.wfile.flush()
        finally:
            with self.server.recovery_lock:
                self.server.active_backups -= 1

    def do_POST(self):
        if not self.allowed(True):
            return
        path = urllib.parse.urlsplit(self.path).path
        with self.server.recovery_lock:
            if self.server.recovering:
                self.send({'error':'工作台正在安全退出，请重新启动后操作。'}, 409)
                return
            if path in ('/api/runtime/recover','/api/workspace/restore','/api/workspace/stop'):
                if self.server.active_backups:
                    self.send({'error':'整库备份正在下载，请等下载完成后再退出或恢复。'},409)
                    return
                if self.server.active_posts:
                    self.send({'error':'仍有操作正在进行，请等待完成后重试。'}, 409)
                    return
                self._post()
                return
            self.server.active_posts += 1
        try:
            self._post()
        finally:
            with self.server.recovery_lock:
                self.server.active_posts -= 1

    def read_body(self, length):
        try:
            body = self.rfile.read(length)
            if len(body) == length:
                return body
            parts = bytearray(body)
            while len(parts) < length and body:
                body = self.rfile.read(length - len(parts))
                parts.extend(body)
            if len(parts) == length:
                return bytes(parts)
        except OSError as error:
            raise ValidationError('传输中断，本次内容未保存，请重新提交。') from error
        raise ValidationError('内容未接收完整，本次未保存，请重新提交原内容。')

    def _post(self):
        try:
            length = int(self.headers.get('Content-Length', 0))
            parsed=urllib.parse.urlsplit(self.path)
            if (parsed.path in ('/api/projects','/api/project/update')
                    and self.headers.get('Content-Type','').split(';',1)[0] == 'application/octet-stream'):
                from project_brief import receive_brief
                metadata_length = int(self.headers.get('X-Workbench-Metadata-Length', 0))
                if not 0 < metadata_length < length or metadata_length > 8_000_000:
                    raise ValidationError('Brief 上传信息不完整，请重新选择文件。')
                data = json.loads(self.read_body(metadata_length))
                if not isinstance(data, dict) or 'brief_pdf' in data or data.get('remove_brief_file'):
                    raise ValidationError('Brief 上传信息不正确，请重新选择文件。')
                with receive_brief(data.get('brief_file_name'), self.rfile, length-metadata_length) as upload:
                    with self.server.local_write_lock:
                        result = self.save_project(parsed.path, data, upload)
                self.send(result if result is not None else {'ok':True})
                return
            if parsed.path=='/api/workspace/preview':
                self.send(self.server.workspace_restore.preview_backup(self.rfile,length))
                return
            if parsed.path=='/api/feedback/evidence':
                if length<=0 or length>8_000_000:raise ValidationError('反馈文件最多 8 MB')
                query=urllib.parse.parse_qs(parsed.query);name=urllib.parse.unquote(self.headers.get('X-File-Name',''));suffix=Path(name).suffix.lower()
                types={'.txt':'text/plain','.md':'text/plain','.csv':'text/csv','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp'}
                if suffix not in types:raise ValidationError('支持截图 PNG/JPG/WebP 和 TXT/MD/CSV/DOCX/XLSX 文件')
                blob=self.read_body(length)
                if types[suffix].startswith('image/'):
                    from media import image_preview
                    image_preview(blob)
                with self.server.local_write_lock:
                    result=self.server.store.add_evidence(query.get('round',[''])[0],name,blob,types[suffix])
                self.send(result);return
            if parsed.path=='/api/media':
                if length<=0 or length>50_000_000:raise ValidationError('素材为空或超过 50 MB')
                query=urllib.parse.parse_qs(parsed.query)
                metadata=json.loads(urllib.parse.unquote(self.headers.get('X-Asset-Metadata','{}')))
                blob=self.read_body(length)
                with self.server.local_write_lock:
                    result=self.server.store.add_media(query.get('script',[''])[0],self.headers.get('X-Asset-Kind',''),urllib.parse.unquote(self.headers.get('X-File-Name','')),blob,metadata)
                self.send(result);return
            limit = 28_000_000 if parsed.path=='/api/import' else 8_000_000
            if parsed.path in ('/api/projects','/api/project/update'):
                limit = 68_000_000  # Compatibility for base64 JSON from already-open older clients.
            if length <= 0 or length > limit:
                raise ValidationError(f'请求为空或超过 {limit // 1_000_000} MB')
            if not self.headers.get('Content-Type','').startswith('application/json'):
                raise ValidationError('请求格式不正确')
            data = json.loads(self.read_body(length))
            if not isinstance(data, dict):
                raise ValidationError('请求必须是对象')
            # Keep related multi-step operations ordered without holding up
            # local edits while a model or Feishu is responding.
            remote = parsed.path.startswith('/api/feishu/') or parsed.path in {
                '/api/intake/feishu', '/api/review/refresh', '/api/review/prepare','/api/review/annotation-preview','/api/review/annotation-write',
                '/api/feedback/sync', '/api/feedback/organise', '/api/settings/test',
            }
            operation_lock = self.server.remote_request_lock if remote else self.server.local_write_lock
            if parsed.path == '/api/models/list':
                # Independent provider catalog reads can run alongside manuscript updates.
                operation_lock = self.server.model_list_slots
            with operation_lock:
                result = self.route_post(parsed.path, data)
            try:
                self.send(result if result is not None else {'ok':True})
            finally:
                if parsed.path in ('/api/runtime/recover','/api/workspace/restore','/api/workspace/stop') and self.server.recovering:
                    threading.Thread(target=finish_recovery, args=(self.server,)).start()
        except ScriptCreationConflict as e:
            self.send({'error':str(e), 'existing_script':e.existing_script}, 409)
        except ProjectConflict as e:
            self.send({'error':str(e), 'current_project':e.current, 'conflicting_fields':e.fields}, 409)
        except EditConflict as e:
            self.send({'error':str(e), 'current_fields':e.current, 'conflicting_fields':e.fields}, 409)
        except ModelConnectionConflict as e:
            self.send({'error':str(e), 'model_settings':e.settings}, 409)
        except ReviewItemConflict as e:
            self.send({'error':str(e), 'current_review_item':e.current}, 409)
        except Conflict as e:
            self.send({'error':str(e)}, 409)
        except (ValidationError, ValueError, KeyError, TypeError) as e:
            self.send({'error':str(e) if isinstance(e, ValidationError) else '数据格式不正确，请检查输入'}, 400)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as error:
            self.internal_error(error)

    def save_project(self, path, d, upload=None):
        store = self.server.store
        if path == '/api/projects':
            return store.create_project(d.get('name'), d.get('brief',''), request_id=d.get('request_id'),
                                        brief_file=upload)
        if not isinstance(d.get('base'), dict):
            raise Conflict('请重新打开项目设置后保存，以保留其他窗口的修改')
        return store.update_project(d['id'], d['name'], d.get('brief',''), base=d['base'],
                                    brief_file=upload, remove_brief_file=d.get('remove_brief_file') is True)

    def route_post(self, path, d):
        store = self.server.store
        if path == '/api/feishu/case-sheet':
            from case_sheets import sync_project_sheet
            return sync_project_sheet(store,self.server.feishu,d)
        if path == '/api/workspace/preview-rollback':
            return self.server.workspace_restore.preview_backup()
        if path == '/api/workspace/discard-preview':
            self.server.workspace_restore.discard_preview(d.get('preview_id'))
            return {'ok':True}
        if path == '/api/workspace/discard-legacy-preview':
            self.server.workspace_restore.discard_legacy(required(d.get('name'),'旧预览名称'))
            return {'ok':True}
        if path in ('/api/workspace/restore','/api/workspace/stop'):
            require_idle(self.server)
            if path.endswith('/restore'):
                self.server.workspace_restore.schedule(d.get('preview_id'))
            self.server.recovering = True
            return dict(stopping=True)
        if path == '/api/media/discard':
            ids = d.get('asset_ids')
            if not isinstance(ids, list) or len(ids)>256 or any(not isinstance(id_, str) for id_ in ids):
                raise ValidationError('待释放的素材编号无效')
            store.media_uploads.discard(required(d.get('script_id'),'稿件编号'), ids)
            return {'ok':True}
        if path=='/api/scripts/lifecycle':
            return store.set_script_lifecycle(d['script_id'],d['action'],d['base_version_id'],d['base_revision'],d.get('base_feedback') or [])
        if path=='/api/project/visibility':
            return store.set_project_visibility(d['id'],d['previous'],d['status'])
        if path=='/api/review/receipt':
            return review_post(self.server,path,d)
        if d.get('script_id'):
            with store.db() as c:store.ensure_script_writable(c,d['script_id'])
        if path == '/api/runtime/recover':return prepare_recovery(self.server, d)
        if path=='/api/memories/confirm':return store.confirm_candidate(d['candidate_id'],d)
        if path=='/api/memories/undo':return store.undo_explicit_memory(required(d.get('receipt_id'),'记忆回执'))
        if path=='/api/memories/dismiss':return store.dismiss_candidate(d['candidate_id'])
        if path=='/api/memories/update':return store.update_memory(d['id'],d)
        if path=='/api/learning/retry':
            config=self.server.settings.checked_runtime(d)
            if store.retry_learning_job(d['id']):self.server.agent.submit_learning(d['id'],config)
            return store.learning_job(d['id'])
        if path=='/api/learning/extract':
            config=self.server.settings.checked_runtime(d)
            job=store.create_learning_job(d['source_kind'],d['source_id'])
            if job['status']=='failed':store.retry_learning_job(job['id'])
            self.server.agent.submit_learning(job['id'],config)
            return store.learning_job(job['id'])
        if path == '/api/intake/feishu':
            return read_feishu(self.server,d)
        if path == '/api/intake/discard':
            store.previews.discard(required(d.get('token'), '预览编号', 100))
            return {'ok': True}
        if path in ('/api/review/chat', '/api/runs'):
            dialogue = path == '/api/review/chat'
            config=self.server.settings.checked_chat_runtime(d)
            model_override=({k:config[k] for k in ('base_url','model','vision_enabled','context_window')}
                            if d.get('model_override') is not None else None)
            if model_override is not None and 'provider_id' in d['model_override']:
                model_override['provider_id']=config['provider_id']
            run=store.create_run(d['script_id'],'review' if dialogue else d.get('mode','pipeline'),config['model'],d.get('skill_ids'),
                                 d.get('message' if dialogue else 'instruction',''),d.get('feedback_round_id'),dialogue=dialogue,
                                 base_version_id=required(d.get('base_version_id'),'稿件版本') if dialogue else d.get('base_version_id'),
                                 request_id=d.get('request_id'),full_review=dialogue and d.get('full_review') is True,model_override=model_override,
                                 chat_image_ids=d.get('chat_image_ids'), vision_enabled=config.get('vision_enabled',False),
                                 use_history=d.get('use_history',dialogue),use_project_memory=d.get('use_project_memory',True))
            if not run.get('replayed'):
                self.server.agent.submit(run['id'],config)
            return run
        if path.startswith('/api/review/'):return review_post(self.server,path,d)
        if path.startswith(('/api/feedback/','/api/feishu/')):return delivery_post(self.server,path,d)
        if path in ('/api/projects','/api/project/update'):
            if 'brief_pdf' in d:
                from project_brief import receive_brief
                legacy = d['brief_pdf']
                raw = base64.b64decode(legacy['data'], validate=True)
                with receive_brief(legacy['name'], io.BytesIO(raw), len(raw)) as upload:
                    return self.save_project(path, d, upload)
            return self.save_project(path, d)
        if path == '/api/content-forms':
            return store.create_content_form(d.get('project_id'), d.get('name'), d.get('brief',''))
        if path == '/api/content-form/update':
            if d.get('base') is None:
                raise Conflict('请重新打开内容形式，核对最新要求后保存')
            return store.update_content_form(d['id'], d.get('name'), d.get('brief',''), d['base'])
        if path == '/api/script/content-form':
            if not isinstance(d.get('base'),dict) or 'content_form_id' not in d['base']:
                raise ValidationError('请重新打开稿件归类窗口并核对原归属')
            return store.assign_content_form(d['script_id'], d.get('content_form_id'), d.get('base_version_id'), d['base'])
        if path == '/api/creators':
            return store.create_creator(d['project_id'], d['name'], d.get('platform',''), d.get('notes',''))
        if path == '/api/style-references':
            return store.save_style_reference(d.get('id'), d)
        if path == '/api/creator/update':
            if d.get('base') is None:
                raise Conflict('请重新打开达人档案，核对最新资料后保存')
            return store.update_creator(d['id'], d['name'], d.get('platform',''), d.get('notes',''), d['base'])
        if path == '/api/scripts':
            package = prepare_import_package(d.get('package'), d['title'])
            script = store.create_script(d['project_id'], d.get('creator_id'), d['title'], d['content'], package,
                                        d.get('intake'), d.get('content_form_id'), d.get('new_creator_name'), d.get('request_id'),
                                        new_content_form=d.get('new_content_form'))
            return script
        if path == '/api/versions':
            if 'package' in d:version=store.save_package(d['script_id'],d['package'],d['note'],d['base_version_id'])
            else:version=store.save_version(d['script_id'], d['content'], d['note'], d['base_version_id'])
            if d.get('extract_experience') is True and not d['note'].startswith('接入稿件：'):
                job=None
                try:
                    job=store.create_learning_job('version',version['id'])
                except ValidationError:pass
                except Exception:
                    version['learning_warning']='稿件已保存，但经验整理暂时无法启动。'
                if job:
                    try:self.server.agent.submit_learning(job['id'],self.server.settings.checked_runtime(d))
                    except Exception as error:
                        version['learning_warning']='稿件已保存；'+(str(error) if isinstance(error, ModelConnectionConflict) else '经验整理暂未启动，请检查模型连接后重试。')
                        try:store.finish_learning_job(job['id'],error=version['learning_warning'])
                        except Exception:pass
            return version
        if path=='/api/cases':
            if d.get('id') and not d.get('base_version_id'):raise ValidationError('请刷新案例后再编辑')
            return store.save_case(d.get('id'),d)
        if path=='/api/cases/import':
            text=required(d.get('text'),'导入记录',1000000)
            if d.get('format')=='json':
                records=json.loads(text)
                if isinstance(records,dict):records=records.get('cases',[])
            else:records=list(csv.DictReader(io.StringIO(text.lstrip('\ufeff'))))
            if not isinstance(records,list) or not records or len(records)>100:raise ValidationError('每次支持 1–100 条案例，请使用 JSON 数组或有表头的 CSV')
            mapping={'标题':'title','问题原文':'original','退回原因':'reason','通过改法':'revised','来源':'source','位置':'location','触发短语':'trigger_terms','证据说明':'evidence'}
            sources={'平台':'platform','品牌':'brand','内部':'internal','未知':'unknown'}
            locations={'标题':'publish_title','正文':'body','封面':'cover_text','图片':'image','标签':'tags','口播':'transcript','字幕':'subtitles','视频画面':'video_frame'}
            known={(x['title'],x['original'],x['reason']) for x in store.cases(d['project_id'])}
            saved=[];errors=[];skipped=0
            for index,record in enumerate(records,1):
                try:
                    if not isinstance(record,dict):raise ValidationError('该行不是对象')
                    item={mapping.get(k,k):v for k,v in record.items()}
                    item.update(project_id=d['project_id'],confirmed=bool(d.get('confirmed',False)),enabled=True,pinned=False)
                    item['source']=sources.get(item.get('source'),item.get('source','unknown'))
                    item['location']=locations.get(item.get('location'),item.get('location','body'))
                    key=tuple(required(item.get(k),label,limit) for k,label,limit in [('title','案例标题',150),('original','问题原文',6000),('reason','退回原因',3000)])
                    if key in known:skipped+=1;continue
                    saved.append(store.save_case(None,item));known.add(key)
                except (ValidationError,TypeError,ValueError) as e:errors.append(dict(row=index,error=str(e) if isinstance(e,ValidationError) else '该行字段格式不正确'))
            return dict(imported=len(saved),skipped=skipped,errors=errors)
        if path == '/api/restore':
            return store.restore(d['script_id'], d['version_id'], d['base_version_id'])
        if path == '/api/status':
            return store.set_status(d['script_id'], d['status'], d['base_version_id'])
        if path == '/api/skills':
            if d.get('id') and (not d.get('base_version_id') or d.get('base_revision') is None):raise ValidationError('请刷新 Skill 后再编辑')
            return store.save_skill(d.get('id'), d['name'], d['content'], d.get('project_id') or None, d.get('enabled',True),d.get('base_version_id'),d.get('base_revision'))
        if path == '/api/skills/state':
            if d.get('base_revision') is None:raise ValidationError('请刷新 Skill 后再操作')
            return store.set_skill_state(d['id'],d['action'],required(d.get('base_version_id'),'Skill 版本'),d['base_revision'])
        if path == '/api/skills/favorite':
            return store.set_skill_favorite(d['id'],d.get('favorite'))
        if path == '/api/skills/selection':
            return store.save_script_skill_ids(d['script_id'], d.get('skill_ids'))
        if path == '/api/settings':
            with self.server.settings.lock:
                self.server.settings.require_revision(d)
                return self.server.settings.save(d)
        if path == '/api/models/list':
            from model_controls import available_models
            return available_models(self.server.settings,d)
        if path == '/api/models/remove-provider':
            return self.server.settings.remove(d)
        if path == '/api/models/remove-option':
            from model_controls import remove_model_option
            return remove_model_option(self.server.settings,d)
        if path == '/api/models/select':
            from model_controls import select_model
            with self.server.settings.lock:
                self.server.settings.require_revision(d)
                return select_model(self.server.settings,d)
        if path == '/api/settings/test':
            result = Provider(self.server.settings.checked_runtime(d,target_provider=True)).complete('请用简体中文简短回复。', '请回复：连接成功。')
            return {'message':result[:300]}
        if path == '/api/import':
            try:
                blob = base64.b64decode(d.get('data',''), validate=True)
                if len(blob) > 20_000_000:
                    raise ValidationError('文件最多支持 20 MB')
                result=import_script(d.get('name',''),blob,d.get('include_hidden'),d.get('include_axes'))
                if d.get('text_only') is True:
                    return result
                return store.previews.stage(result, d, ('file_id', result['source']['name'], blob))
            except (ValueError, KeyError, zipfile.BadZipFile, ET.ParseError, UnicodeError):
                raise ValidationError('无法读取文件，请使用有效的 TXT、MD、CSV、DOCX 或 XLSX 文件') from None
        raise ValidationError('不支持的操作')


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    # A hard refresh opens parallel connections for the deferred scripts and CSS.
    request_queue_size = socket.SOMAXCONN

    def server_close(self):
        super().server_close()
        if hasattr(self, 'store'):
            self.store.media_uploads.discard()
        if hasattr(self, 'workspace_restore'):
            self.workspace_restore.close()

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(port=8847, data_dir=None, seed=True):
    data_dir = Path(data_dir or ROOT/'data')
    database = data_dir / 'workbench.sqlite3'
    if database.exists():
        from workspace_setup import validate_workspace_file
        validate_workspace_file(database)
    server = Server(('127.0.0.1', port), Handler)
    try:
        server.workspace_restore = WorkspaceRestore(database)
        server.workspace_restore.apply_pending()
        server.store = Store(database, seed=seed)
    except BaseException:
        server.server_close()
        raise
    server.settings = Settings(data_dir/'settings.json')
    from feishu_cli import FeishuConnection
    server.feishu = FeishuConnection(data_dir/'feishu.json',server.server_port)
    server.agent = Agent(server.store)
    server.token = secrets.token_urlsafe(32)
    server.recovery_lock = threading.RLock()
    server.local_write_lock = threading.Lock()
    server.remote_request_lock = threading.Lock()
    server.model_list_slots = threading.BoundedSemaphore(3)
    server.active_posts = 0
    server.active_backups = 0
    server.recovering = False
    server.store.recover_runs()
    server.store.recover_learning_jobs()
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8847)
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--empty', action='store_true', help='Start a new workspace without example projects')
    args = parser.parse_args()
    server = make_server(args.port, args.data_dir, seed=not args.empty)
    url = f'http://127.0.0.1:{server.server_port}'
    print(f'Creator Workbench ready: {url}', flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.agent.pool.shutdown(wait=True)


if __name__ == '__main__':
    main()
