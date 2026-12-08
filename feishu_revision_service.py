"""Preview and commit clean manuscript changes against a Feishu document revision."""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

from domain import Conflict, ValidationError, now
from feishu import AnnotationRejected
from feishu_revision_diff import DOCX_RED_TEXT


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
        if not text and not style and not run:
            continue
        key = _json([run,style])
        if result and result[-1][0] == key:
            result[-1][1] += text
        else:
            result.append([key,text])
    return result


def _same(a,b):
    return _canonical(a) == _canonical(b)


def _matches_block(block, field, parent, elements):
    return (_field(block) == field and block.get('parent_id') == parent
            and _same(block[field]['elements'],elements))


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
            WHERE script_id=? AND run_id IS NOT NULL AND pending IS NULL ORDER BY run_order,rowid''', (script_id,))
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
        if style.get('text_color') == DOCX_RED_TEXT and value.startswith('（') and value.endswith('）'):
            value = value[1:-1]
        parts.append(value)
    return ''.join(parts)


def clean_read_revisions(body, receipts, observed):
    result = body
    for key, receipt in receipts.items():
        if receipt.get('clean'):
            continue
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
            if not _matches_block(block,state['field'],state['parent'],state['after']):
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
    from feishu_revision_diff import _diff, _publication_field, _render, plan_revisions
    virtual, baseline, restored, snapshot_texts = _virtual_source(blocks,body,prior,marks,version_id)
    plan = plan_revisions(document,virtual,draft['article'],draft['text'],baseline,red_insertions=True)
    live_alignment = False
    if plan['mode'] == 'blocked' and prior and all(state.get('clean') for state in prior.values()) and restored.keys() <= prior.keys():
        # A refreshed document may have lost a whole paragraph, so its old text
        # cannot always be reconstructed from the raw text. Align to live text.
        current = plan_revisions(document,blocks,draft['article'],draft['text'],body,red_insertions=True)
        retained = {key for key, state in prior.items() if any(
            line.strip() and _publication_field(line.strip()) != ('话题','')
            for line in _plain(state['after']).splitlines())}
        if current['mode'] != 'blocked' and retained <= set(current['covered']):
            plan, virtual, restored, snapshot_texts = current, blocks, {}, {}
            live_alignment = True
    if plan['mode'] == 'blocked':
        raise Conflict(plan['reason'])
    requested = dict(plan['accepted'])
    covered = set(plan['covered'])
    if not live_alignment and not prior.keys() <= covered:
        raise Conflict('本次原稿范围与已有修订不一致，请核对篇目后再写回。')
    for key,base in restored.items():
        if key in covered and key not in requested:
            requested[key] = base
    changes = dict(prior) if live_alignment else {}
    writes, expected, parts = [], {}, []
    for key,after in requested.items():
        b = blocks[key]
        field = _field(b)
        live = b[field]['elements']
        base = virtual[key][field]['elements']
        if not live_alignment and prior.get(key, {}).get('clean'):
            # Alignment uses the original baseline. Apply the validated text to
            # the live runs so unchanged wording keeps its existing color.
            live_text, new_text = _plain(live), _plain(after)
            after = (_render(live,[(0,live_text,new_text)],red_insertions=True)[2]
                     if live_text != new_text else live)
        after = after or [dict(text_run=dict(content=''))]
        if not _same(after,base) or key in snapshot_texts:
            changes[key] = dict(field=field,parent=b.get('parent_id'),base=base,after=after,accepted_text=_plain(after),clean=True)
            if key in snapshot_texts:
                changes[key].update(snapshot_version=version_id,snapshot_text=snapshot_texts[key])
        if not _same(after,live):
            writes.append(dict(block_id=key,update_text_elements=dict(elements=after)))
            expected[key] = dict(field=field,parent=b.get('parent_id'),elements=after)
            before = _accepted_text(prior[key]) if key in prior else _plain(live)
            row = dict(parts=[dict(kind='keep' if kind=='equal' else kind,text=text) for kind,text in _diff(before,_plain(after))])
            if before == _plain(after):
                row['label'] = '清除上次写回的标记'
            parts.append(row)
    # Limits of Feishu Docx PATCH /blocks/batch_update (UTF-16 units).
    if len(writes) > 200 or any(len(_plain(v['elements']).encode('utf-16-le')) > 200000 for v in expected.values()):
        raise Conflict('这篇稿件的修订超出飞书单次写入容量，可选择独立建议稿。')
    return parts,writes,changes,expected,plan.get('notice','')


def _read(c, document, scope):
    return c.execute('SELECT * FROM feishu_revision_writes WHERE document_id=? AND scope=?',(document,scope)).fetchone()


def _finish(c, document, scope, pending, op, received=None):
    updated = c.execute('''UPDATE feishu_revision_writes SET run_id=?,run_order=?,draft_text=?,blocks_json=?,pending=NULL
              WHERE document_id=? AND scope=? AND pending=?''',
              (op['run_id'],op['order'],op['text'],_json(op['changes']),document,scope,pending)).rowcount
    if updated and 'receipt_changes' in op:
        c.execute('''INSERT INTO feishu_revision_history
            (id,document_id,scope,script_id,run_id,version_id,before_revision,after_revision,created_at,changes_json)
            SELECT ?,document_id,scope,script_id,run_id,?,?,?,?,? FROM feishu_revision_writes
            WHERE document_id=? AND scope=?''',
            (op['attempt'],op.get('version_id'),op['revision'],received,now() if received is not None else None,
             _json(op['receipt_changes']),document,scope))
    return updated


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
        elif revision > op['revision'] and all(_matches_block(blocks.get(k),v['field'],v['parent'],v['elements'])
                                               for k,v in op['expected'].items()):
            _finish(c,document,scope,pending,op)
        return _read(c,document,scope)


def revision_write(store, reader, document, revision, token, blocks, body, draft, data, check_current, apply=False, *,
                   previous=None, version_id=None, source_read_id=None, comment_edits=None, comment_paragraphs=None, manual_pairs=None):
    partial = comment_edits is not None
    manual = manual_pairs is not None
    if not draft and not partial and not manual:
        if apply:
            raise ValidationError('这条回复暂无可直接写回的正文，请从有完整改稿的回复打开预览。')
        return None
    script_id,run_id = data['script_id'],data['run_id']
    if manual:
        scope = f'manual:{run_id}:{_digest(_json(manual_pairs))}'
    elif partial:
        scope = f'comments:{run_id}'
    else:
        scope = 'document' if draft['article'] is None else f"article:{draft['article']}"
    if apply and (data.get('confirmed') is not True or type(data.get('revision_id')) is not int
                  or not isinstance(data.get('plan_id'),str)):
        raise ValidationError('请先预览改动，再确认写回。')
    with store.db() as c:
        record = _read(c,document,scope)
        order = c.execute('SELECT rowid FROM runs WHERE id=?',(run_id,)).fetchone()[0]
        marks = defaultdict(list)
        for row in (() if partial or manual else c.execute("""SELECT a.* FROM feishu_annotations a JOIN runs r ON a.run_id=r.id
            WHERE a.document_id=? AND r.script_id=? AND a.state='written' AND a.item_id NOT LIKE 'insert:%'""",
            (document,script_id))):
            marks[row['block_id']].append(row)
    prior = {}
    try:
        if record and record['script_id'] != script_id:
            raise Conflict('该篇原文已有另一份稿件的修订记录，请从对应稿件打开。')
        if record and record['pending']:
            record = _settle(store,document,scope,record,revision,blocks)
            if record and record['pending']:
                raise Conflict('上次修订的回执尚未核实，请在飞书核对后重新预览。')
        if record and record['run_order'] is not None and order < record['run_order']:
            raise Conflict('已有更新的改稿写回了这篇原文，请从最新回复继续。')
        if previous and previous.get('origin') == 'revision':
            same_source = (record and record['script_id'] == script_id and document == previous.get('document_id')
                           and draft['article'] == previous.get('article'))
            same_reply = same_source and record['run_id'] == run_id and record['draft_text'] == draft['text']
            if not same_reply and not (same_source and record['draft_text'] == previous.get('text')):
                raise Conflict('上次确认的修订与当前飞书文档不一致，请重新核对来源。')
        prior = json.loads(record['blocks_json']) if record else {}
        if prior and not (manual or partial):
            # A correction made through this workbench can advance the checked
            # baseline. An external edit still has to pass the live block guard.
            with store.db() as c:
                later = c.execute("""SELECT blocks_json FROM feishu_revision_writes
                    WHERE document_id=? AND script_id=? AND pending IS NULL AND run_order>=?
                      AND (scope LIKE 'manual:%' OR scope LIKE 'comments:%') ORDER BY run_order,rowid""",
                    (document,script_id,record['run_order'] or 0)).fetchall()
            for row in later:
                for key, update in json.loads(row['blocks_json']).items():
                    state = prior.get(key)
                    if (state and state.get('clean') and update.get('clean') and state['field']==update['field']
                            and state['parent']==update['parent'] and _same(state['after'],update['base'])):
                        prior[key] = dict(state, after=update['after'], accepted_text=_plain(update['after']))
        if manual:
            from feishu_comment_writeback import manual_replacements, plan_comment_replacements
            if prior:
                if any(key not in blocks or _field(blocks[key]) != entry['field']
                       or blocks[key].get('parent_id') != entry['parent']
                       or not _same(blocks[key][entry['field']]['elements'], entry['after'])
                       for key, entry in prior.items()):
                    raise Conflict('这段已写回的飞书正文后来有变化，请以当前文字重新预览。')
                paragraphs, requests, changes, expected, notice = [], [], prior, {}, '这批修改已写回。'
            else:
                edits = manual_replacements(comment_paragraphs, manual_pairs)
                paragraphs, requests, changes, expected, notice = plan_comment_replacements(blocks, comment_paragraphs, edits)
                notice = f'已在当前飞书正文定位 {len(edits)} 处替换。'
        elif partial:
            from feishu_comment_writeback import plan_comment_replacements
            if not prior:
                with store.db() as c:
                    check_current(c)
            if prior and record['draft_text']:
                comment_edits = json.loads(record['draft_text'])
            if prior and all(_matches_block(blocks.get(key),entry['field'],entry['parent'],entry['after'])
                             for key,entry in prior.items()):
                paragraphs, requests, changes, expected = [], [], prior, {}
                notice = '本轮局部修改已写回，替换文案已是红字。'
            else:
                paragraphs,requests,changes,expected,notice = plan_comment_replacements(
                    blocks,comment_paragraphs,comment_edits,receipts=prior or None)
                changes = {**prior, **changes}
        else:
            # An adopted read can establish a new baseline after someone edited
            # or replaced the old blocks. The planner still has to match the live manuscript
            # to this run's captured text before a new plan can be offered.
            rebased = False
            if (prior and source_read_id and not previous and record['run_order'] is not None and order > record['run_order']
                    and any(not _matches_block(blocks.get(key),state['field'],state['parent'],state['after'])
                            for key,state in prior.items())):
                with store.db() as c:
                    rebased = bool(c.execute("""SELECT 1 FROM review_adoptions a JOIN review_reads r ON r.id=a.read_id
                        JOIN runs old ON old.id=? AND old.script_id=r.script_id
                        WHERE a.read_id=? AND a.version_id=? AND r.script_id=? AND r.created_at>old.finished_at""",
                        (record['run_id'],source_read_id,version_id,script_id)).fetchone())
            paragraphs,requests,changes,expected,notice = _plan(
                document,blocks,body,draft,{} if rebased else prior,{} if rebased else marks,version_id)
            if rebased:
                notice = '已按最近采用的飞书原稿重新定位。'+notice
    except Conflict as exc:
        if apply:
            raise
        return dict(mode='blocked',reason=str(exc),paragraphs=[],count=0,format_only=bool(partial and prior))
    plan_id = _digest(_json([document,scope,revision,script_id,run_id,requests]))
    if not apply:
        return dict(mode='ready' if requests else 'unchanged',paragraphs=paragraphs,count=len(paragraphs),plan_id=plan_id,
                    notice=notice,writes_clean=True,writes_red=True,format_only=bool(partial and prior))
    if not requests and record and record['run_id'] == run_id:
        return dict(written=0,already=1)
    if data['revision_id'] != revision or data['plan_id'] != plan_id:
        raise Conflict('飞书原稿或修订内容已变化，请重新预览。')
    if not requests:
        return dict(written=0,already=1)
    receipt_changes = []
    for key, target in expected.items():
        before = _plain(blocks[key][target['field']]['elements'])
        after = _plain(target['elements'])
        if before != after:
            receipt_changes.append(dict(before=before,after=after))
    # The comments scope keeps the confirmed replacement plan, including edits
    # typed in the preview. Reopening can verify or recolor that exact text.
    applied_text = _json(comment_edits) if partial else '' if manual else draft['text']
    op = dict(run_id=run_id,order=order,text=applied_text,changes=changes,expected=expected,
              revision=revision,attempt=uuid4().hex,version_id=version_id,
              receipt_changes=dict(block_count=len(expected),paragraphs=receipt_changes))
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
            _finish(c,document,scope,pending,op,received)
    except AnnotationRejected:
        with store.db(True) as c:
            _release(c,document,scope,pending)
        raise
    return dict(written=len(requests),already=0)
