"""Preview and commit the same, revision-bound batch of inline manuscript changes."""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

from domain import Conflict, ValidationError
from feishu import AnnotationRejected


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def _digest(text):
    return sha256(text.encode('utf-8')).hexdigest()


def _field(block):
    return next((k for k,v in (block or {}).items() if isinstance(v,dict) and isinstance(v.get('elements'),list)), None)


def _plain(elements):
    return ''.join(e.get('text_run', {}).get('content', '') for e in elements)


def _canonical(elements):
    """Feishu can split/merge runs and expand the implicit, unstyled defaults."""
    result = []
    for element in elements:
        if set(element) != {'text_run'}:
            result.append([_json(element), ''])
            continue
        run = dict(element['text_run'])
        text = run.pop('content', '')
        style = {k:v for k,v in (run.pop('text_element_style', {}) or {}).items() if v}
        key = _json([run,style])
        if result and result[-1][0] == key:
            result[-1][1] += text
        else:
            result.append([key,text])
    return result


def _same(a,b):
    return _canonical(a) == _canonical(b)


def _unmark_legacy(elements, marks):
    """Restore only literal old UI annotations with a matching receipt, red fill and exact note."""
    text = _plain(elements)
    if not all('text_run' in e for e in elements) or _digest(text) not in {m['expected_text_hash'] for m in marks}:
        return None
    spans = set()
    for m in marks:
        needle = m['quote']+'（'+m['note']+'）'
        start = text.find(needle)
        if start >= 0 and start == text.rfind(needle):
            spans.add((start,start+len(m['quote']),start+len(needle)))
    spans = sorted(spans)
    if not spans or any(a[2] > b[0] for a,b in zip(spans,spans[1:])):
        return None
    bounds = sorted({p for span in spans for p in span})
    result, pos = [], 0
    for element in elements:
        run = element['text_run']
        value = run['content']
        end = pos + len(value)
        cuts = [pos]+[p for p in bounds if pos < p < end]+[end]
        for left,right in zip(cuts,cuts[1:]):
            mark = next((s for s in spans if s[0] <= left < s[2]),None)
            style = run.get('text_element_style') or {}
            if mark and style.get('background_color') != 8:
                return None
            if mark and left >= mark[1]:
                if any(v for k,v in style.items() if k != 'background_color'):
                    return None
                continue
            part = deepcopy(element)
            part['text_run']['content'] = value[left-pos:right-pos]
            if mark:
                part['text_run']['text_element_style'].pop('background_color')
            result.append(part)
        pos = end
    return result


def _replace_snapshot_block(body, marked, original):
    # Raw content is a newline-delimited serialization of the imported blocks.
    # A repeated excerpt alone is insufficient to identify the captured block.
    full = '\n'+body+'\n'
    needle = '\n'+marked+'\n'
    if marked != original and full.count(needle) == 1:
        return full.replace(needle,'\n'+original+'\n',1)[1:-1]
    return body


def confirmed_revision_blocks(store, script_id):
    """Only use receipts for blocks this manuscript actually wrote to Feishu."""
    with store.db() as c:
        records = c.execute('''SELECT document_id,blocks_json FROM feishu_revision_writes
            WHERE script_id=? AND run_id IS NOT NULL AND pending IS NULL ORDER BY run_order''', (script_id,))
        by_document = {}
        for document, blocks in records:
            by_document.setdefault(document, {}).update(json.loads(blocks))
        return by_document


def _accepted_text(receipt):
    if 'accepted_text' in receipt:
        return receipt['accepted_text']
    # Receipts written before accepted_text was stored contain the exact styled
    # runs emitted by _render. Their original manuscript had no revision markup.
    parts = []
    for element in receipt['after']:
        run = element['text_run']
        style = run.get('text_element_style') or {}
        if style.get('strikethrough'):
            continue
        value = run['content']
        if style.get('text_color') == 1 and value.startswith('（') and value.endswith('）'):
            value = value[1:-1]
        parts.append(value)
    return ''.join(parts)


def clean_read_revisions(body, receipts, observed):
    result = body
    for key, receipt in receipts.items():
        marked = _plain(receipt['after'])
        if not marked or marked not in body:
            continue
        block = observed.get(key)
        if not block or block.get('parent_id') != receipt['parent']:
            continue
        elements = block.get(receipt['field'], {}).get('elements') or []
        if not _same(elements, receipt['after']):
            continue  # Human edits, including deliberately removed styles, take precedence.
        result = _replace_snapshot_block(result, marked, _accepted_text(receipt))
    return result


def _virtual_source(blocks, body, prior, marks, version_id):
    virtual = blocks.copy()
    restored, snapshot_texts = {}, {}
    for key in prior.keys() | marks.keys():
        block = blocks.get(key)
        field = _field(block)
        if not field:
            if key in prior:
                raise Conflict('之前修订的原文段落已被移除，请核对飞书原稿。')
            continue
        elements = block[field]['elements']
        if key in prior:
            state = prior[key]
            if (field != state['field'] or block.get('parent_id') != state['parent']
                    or not _same(elements,state['after'])):
                raise Conflict('之前修订的段落已在飞书中改动，请核对原稿后再写回。')
            original = state['base']
        else:
            original = _unmark_legacy(elements,marks[key])
            if original is None:
                continue
        restored[key] = original
        variants = [_plain(elements)]
        if key in prior:
            variants.append(_accepted_text(prior[key]))
        if key in prior and version_id and prior[key].get('snapshot_version') == version_id:
            variants.append(prior[key].get('snapshot_text'))
        for variant in filter(None,variants):
            cleaned = _replace_snapshot_block(body,variant,_plain(original))
            if cleaned != body:
                snapshot_texts[key] = variant
                body = cleaned
                break
        virtual[key] = dict(block, **{field:dict(block[field],elements=original)})
    return virtual, body, restored, snapshot_texts


def _plan(document, blocks, body, draft, prior, marks, version_id):
    from feishu_revision_diff import plan_revisions
    virtual, body, restored, snapshot_texts = _virtual_source(blocks,body,prior,marks,version_id)
    plan = plan_revisions(document,virtual,draft['article'],draft['text'],body)
    if plan['mode'] == 'blocked':
        raise Conflict(plan['reason'])
    requested = {r['block_id']:r['update_text_elements']['elements'] for r in plan['requests']}
    covered = set(plan['covered'])
    if not prior.keys() <= covered:
        raise Conflict('本次原稿范围与已有修订不一致，请核对篇目后再写回。')
    for key,base in restored.items():
        if key in covered and key not in requested:
            requested[key] = base
    changes, writes, expected = {}, [], {}
    for key,after in requested.items():
        b = blocks[key]
        field = _field(b)
        live = b[field]['elements']
        base = virtual[key][field]['elements']
        if not _same(after,base) or key in snapshot_texts:
            clean = plan['accepted'].get(key, base)
            changes[key] = dict(field=field,parent=b.get('parent_id'),base=base,after=after,accepted_text=_plain(clean))
            if key in snapshot_texts:
                changes[key].update(snapshot_version=version_id,snapshot_text=snapshot_texts[key])
        if not _same(after,live):
            writes.append(dict(block_id=key,update_text_elements=dict(elements=after)))
            expected[key] = dict(field=field,parent=b.get('parent_id'),elements=after)
    # Limits of Feishu Docx PATCH /blocks/batch_update (UTF-16 units include markup).
    if len(writes) > 200 or any(len(_plain(v['elements']).encode('utf-16-le')) > 200000 for v in expected.values()):
        raise Conflict('这篇稿件的修订超出飞书单次写入容量，可选择独立建议稿。')
    rows = {r['block_id']:r['segments'] for r in plan['rows']}
    parts = []
    for key in expected:
        segments = rows.get(key) or [dict(kind='equal',text=_plain(expected[key]['elements']))]
        row = dict(parts=[dict(kind='keep' if p['kind']=='equal' else p['kind'],text=p['text']) for p in segments])
        if key not in rows:
            row['label'] = '恢复原文，移除上次标记'
        parts.append(row)
    return parts,writes,changes,expected,plan.get('notice','')


def _read(c, document, scope):
    return c.execute('SELECT * FROM feishu_revision_writes WHERE document_id=? AND scope=?',(document,scope)).fetchone()


def _finish(c, document, scope, pending, op):
    return c.execute('''UPDATE feishu_revision_writes SET run_id=?,run_order=?,draft_text=?,blocks_json=?,pending=NULL
              WHERE document_id=? AND scope=? AND pending=?''',
              (op['run_id'],op['order'],op['text'],_json(op['changes']),document,scope,pending)).rowcount


def _release(c, document, scope, pending):
    c.execute('DELETE FROM feishu_revision_writes WHERE document_id=? AND scope=? AND pending=? AND run_id IS NULL',
              (document,scope,pending))
    c.execute('UPDATE feishu_revision_writes SET pending=NULL WHERE document_id=? AND scope=? AND pending=?',
              (document,scope,pending))


def _settle(store, document, scope, record, revision, blocks):
    pending = record['pending']
    op = json.loads(pending)
    with store.db(True) as c:
        if revision == op['revision']:
            _release(c,document,scope,pending)
        elif revision > op['revision'] and all(k in blocks and _field(blocks[k]) == v['field']
                and blocks[k].get('parent_id') == v['parent']
                and _same(blocks[k][v['field']]['elements'],v['elements']) for k,v in op['expected'].items()):
            _finish(c,document,scope,pending,op)
        return _read(c,document,scope)


def revision_write(store, reader, document, revision, token, blocks, body, draft, data, check_current, apply=False, *,
                   previous=None, version_id=None):
    if not draft:
        if apply:
            raise ValidationError('这条回复没有完整定稿，请从定稿回复打开修订预览。')
        return None
    script_id,run_id = data['script_id'],data['run_id']
    scope = 'document' if draft['article'] is None else f"article:{draft['article']}"
    if apply and (data.get('confirmed') is not True or type(data.get('revision_id')) is not int
                  or not isinstance(data.get('plan_id'),str)):
        raise ValidationError('请先预览定稿的修订，再确认写回。')
    with store.db() as c:
        record = _read(c,document,scope)
        order = c.execute('SELECT rowid FROM runs WHERE id=?',(run_id,)).fetchone()[0]
        marks = defaultdict(list)
        for row in c.execute("""SELECT a.* FROM feishu_annotations a JOIN runs r ON a.run_id=r.id
            WHERE a.document_id=? AND r.script_id=? AND a.state='written' AND a.item_id NOT LIKE 'insert:%'""",
            (document,script_id)):
            marks[row['block_id']].append(row)
    try:
        if record and record['script_id'] != script_id:
            raise Conflict('该篇原文已有另一份稿件的修订记录，请从对应稿件打开。')
        if record and record['pending']:
            record = _settle(store,document,scope,record,revision,blocks)
            if record and record['pending']:
                raise Conflict('上次修订的回执尚未核实，请在飞书核对后重新预览。')
        if record and record['run_order'] is not None and order < record['run_order']:
            raise Conflict('已有更新的定稿写回了这篇原文，请从最新回复继续。')
        if previous and previous.get('origin') == 'revision':
            same_source = (record and record['script_id'] == script_id and document == previous.get('document_id')
                           and draft['article'] == previous.get('article'))
            same_reply = same_source and record['run_id'] == run_id and record['draft_text'] == draft['text']
            if not same_reply and not (same_source and record['draft_text'] == previous.get('text')):
                raise Conflict('上次确认的修订与当前飞书文档不一致，请重新核对来源。')
        prior = json.loads(record['blocks_json']) if record else {}
        paragraphs,requests,changes,expected,notice = _plan(document,blocks,body,draft,prior,marks,version_id)
    except Conflict as exc:
        if apply:
            raise
        return dict(mode='blocked',reason=str(exc),paragraphs=[],count=0)
    plan_id = _digest(_json([document,scope,revision,script_id,run_id,requests]))
    if not apply:
        return dict(mode='ready' if requests else 'unchanged',paragraphs=paragraphs,count=len(requests),plan_id=plan_id,notice=notice)
    if not requests and record and record['run_id'] == run_id:
        return dict(written=0,already=1)
    if data['revision_id'] != revision or data['plan_id'] != plan_id:
        raise Conflict('飞书原稿或修订内容已变化，请重新预览。')
    if not requests:
        return dict(written=0,already=1)
    op = dict(run_id=run_id,order=order,text=draft['text'],changes=changes,expected=expected,
              revision=revision,attempt=uuid4().hex)
    pending = _json(op)
    with store.db(True) as c:
        check_current(c)
        if record:
            reserved = c.execute('''UPDATE feishu_revision_writes SET pending=? WHERE document_id=? AND scope=?
                      AND run_id=? AND script_id=? AND pending IS NULL''',
                      (pending,document,scope,record['run_id'],script_id))
        else:
            reserved = c.execute('''INSERT OR IGNORE INTO feishu_revision_writes
                (document_id,scope,script_id,pending) VALUES(?,?,?,?)''',(document,scope,script_id,pending))
        if not reserved.rowcount:
            raise Conflict('修订记录刚刚更新，请重新预览。')
    try:
        with store.db(True) as c:
            check_current(c)
            current = _read(c,document,scope)
            if not current or current['pending'] != pending:
                raise Conflict('修订记录已变化，请重新预览。')
            received = reader.write_annotations(document,revision,str(uuid5(NAMESPACE_URL,plan_id)),requests,token)
            if type(received) is not int or received <= revision:
                raise Conflict('未取得完整的飞书修订回执，请重新预览。')
            _finish(c,document,scope,pending,op)
    except AnnotationRejected:
        with store.db(True) as c:
            _release(c,document,scope,pending)
        raise
    return dict(written=len(requests),already=0)
