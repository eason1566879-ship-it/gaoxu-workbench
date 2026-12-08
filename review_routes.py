"""HTTP orchestration for read-only manuscript review. No remote mutation calls."""
import io
import json
from urllib.parse import parse_qs, urlsplit
import zipfile

from domain import Conflict, ValidationError, required
from delivery import document_link
from document_images import embedded_images


def read_feishu(server, d, retain_read=False):
    identity = d.get('identity', 'user')
    try:
        observed = dict(include_comment_blocks=True)
        if d.get('script_id'):
            from feishu_revision_service import confirmed_revision_blocks
            receipts = confirmed_revision_blocks(server.store, d['script_id'])
            if receipts:
                observed['revision_receipts'] = receipts
        result = server.feishu.read_script(d.get('url'), identity, d.get('sheet_id', ''), d.get('range', ''), **observed)
    except ValidationError as error:
        if retain_read:
            source = dict(kind='feishu', url=document_link(d.get('url'))[0])
            server.store.record_review_read_failure(d['script_id'], d['base_version_id'], source, identity, error)
        raise
    if result.get('choices'):
        return result
    url, kind, token = document_link(d.get('url'))
    result = dict(result, source=dict(result['source']))
    comment_blocks = result.pop('comment_blocks', None)
    images = result.pop('images', [])
    attachment = None
    if images:
        from feishu_images import bundle_images
        blob, metadata = bundle_images(images)
        attachment = ('image_file_id', '飞书配图.zip', blob)
        result['source'].update(metadata)
    if 'image_total' in result:
        result['source']['image_status'] = 'partial' if result.get('image_errors') else 'complete'
        result['source']['image_total'] = str(result['image_total']) if result['image_total'] is not None else ''
        if result.get('image_missing'):
            result['source']['image_missing'] = result['image_missing']
    try:
        result['comments'] = server.feishu.comments(dict(identity=identity, file_type=kind, file_token=token))
        if comment_blocks is not None:
            from feishu_comment_locations import attach_comment_locations
            result['content'] = result['content'].strip()
            attach_comment_locations(result['content'], comment_blocks, result['comments'])
        result['comments_error'] = ''
    except Exception as error:
        result['comments'] = None
        result['comments_error'] = str(error) if isinstance(error, ValidationError) else '评论暂未读到；正文已读取。请检查评论只读权限后重试。'
    result['coverage'] = dict(text=True, images=result.get('image_total') is not None and not result.get('image_errors'),
        image_count=len(images), image_total=result.get('image_total'), image_errors=result.get('image_errors', []),
        image_auth_required=bool(result.get('image_auth_required')),
        comments='unavailable' if result['comments_error'] else 'read', comment_count=len(result['comments'] or []))
    staged = server.store.previews.stage(result, d, attachment)
    if retain_read:
        try:
            read = server.store.capture_review_read(d['script_id'], dict(body=staged['content'], sheets=staged.get('sheets', []), source=staged['source']),
                d['base_version_id'], staged.get('comments'), staged.get('comments_error', ''), identity)
        finally:
            server.store.previews.discard(staged['source']['preview_token'])
        return dict(result, read_id=read['id'])
    return staged


def post(server, path, d):
    store = server.store
    if path == '/api/review/find-link':
        url = document_link(d.get('url'))[0].rstrip('/')
        sheet = parse_qs(urlsplit(d['url']).query).get('sheet', [''])[0]
        project = d.get('project_id') or None
        with store.db() as c:
            candidates = c.execute("""SELECT s.id,s.title,s.current_version_id,s.project_id,
                json_extract(v.payload,'$.source') source
                FROM scripts s LEFT JOIN version_packages v ON v.version_id=s.current_version_id
                WHERE (? IS NULL OR s.project_id=?) AND (
                    rtrim(json_extract(v.payload,'$.source.url'),'/')=? OR EXISTS (
                    SELECT 1 FROM review_reads r WHERE r.script_id=s.id AND
                    rtrim(json_extract(r.source,'$.url'),'/')=?)) ORDER BY s.updated_at DESC""",
                (project, project, url, url))
            matches = []
            for row in candidates:
                read = store.current_source_read(c, row)
                raw = store.one(c, 'review_reads', read['id'])['source'] if read else row['source']
                source = json.loads(raw or '{}') or {}
                if (source.get('kind') == 'feishu' and source.get('url','').rstrip('/') == url
                        and (not sheet or sheet == source.get('sheet_id'))):
                    matches.append(dict(id=row['id'], title=row['title'], project_id=row['project_id']))
        return dict(matches=matches)
    if path == '/api/review/receipt':
        request_id = required(d.get('request_id'), '审稿请求编号', 100)
        script_id = required(d.get('script_id'), '稿件编号', 100)
        with store.db() as c:
            receipt = c.execute('''SELECT r.id FROM review_submissions s JOIN runs r ON r.id=s.run_id
                WHERE s.request_id=? AND r.script_id=?''', (request_id, script_id)).fetchone()
        return {'run_id': receipt['id'] if receipt else None}
    if path == '/api/review/stop':
        return server.agent.stop(required(d.get('script_id'), '稿件编号', 100),
                                 required(d.get('run_id'), '审稿任务编号', 100))
    if path in ('/api/review/annotation-preview','/api/review/annotation-write'):
        from feishu_annotations import annotations
        return annotations(server,d,apply=path.endswith('-write'))
    if path == '/api/review/capture':
        return store.capture_review_read(d['script_id'], d['package'], d['base_version_id'], d.get('comments'), d.get('comments_error', ''), d.get('identity', 'user'), adopt=d.get('adopt') is True)
    if path == '/api/review/adopt':
        return store.adopt_review_read(d['script_id'], d['read_id'], d['base_version_id'])
    if path == '/api/review/confirm':
        return store.confirm_review_opinion(d['script_id'], d['version_id'], d['run_id'], d.get('text',''), d.get('supersedes'), d.get('items'), d.get('base_decision_id'), creator_reply=d.get('creator_reply') is True)
    if path == '/api/review/prepare':
        from review_handoff import prepare_feedback
        return prepare_feedback(store,server.settings.checked_runtime(d),d['script_id'],d['run_id'],d['base_version_id'])
    if path == '/api/review/sent':
        return store.mark_review_sent(d['script_id'],d['opinion_id'],d['base_version_id'])
    if path == '/api/review/resolve':
        return store.resolve_review_item(d['script_id'],d['item_id'],d['base_version_id'],d['status'],d.get('note',''),
            d.get('base_item_revision_id'),d.get('base_decision_id'))
    if path == '/api/review/stage':
        return store.set_review_stage(d['script_id'], d['stage'], d['base_version_id'])
    if path == '/api/review/refresh':
        script = store.script(d['script_id'])
        if script['current_version_id'] != d['base_version_id']:
            raise Conflict('稿件已有新版本，请刷新后再读取')
        workflow = script['review_workflow']
        previous = next((r for r in workflow['reads'] if r['id'] == workflow['context']['source_read_id']), None)
        source = previous['source'] if previous else script['versions'][-1]['package'].get('source', {})
        if source.get('kind') != 'feishu':
            raise ValidationError('本稿来自本地文件，请上传新文件或接入飞书链接')
        args = dict(script_id=script['id'], base_version_id=d['base_version_id'], url=source['url'], identity=previous['identity'] if previous else 'user',
                    sheet_id=source.get('sheet_id', ''),
                    range=source.get('requested_range', source.get('range', '').split('!')[-1]))
        result = read_feishu(server, args, retain_read=True)
        if result.get('choices'):
            raise ValidationError('请选择工作表后重新接入飞书稿件')
        return store.apply_source_refresh(script['id'], result['read_id'], d['base_version_id'],
                                          previous['id'] if previous else None)
    raise ValidationError('不支持的审稿操作')


def get(handler, path, query):
    store = handler.server.store
    if path == '/api/review/read':
        handler.send(store.review_read(query.get('script', [''])[0], query.get('read', [''])[0]))
    elif path == '/api/review/writeback-record':
        handler.send(store.review_writeback(query.get('script', [''])[0], query.get('receipt', [''])[0]))
    elif path == '/api/review/manuscript-revision':
        from manuscript_revision import manuscript_revision
        handler.send(manuscript_revision(store, query.get('script', [''])[0]))
    elif path == '/api/review/export':
        with store.db() as c:
            opinion = store.one(c, 'review_opinions', query.get('opinion', [''])[0])
            script = store.one(c, 'scripts', opinion['script_id'])
            version = store.one(c, 'versions', opinion['version_id'])
        text = f"# {script['title']} · 已确认审稿意见\n\n稿件 V{version['number']} · 意见第 {opinion['revision']} 版\n\n{opinion['text']}\n"
        if query.get('format',[''])[0]=='docx':
            from review_handoff import opinion_docx
            handler.send(opinion_docx(script['title'],version['number'],opinion['text']), mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document',filename=script['title']+'-反馈.docx')
            return
        handler.send(text.encode('utf-8'), mime='text/markdown; charset=utf-8', filename=script['title']+'-确认意见.md')
    elif path.startswith('/api/review/file/'):
        with store.db() as c:
            item = store.one(c, 'review_files', path.split('/')[-1])
        if 'image' in query:
            try:
                images = embedded_images(item['content'])
                index = int(query['image'][0])
                if not 0 <= index < len(images):
                    raise ValueError()
                from media import image_preview
                preview, _ = image_preview(images[index][1])
                handler.send(preview, mime='image/jpeg')
            except (ValueError, IndexError, zipfile.BadZipFile):
                raise ValidationError('图片不存在或无法预览') from None
        else:
            handler.send(item['content'], mime='application/octet-stream', filename=item['name'])
    else:
        raise ValidationError('读取路径无效')
