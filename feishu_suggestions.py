"""Manage a confirmed rewrite as two owned native Feishu blocks per manuscript and article."""
from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

from annotation_drafts import _article_markers, _source_fields
from domain import Conflict, ValidationError
from feishu import AnnotationRejected


def _digest(text):
    return sha256(text.encode()).hexdigest()


def _block_text(block):
    for value in block.values():
        if isinstance(value,dict) and isinstance(value.get('elements'),list):
            return ''.join(e.get('text_run',{}).get('content','') for e in value['elements'])
    return ''


def _owned_text(block, kind, parent):
    if not block or kind not in block or block.get('parent_id') != parent or block.get('children'):
        return None
    elements = block[kind].get('elements',[])
    for element in elements:
        run = element.get('text_run')
        if not run or not isinstance(run.get('content'),str) or any((run.get('text_element_style') or {}).values()):
            return None
    return ''.join(element['text_run']['content'] for element in elements)


def _article_end(document, blocks, article, hidden):
    children = blocks.get(document,{}).get('children')
    if not isinstance(children,list):
        raise Conflict('未取得飞书正文的段落顺序，请重新读取飞书稿。')
    seen = {document}
    markers, texts = [], []
    for index,child in enumerate(children):
        stack = [child]
        branch_started = False
        while stack:
            key = stack.pop()
            if key in hidden:
                continue
            if key in seen or key not in blocks:
                raise Conflict('飞书正文的段落顺序不完整，请重新读取飞书稿。')
            seen.add(key)
            block = blocks[key]
            text = _block_text(block)
            texts.append(text)
            for number,offset,_ in _article_markers(text):
                markers.append((number,index,not branch_started and not text[:offset].strip()))
            nested = block.get('children') or []
            if text.strip() or not nested:
                branch_started = True
            stack.extend(reversed(nested))
    if article is None:
        if markers or len(_source_fields('\n'.join(texts))['标题']) > 1:
            raise Conflict('当前飞书稿包含多篇内容，请明确要写入的篇目。')
        return len(children)
    matches = [i for i,m in enumerate(markers) if m[0] == article]
    if len(matches) != 1:
        raise Conflict('当前飞书稿中无法唯一确定这篇稿件的位置。')
    following = markers[matches[0]+1:]
    if not following:
        return len(children)
    _,index,at_start = following[0]
    if not at_start:
        raise Conflict('本篇与下一篇共用飞书内容块，无法在两篇之间添加建议稿。')
    return index


def registered_sections(store, document):
    with store.db() as c:
        return [dict(r) for r in c.execute('SELECT * FROM feishu_suggestion_sections WHERE document_id=?',(document,))]


def original_blocks(blocks, sections):
    excluded = {s[k] for s in sections for k in ('heading_id','body_id') if s[k]}
    if not excluded:
        return blocks
    by_id = {b['block_id']:b for b in blocks}
    stack = list(excluded)
    while stack:
        child = stack.pop()
        for key in by_id.get(child,{}).get('children') or []:
            if key not in excluded:
                excluded.add(key)
                stack.append(key)
    return [dict(b,children=[key for key in b.get('children',[]) if key not in excluded])
            if b.get('children') else b for b in blocks if b['block_id'] not in excluded]


def original_text(body, sections, blocks):
    # Only remove the entire exact marked section from a refreshed frozen source.
    for s in sections:
        versions = [(s.get('heading'),s.get('body_text'))]
        if s['heading_id'] in blocks and s['body_id'] in blocks:
            versions.append((_block_text(blocks[s['heading_id']]),_block_text(blocks[s['body_id']])))
        for heading,text in versions:
            if not heading or not text:
                continue
            lines = body.splitlines()
            stored = text.splitlines()
            for i,line in enumerate(lines):
                if line.strip() == heading:
                    j = i+1
                    while j < len(lines) and not lines[j].strip():
                        j += 1
                    if lines[j:j+len(stored)] == stored:
                        del lines[i:j+len(stored)]
                        body = '\n'.join(lines)
                        break
    return body


def _finish(c, document, scope, op, pending, heading_id, body_id):
    return c.execute('''UPDATE feishu_suggestion_sections SET heading_id=?,body_id=?,heading=?,body_hash=?,body_text=?,
              run_id=?,run_order=?,pending=NULL WHERE document_id=? AND scope=? AND pending=?''',
              (heading_id,body_id,op['heading'],_digest(op['text']),op['text'],op['run_id'],op['order'],document,scope,pending)).rowcount


def _clear_pending(c, document, scope, pending):
    c.execute('DELETE FROM feishu_suggestion_sections WHERE document_id=? AND scope=? AND pending=? AND heading_id IS NULL',
              (document,scope,pending))
    c.execute('UPDATE feishu_suggestion_sections SET pending=NULL WHERE document_id=? AND scope=? AND pending=?',
              (document,scope,pending))


def _recover(store, document, record, blocks, revision):
    op = json.loads(record['pending'])
    siblings = blocks.get(document,{}).get('children') or []
    if revision == op['revision']:
        with store.db(True) as c:
            _clear_pending(c,document,record['scope'],record['pending'])
        return
    if op['mode'] == 'create':
        left,right = op['left'],op['right']
        if (left and left not in siblings) or (right and right not in siblings):
            return
        begin = siblings.index(left)+1 if left else 0
        end = siblings.index(right) if right else len(siblings)
        if end-begin != 2:
            return
        h,b = siblings[begin:end]
    else:
        h,b = record['heading_id'],record['body_id']
        if h not in siblings or siblings[siblings.index(h)+1:siblings.index(h)+2] != [b]:
            return
    if _owned_text(blocks.get(h),'heading3',document) != op['heading'] or _owned_text(blocks.get(b),'text',document) != op['text']:
        return
    with store.db(True) as c:
        _finish(c,document,record['scope'],op,record['pending'],h,b)


def _plan(document, blocks, sections, record, draft, script_id, order):
    if record and record['script_id'] != script_id:
        raise Conflict('本篇已有另一份稿件管理的建议稿，请从对应的稿件对话打开。')
    if record and record['pending']:
        raise Conflict('上次写入的结果暂时无法核实，请在飞书核对建议稿。')
    hidden = {s[k] for s in sections for k in ('heading_id','body_id') if s[k]}
    end = _article_end(document,blocks,draft['article'],hidden)
    siblings = blocks[document]['children']
    if not record:
        if any(b['block_id'] not in hidden and _block_text(b).strip() == draft['heading'] for b in blocks.values()):
            raise Conflict('飞书中已存在同名建议稿，但找不到对应的写入记录，请核对后再继续。')
        return 'create',end
    h,b = record['heading_id'],record['body_id']
    text = _owned_text(blocks.get(b),'text',document)
    if (siblings[end-2:end] != [h,b] or _owned_text(blocks.get(h),'heading3',document) != record['heading']
            or text is None or _digest(text) != record['body_hash']):
        raise Conflict('飞书建议稿已被编辑、移动或删除。已保留当前内容，请核对后再继续。')
    if order < record['run_order']:
        raise Conflict('这篇建议稿已写入更新的回复，请从最新回复继续修改。')
    if draft['heading'] != record['heading']:
        raise Conflict('建议稿标题与之前写入的记录不一致，请核对稿件范围。')
    return ('unchanged' if text == draft['text'] else 'update'),end


def suggestion(store, reader, document, revision, token, blocks, sections, draft, data, check_current, apply=False, *, previous=None):
    if not draft:
        if apply:
            raise ValidationError('这条回复没有可写回的完整建议稿。')
        return None
    script_id,run_id = data['script_id'],data['run_id']
    scope = 'document' if draft['article'] is None else f"article:{draft['article']}"
    if apply and (data.get('confirmed') is not True or type(data.get('revision_id')) is not int):
        raise ValidationError('请先预览完整建议稿，再确认写回。')
    record = next((s for s in sections if s['scope'] == scope),None)
    if record and record['script_id'] == script_id and record['pending']:
        _recover(store,document,record,blocks,revision)
        sections[:] = registered_sections(store,document)
        record = next((s for s in sections if s['scope'] == scope),None)
    with store.db() as c:
        order = c.execute('SELECT rowid FROM runs WHERE id=?',(run_id,)).fetchone()[0]
    view = dict(heading=draft['heading'],text=draft['text'])
    try:
        if previous:
            same_document = record and record['script_id'] == script_id and previous.get('article') == draft['article']
            matches_previous = same_document and record['body_text'] == previous.get('text') and record['heading'] == previous.get('heading')
            already_written = same_document and record['run_id'] == run_id and record['body_hash'] == _digest(draft['text'])
            if not matches_previous and not already_written:
                raise Conflict('上一版建议稿与当前飞书文档的写入记录不匹配，请核对稿件来源。')
        mode,index = _plan(document,blocks,sections,record,draft,script_id,order)
    except Conflict as exc:
        if apply:
            raise
        return dict(view,mode='blocked',reason=str(exc))
    plan_id = _digest(json.dumps([document,scope,revision,script_id,run_id,mode,index,view],sort_keys=True,ensure_ascii=False))
    if not apply:
        if 'edited_suggestion_text' in data:
            view['plan_id'] = plan_id
        return dict(view,mode=mode)
    if 'edited_suggestion_text' in data and data.get('plan_id') != plan_id and mode!='unchanged':
        raise Conflict('建议稿文字或飞书版本已变化，请重新预览。')
    if mode == 'unchanged':
        if order > record['run_order']:
            if data['revision_id'] != revision:
                raise Conflict('飞书稿件已更新，请重新预览建议稿。')
            with store.db(True) as c:
                check_current(c)
                updated = c.execute('''UPDATE feishu_suggestion_sections SET run_id=?,run_order=? WHERE document_id=?
                      AND scope=? AND script_id=? AND run_id=? AND pending IS NULL''',
                      (run_id,order,document,scope,script_id,record['run_id']))
                if updated.rowcount != 1:
                    raise Conflict('建议稿写入记录已变化，请重新预览。')
        return dict(written=0,already=1)
    if data['revision_id'] != revision:
        raise Conflict('飞书稿件版本已变化，请重新预览整篇建议稿。')
    children = blocks[document]['children']
    op = dict(view,mode=mode,run_id=run_id,order=order,revision=revision,
              left=children[index-1] if index else None,right=children[index] if index < len(children) else None)
    client_token = str(uuid5(NAMESPACE_URL,json.dumps([document,scope,script_id,op],sort_keys=True)))
    op['attempt'] = uuid4().hex
    pending = json.dumps(op,ensure_ascii=False)
    with store.db(True) as c:
        check_current(c)
        if mode == 'create':
            change = c.execute('''INSERT OR IGNORE INTO feishu_suggestion_sections
                    (document_id,scope,script_id,pending) VALUES (?,?,?,?)''',(document,scope,script_id,pending))
        else:
            change = c.execute('''UPDATE feishu_suggestion_sections SET pending=? WHERE document_id=? AND scope=?
                    AND script_id=? AND run_id=? AND pending IS NULL''',(pending,document,scope,script_id,record['run_id']))
        if change.rowcount != 1:
            raise Conflict('建议稿写入记录已变化，请重新预览。')
    try:
        with store.db(True) as c:
            check_current(c)
            if not c.execute('SELECT 1 FROM feishu_suggestion_sections WHERE document_id=? AND scope=? AND pending=?',
                             (document,scope,pending)).fetchone():
                raise Conflict('另一项预览或写入已更新建议稿，请重新预览。')
            paragraphs = draft['text'].split('\n')
            if mode == 'create':
                next_revision,ids = reader.create_suggestion_blocks(document,revision,client_token,document,index,
                                                                    draft['heading'],paragraphs,token)
                if len(ids) != 2 or len(set(ids)) != 2 or any(not isinstance(k,str) or not k or k in blocks for k in ids):
                    raise Conflict('未收到完整的建议稿段落回执，请重新预览。')
                h,b = ids
            else:
                h,b = record['heading_id'],record['body_id']
                next_revision = reader.update_suggestion_body(document,revision,client_token,b,paragraphs,token)
            if type(next_revision) is not int or next_revision <= revision:
                raise Conflict('未收到飞书的新版本回执，请重新预览。')
            if not _finish(c,document,scope,op,pending,h,b):
                raise Conflict('建议稿回执发生变化，请重新预览。')
    except AnnotationRejected:
        with store.db(True) as c:
            _clear_pending(c,document,scope,pending)
        raise
    return dict(written=1,already=0)
