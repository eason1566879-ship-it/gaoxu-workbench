"""Human-confirmed, revision-checked inline annotations on a source Docx."""
from collections import defaultdict
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import re
import time
from urllib.parse import urlencode
from uuid import NAMESPACE_URL, uuid5

from annotation_drafts import draft_changes, insertion_anchor_blocks, scoped_draft_locations
from delivery import document_link
from domain import Conflict, ValidationError, now, required, uid
from feishu import AnnotationRejected
from feishu_scripts import API
from feishu_suggestions import original_blocks, original_text, registered_sections, suggestion
from feishu_revision_service import revision_write
from review_handoff import current_review_inputs, feedback_text, opinion_scope_matches, review_applies
from review_verdicts import verified_manuscript_refs
from review_workflow import sheet_writeback_key, source_key


# Only propose literal replacements when the reply explicitly names both sides.
_QUOTED = r'(?:“([^”\n]+)”|「([^」\n]+)」|"([^"\n]+)")'
_REPLACEMENT = re.compile(_QUOTED + r'\s*(?:改为|改成|替换为|换成|改作|→|->)\s*' + _QUOTED)
_MANUAL_ID = re.compile(r'manual:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def _replacements(text):
    for match in _REPLACEMENT.finditer(text):
        original, replacement = [part for part in match.groups() if part is not None]
        if original.strip() and replacement.strip() and len(replacement) <= 4000:
            yield original, replacement


def _review_context(store, c, script_id, run_id, *, allow_partial=False):
    script = store.one(c, 'scripts', script_id)
    store.ensure_script_writable(c, script_id)
    run = store.one(c, 'runs', run_id)
    snapshot = json.loads(run['snapshot'])
    generated = None
    input_script = script
    equivalent_versions = ()
    workflow = snapshot.get('review_workflow') or {}
    source = (snapshot['version'].get('package') or {}).get('source') or {}
    read_id = workflow.get('source_read_id')
    identity = 'user'
    if read_id:
        read = store.one(c, 'review_reads', read_id)
        if read['script_id'] != script_id:
            raise Conflict('稿件来源不匹配。')
        source, identity = json.loads(read['source']), read['identity']
    partial = (allow_partial and run['mode']=='review' and workflow.get('selected_feishu_comments')
               and source.get('kind')=='feishu' and not source.get('sheet_id'))
    equivalent_reads = store.review_source_reads(c, script)
    if partial:
        current_read = store.current_source_read(c, script)
        if (not current_read or current_read['comments_error'] or current_read['identity'] != identity
                or source_key({'source':json.loads(current_read['source'])}) != source_key({'source':source})):
            raise Conflict('请先从同一份飞书文档更新正文和评论，再预览局部修改。')
        equivalent_versions = (snapshot['version']['id'],)
        equivalent_reads = {read_id}
    if run['mode'] == 'pipeline' and run['output_version_id']:
        output = store.one(c, 'versions', run['output_version_id'])
        if (output['id'] != script['current_version_id'] or output['script_id'] != script_id
                or output['run_id'] != run_id or output['source'] != 'ai'
                or output['parent_id'] != snapshot['version']['id']):
            raise Conflict('生成的改稿已不是当前版本，请从当前稿件重新预览。')
        generated = dict(number=output['number'], body=store.package_for(c, output, script)['body'])
        # This run reviewed the parent and produced the current version. Check its
        # original inputs against the actual current stage, requirements and read.
        input_script = dict(script, current_version_id=output['parent_id'])
    elif not partial and run['mode'] == 'review' and snapshot['version']['id'] != script['current_version_id']:
        old = sheet_writeback_key(snapshot['version'].get('package') or {})
        if old is not None:
            current = store.one(c,'versions',script['current_version_id'])
            if old == sheet_writeback_key(store.package_for(c,current,script)):
                equivalent_versions = (snapshot['version']['id'],)
    if (run['script_id'] != script_id or run['status'] != 'completed' or
        not review_applies(snapshot, input_script, store._review_stage(c, script_id),
                           equivalent_reads, current_review_inputs(c, script_id),
                           equivalent_versions=equivalent_versions)):
        raise Conflict('稿件或审稿依据已变化，请对当前稿件重新审稿。')
    if snapshot.get('legacy_private_reply'):
        raise ValidationError('请从当前稿件的对话打开标注。')
    if source.get('kind') != 'feishu':
        raise ValidationError('写回需要关联飞书文档或电子表格。')
    return snapshot, dict(source, url=document_link(source.get('url'))[0]), identity, generated, partial


def _review_rows(c, run_id, snapshot, original):
    steps = {r[0]: json.loads(r[1]) for r in c.execute(
        "SELECT stage,content FROM run_steps WHERE run_id=? AND stage IN ('审稿结构化结果','审稿依据目录') ORDER BY rowid", (run_id,))}
    sources = steps.get('审稿依据目录', [])
    manuscript = {s['id'] for s in sources if s.get('source_type') == 'manuscript'}
    rows = []
    envelope = steps.get('审稿结构化结果', {})
    message = c.execute("SELECT content FROM run_steps WHERE run_id=? AND stage='审核对话' ORDER BY rowid DESC LIMIT 1",
                        (run_id,)).fetchone()
    reply = message[0] if message else envelope.get('answer') or ''
    rewrite_reply = reply if envelope.get('kind') == 'answer' or not envelope else ''
    if envelope.get('kind') == 'answer' or not envelope:
        draft_rows, coverage = draft_changes(snapshot.get('instruction') or '', reply, original)
        if coverage is not None:
            for row in draft_rows:
                row['id'] = 'draft:' + str(uuid5(NAMESPACE_URL, json.dumps([run_id, row['id'], row['note']])))
            return draft_rows, coverage, rewrite_reply
    for item in envelope.get('items', []):
        quotes = list(dict.fromkeys(ref['quote'] for ref in item.get('verified_evidence', [])
                                    if ref['source_id'] in manuscript and ref['quote'].strip()))
        # Older reviews sometimes cite a version ID instead of its catalogue entry.
        # Recover only verbatim evidence from the frozen manuscript as a candidate.
        recovered = [r['quote'] for r in verified_manuscript_refs(item.get('evidence', []), sources)
                     if r['quote'].strip() and r['quote'] not in quotes]
        note = item['action']
        replacements = list(_replacements(note))
        if len(replacements) == 1:
            quote, note = replacements[0]
            if any(quote in evidence for evidence in quotes):
                quotes, recovered = [quote], []
            else:
                quotes, recovered = [], [quote]
        rows.append(dict(id=item['id'], quotes=quotes, recovered=list(dict.fromkeys(recovered)),
                         note=note, observation=item['observation'], location=item.get('location', '')))
    if not rows:
        proposals = envelope.get('creator_feedback') or []
        for index, item in enumerate(proposals):
            replacements = list(_replacements(item['text']))
            for n, (quote, note) in enumerate(replacements or [(item.get('location',''), item['text'])]):
                rows.append(dict(id=f'feedback:{index}:{n}', quotes=[], recovered=[quote] if quote else [],
                                 observation=item['text'], note=note, location=item.get('location','')))
        if not proposals:
            for index, (quote, note) in enumerate(dict.fromkeys(_replacements(reply))):
                rows.append(dict(id=f'replacement:{index}', quotes=[], recovered=[quote],
                                 observation=f'{quote} → {note}', note=note, location=''))
    return rows, None, rewrite_reply


def _document(reader, source, identity):
    _, kind, key = document_link(source['url'])
    token = reader.token(identity)
    if kind == 'wiki':
        node = reader._call(API+'/wiki/v2/spaces/get_node?'+urlencode({'token':key}), token=token)['data']['node']
        kind, key = node['obj_type'], node['obj_token']
    if kind != 'docx' or not re.fullmatch(r'[a-zA-Z0-9_-]+', key):
        raise ValidationError('这个链接对应的不是可标注的飞书新版文档。')
    path = '/docx/v1/documents/'+key
    info = reader._call(API+path, token=token)['data']['document']
    revision = info.get('revision_id')
    if type(revision) is not int or revision < 1:
        raise Conflict('未取得飞书文档版本，请重新打开确认窗口。')
    blocks = reader._pages(path+'/blocks', dict(document_revision_id=revision, page_size=500), token)
    return key, info.get('title',''), revision, token, blocks


def _paragraphs(blocks):
    result = {}
    for b in blocks:
        # Never flatten embedded objects, mentions or unsupported block types.
        for name in ('text','bullet','ordered','quote','todo',*(f'heading{i}' for i in range(1,10))):
            elements = (b.get(name) or {}).get('elements', [])
            if elements and all(isinstance(e.get('text_run',{}).get('content'),str) for e in elements):
                text = ''.join(e['text_run']['content'] for e in elements)
                signature = hashlib.sha256(json.dumps(elements,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                result[b['block_id']] = (text, elements, signature)
                break
    return result


def _location(doc_id, block_id, signature, text, start, quote):
    end = start + len(quote)
    anchor = str(uuid5(NAMESPACE_URL, json.dumps([doc_id, block_id, signature, start, quote])))
    return dict(anchor=anchor, quote=quote, context=text[max(0,start-26):min(len(text),end+26)],
                block=block_id, start=start, end=end)


def _locations(doc_id, paragraphs, quotes):
    for quote in quotes:
        for block_id, (text, _, signature) in paragraphs.items():
            start = text.find(quote)
            while start >= 0:
                yield _location(doc_id, block_id, signature, text, start, quote)
                start = text.find(quote, start+1)


def _red_elements(elements, marks):
    """Split existing runs only at selected boundaries. Other run properties survive."""
    marks = sorted(marks, key=lambda m:m['start'])
    if any(a['end'] > b['start'] for a,b in zip(marks, marks[1:])):
        raise ValidationError('所选意见标注的原句有重叠，请合并括号意见或只选其中一条。')
    result, pos = [], 0
    for element in elements:
        text = element['text_run']['content']
        end = pos + len(text)
        cuts = sorted({pos, end} | {mark[k] for mark in marks for k in ('start','end') if pos < mark[k] < end})
        if not text:
            result.append(element)
        for left, right in zip(cuts, cuts[1:]):
            part = deepcopy(element)
            run = part['text_run']
            run['content'] = text[left-pos:right-pos]
            mark = next((m for m in marks if m['start'] <= left < m['end']), None)
            if mark:
                run.setdefault('text_element_style', {})['background_color'] = 8
            result.append(part)
            if mark and right == mark['end']:
                result.append({'text_run':{'content':'（'+mark['note']+'）','text_element_style':{'background_color':8}}})
        pos = end
    return result


def _record_feedback(store,c,run_id,item_ids):
    run = store.one(c,'runs',run_id)
    snap = json.loads(run['snapshot'])
    script_id = run['script_id']
    previous = c.execute('SELECT * FROM review_opinions WHERE script_id=? ORDER BY revision DESC LIMIT 1',(script_id,)).fetchone()
    carried = store.feedback_items(c,script_id) if previous and opinion_scope_matches(c,previous['run_id'],snap) else []
    additions = []
    opinion_id = uid()
    for item_id in item_ids:
        row = c.execute('SELECT quote,note FROM feishu_annotations WHERE run_id=? AND item_id=?',(run_id,item_id)).fetchone()
        feedback_id = uid()
        location = '在此段后新增：'+row['quote'] if item_id.startswith('insert:') else row['quote']
        additions.append(dict(id=feedback_id,revision_id=feedback_id,kind='change',status='open',
                              location=location,text=row['note'],origin_version_id=snap['version']['id']))
    stamp = now()
    c.execute('''INSERT INTO review_opinions (id,script_id,version_id,run_id,revision,supersedes,text,stage,created_at)
                 VALUES (?,?,?,?,?,?,?,?,?)''',(opinion_id,script_id,snap['version']['id'],run_id,
                 previous['revision']+1 if previous else 1, previous['id'] if previous else None,
                 feedback_text(additions),snap['review_workflow']['stage'],stamp))
    c.execute('INSERT INTO review_opinion_items VALUES (?,?)',(opinion_id,json.dumps(carried+additions,ensure_ascii=False)))
    c.execute('INSERT INTO review_sent(id,script_id,opinion_id,created_at) VALUES (?,?,?,?)',(uid(),script_id,opinion_id,stamp))
    c.executemany("UPDATE feishu_annotations SET state='written',opinion_id=? WHERE run_id=? AND item_id=?",
                  [(opinion_id,run_id,i) for i in item_ids])
    store.event(c,run['project_id'],script_id,'已确认并写回飞书',f'{len(additions)} 条原文标注')


@contextmanager
def _send_confirmed(store, script_id, run_id, ids, already_written):
    try:
        with store.db(True) as c:
            _review_context(store,c,script_id,run_id)
            yield c
            _record_feedback(store,c,run_id,ids)
    except (ValidationError,Conflict) as error:
        if isinstance(error,AnnotationRejected):
            with store.db(True) as c:
                c.executemany("DELETE FROM feishu_annotations WHERE run_id=? AND item_id=? AND state='pending'",
                              [(run_id,item_id) for item_id in ids])
        if already_written:
            raise type(error)(f'已写回 {already_written} 项。请重新打开预览核对其余项目。{error}') from error
        raise


def _settle_pending(store, receipts, key, paragraphs, blocks, revision):
    # The service may have committed before the HTTP reply or local receipt was lost.
    settled = []
    insert_groups = defaultdict(list)
    for item_id, r in list(receipts.items()):
        if r['state'] != 'pending' or key != r['document_id']:
            continue
        if r['operation_id']:
            insert_groups[r['operation_id']].append(r)
            continue
        block = paragraphs.get(r['block_id'])
        if not block:
            continue
        if hashlib.sha256(block[0].encode()).hexdigest() == r['expected_text_hash']:
            settled.append(item_id)
            r['state'] = 'written'
        elif any(loc['anchor']==r['anchor'] for loc in _locations(key,{r['block_id']:block},[r['quote']])):
            with store.db(True) as c:
                c.execute("DELETE FROM feishu_annotations WHERE run_id=? AND item_id=? AND state='pending'",
                          (r['run_id'],item_id))
            del receipts[item_id]
    inserted = []
    for group in insert_groups.values():
        group.sort(key=lambda r: r['position'])
        first = group[0]
        siblings = blocks.get(first['parent_id'], {}).get('children', [])
        left, right = first['left_id'], first['right_id']
        if left not in siblings or (right and right not in siblings):
            continue
        start = siblings.index(left) + 1
        end = siblings.index(right) if right else len(siblings)
        if end < start:
            continue
        between = siblings[start:end]
        if not between and revision == first['base_revision']:
            # The exact pre-write revision is still current. A retry is safe.
            with store.db(True) as c:
                c.executemany("DELETE FROM feishu_annotations WHERE run_id=? AND item_id=? AND state='pending'",
                              [(r['run_id'],r['item_id']) for r in group])
            for r in group:
                del receipts[r['item_id']]
        elif len(between) == len(group) and all(_is_inserted_block(blocks.get(b), r['note'], first['parent_id'])
                                                for b,r in zip(between,group)):
            for b,r in zip(between,group):
                r.update(state='written',new_block_id=b)
                settled.append(r['item_id'])
                inserted.append((b,r['run_id'],r['item_id']))
    if settled:
        with store.db(True) as c:
            c.executemany('UPDATE feishu_annotation_insertions SET new_block_id=? WHERE run_id=? AND item_id=?',inserted)
            _record_feedback(store,c,receipts[settled[0]]['run_id'],settled)


def _is_inserted_block(block, note, parent):
    if not block or block.get('parent_id') != parent or block.get('children'):
        return False
    elements = (block.get('text') or {}).get('elements', [])
    runs = [e.get('text_run') or {} for e in elements]
    return (bool(runs) and all(r.get('text_element_style',{}).get('background_color') == 8 for r in runs)
            and ''.join(r.get('content','') for r in runs) == note)


def _ordered_paragraphs(key, blocks, paragraphs):
    # Scope boundaries follow the actual tree; GET /blocks need not return visual order.
    if key not in blocks:
        return paragraphs
    live = {}
    stack = list(reversed(blocks[key].get('children') or []))
    seen = {key}
    while stack:
        block_id = stack.pop()
        if block_id in seen or block_id not in blocks:
            return {}
        seen.add(block_id)
        block = blocks[block_id]
        stack.extend(reversed(block.get('children') or []))
        if block_id in paragraphs:
            live[block_id] = paragraphs[block_id]
        else:
            # A heading with a mention or link can still delimit two articles.
            for value in block.values():
                if isinstance(value,dict) and value.get('elements'):
                    live[block_id] = (''.join(e.get('text_run',{}).get('content','') for e in value['elements']), [], '')
                    break
    return live


def _insertion_anchors(scope, key, blocks, ordered, manual, receipts):
    if not scope or not blocks.get(key, {}).get('children'):
        return []
    marks = defaultdict(list)
    text_hashes = defaultdict(set)
    for r in receipts.values():
        if r['state'] == 'written' and not r['operation_id']:
            marks[r['block_id']].append((r['quote'], r['note']))
            text_hashes[r['block_id']].add(r['expected_text_hash'])
    live = {b:p[0] for b,p in ordered.items()}
    for block_id in marks.keys() & ordered.keys():
        text = live[block_id]
        if hashlib.sha256(text.encode()).hexdigest() in text_hashes[block_id]:
            # Feishu can split a multiline annotation across several text runs. Use the
            # confirmed text pairs to recover the original for matching; keep live text in the preview.
            for quote, note in marks[block_id]:
                text = text.replace(quote + '（' + note + '）', quote, 1)
            live[block_id] = text
    allowed = insertion_anchor_blocks(scope['article'],scope['body_lines'],live)
    allowed.difference_update(r['new_block_id'] for r in receipts.values() if r['new_block_id'])
    anchors = {v['block']:v['anchor'] for v in manual.values()}
    destinations = []
    for b in live:
        block = blocks[b]
        if b not in allowed or b not in anchors or block.get('children') or not any(
                name in block for name in ('text','bullet','ordered','quote','todo')):
            continue
        parent_id = block.get('parent_id')
        parent = blocks.get(parent_id,{})
        can_insert = parent_id == key or any(name in parent for name in (
            'table_cell','quote_container','grid_column','callout','bullet','ordered','todo','text','quote'))
        if can_insert and b in parent.get('children',[]):
            destinations.append(anchors[b])
    return destinations


def _insert_paragraphs(store, reader, key, token, revision, blocks, script_id, run_id, selected, inserts, receipts):
    sibling_lists = {}
    groups = defaultdict(list)
    prior = defaultdict(list)
    for item_id, r in receipts.items():
        if r['document_id'] == key and r['operation_id'] and item_id in inserts:
            prior[r['block_id']].append((inserts[item_id]['order'],r['new_block_id']))
    for entry, paragraph in selected:
        block = paragraph['block']
        parent = blocks[block]['parent_id']
        if parent not in sibling_lists:
            sibling_lists[parent] = list(blocks[parent]['children'])
        siblings = sibling_lists[parent]
        index = siblings.index(block) + 1
        previous = sorted(prior[block])
        if [b for _,b in previous] != siblings[index:index+len(previous)]:
            raise Conflict('此处已有的新增段落发生移动或写入尚待核对，请在飞书确认位置。')
        index += sum(order < entry['order'] for order,_ in previous)
        groups[parent,index].append((entry,paragraph))
    written = 0
    for (parent,index), group in sorted(groups.items(), reverse=True):
        if written:
            time.sleep(.36)
        group.sort(key=lambda pair:pair[0]['order'])
        ids = [e['id'] for e,_ in group]
        notes = [e['note'] for e,_ in group]
        siblings = sibling_lists[parent]
        left = siblings[index-1]
        right = siblings[index] if index < len(siblings) else None
        operation = str(uuid5(NAMESPACE_URL,json.dumps([key,revision,parent,left,right,ids])))
        with store.db(True) as c:
            _review_context(store,c,script_id,run_id)
            c.executemany("INSERT INTO feishu_annotations VALUES (?,?,?,?,?,?,?,?,?,'pending',NULL)",
                          [(run_id,e['id'],key,p['block'],p['quote'],e['note'],now(),p['anchor'],
                            hashlib.sha256(e['note'].encode()).hexdigest()) for e,p in group])
            c.executemany('''INSERT INTO feishu_annotation_insertions
                          (run_id,item_id,operation_id,parent_id,left_id,right_id,position,base_revision)
                          VALUES (?,?,?,?,?,?,?,?)''',
                          [(run_id,item_id,operation,parent,left,right,pos,revision) for pos,item_id in enumerate(ids)])
        with _send_confirmed(store,script_id,run_id,ids,written) as c:
            next_revision,new_blocks = reader.insert_annotation_paragraphs(key,revision,operation,parent,index,notes,token)
            if (type(next_revision) is not int or next_revision <= revision or len(new_blocks) != len(group)
                    or len(set(new_blocks)) != len(group) or any(not b or b in siblings for b in new_blocks)):
                raise Conflict('未收到完整的飞书新增段落回执，请重新预览核对。')
            c.executemany('UPDATE feishu_annotation_insertions SET new_block_id=? WHERE run_id=? AND item_id=?',
                          [(b,run_id,item_id) for b,item_id in zip(new_blocks,ids)])
        siblings[index:index] = new_blocks
        revision = next_revision
        written += len(group)
    return revision


def _comment_writeback(store, reader, document, revision, token, blocks, snapshot, data, apply):
    from feishu_comment_locations import selected_comment_targets
    from feishu_comment_writeback import selected_replacements, verify_replacements
    from review_workflow import comment_context

    script_id, run_id = data['script_id'], data['run_id']
    frozen = snapshot['version']['package']['body']
    selected = snapshot['review_workflow']['source_comments']

    def validate(c):
        _review_context(store,c,script_id,run_id,allow_partial=True)
        # Successful retries can verify the write receipt even after rereading
        # the changed text and its newly anchored comments.
        receipt = c.execute("""SELECT run_id FROM feishu_revision_writes
                WHERE document_id=? AND scope=? AND script_id=? AND pending IS NULL""",
                            (document,'comments:'+run_id,script_id)).fetchone()
        if receipt and receipt['run_id'] == run_id:
            return
        script = store.one(c, 'scripts', script_id)
        version = store.one(c, 'versions', script['current_version_id'])
        read = store._review_read(c, store.current_source_read(c, script)['id'])
        verify_replacements(edits, selected, read, store.package_for(c, version, script)['body'])

    proposed = None
    try:
        with store.db() as c:
            reply = c.execute("""SELECT content FROM run_steps WHERE run_id=? AND stage='审核对话'
                                  ORDER BY rowid DESC LIMIT 1""", (run_id,)).fetchone()
            captured = store._review_read(c, snapshot['review_workflow']['source_read_id'])
        # Rebuild character offsets from the frozen read, including replies created
        # before the dialogue snapshot recorded offsets within a line.
        selected_ids = {comment['external_id'] for comment in selected}
        captured_comments = {comment['external_id']: comment for comment in comment_context(captured)
                             if comment.get('external_id') in selected_ids}
        if captured_comments.keys() != selected_ids:
            raise Conflict('找不到这轮使用的飞书评论，请更新原稿和评论后重新改稿。')
        targets = [captured_comments[comment['external_id']] for comment in selected]
        selected_comment_targets(targets, captured['package']['body'], frozen)
        edits = selected_replacements(reply[0] if reply else '', frozen, targets)
        comments = {item['external_id']: item.get('text','') for item in selected}
        proposed = [dict(before=edit['before'],after=edit['after'],comments=[comments[key] for key in edit['ids']])
                    for edit in edits]
        if 'edited_replacements' in data:
            values = data['edited_replacements']
            if not isinstance(values, list) or len(values) != len(edits):
                raise ValidationError('替换文案与本轮预览不一致，请重新打开预览。')
            proposed = [dict(item, after=required(value,'替换文案',4000)) for item, value in zip(proposed, values)]
            edits = [dict(edit, after=value['after']) for edit, value in zip(edits, proposed)
                     if edit['before'] != value['after']]
            if not edits:
                raise ValidationError('改文与原句相同，暂无需要写回的内容。')
        by_id = {block['block_id']:block for block in blocks}
        view = revision_write(store, reader, document, revision, token, by_id, frozen, None, data, validate, apply,
                              comment_edits=edits, comment_paragraphs=_paragraphs(blocks))
    except Conflict as error:
        if apply:
            raise
        view = dict(mode='blocked', reason=str(error), paragraphs=[], count=0)
    if not apply and proposed and not view.get('format_only') and view['mode']!='unchanged':
        from feishu_revision_diff import _diff
        for item in proposed:
            item['parts'] = [dict(kind=kind,text=text) for kind,text in _diff(item['before'], item['after'])]
        view['editable_replacements'] = proposed
    return view


def _manual_pairs(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 30 or any(not isinstance(row, dict) for row in value):
        raise ValidationError('请提供 1 到 30 处原句和对应改文。')
    pairs = [dict(before=required(row.get('before'), '飞书当前原句', 4000),
                  after=required(row.get('after'), '替换文案', 4000)) for row in value]
    if any('\n' in row['before'] or row['before'] == row['after'] for row in pairs):
        raise ValidationError('每条原句请填写同一段中的一处文字，并输入不同的改文。')
    return pairs


def annotations(server, data, apply=False):
    store = server.store
    script_id, run_id = data['script_id'], data['run_id']
    with store.db() as c:
        snapshot, source, identity, generated, partial = _review_context(
            store,c,script_id,run_id,allow_partial=not apply or data.get('write_mode')=='revision')
        receipts = {r['item_id']:dict(r) for r in c.execute('''SELECT a.*, i.operation_id,i.parent_id,i.left_id,
                    i.right_id,i.position,i.base_revision,i.new_block_id FROM feishu_annotations a
                    LEFT JOIN feishu_annotation_insertions i USING(run_id,item_id) WHERE a.run_id=?''',(run_id,))}
    if source.get('sheet_id'):
        if any(key in data for key in ('manual_pairs','edited_text','edited_replacements','edited_suggestion_text')):
            raise ValidationError('表格请使用原有单元格写回。')
        from feishu_sheet_writeback import sheet_writeback
        return sheet_writeback(server,data,snapshot,source,identity,generated,apply)
    selected = data.get('items')
    if data.get('write_mode') not in (None,'suggestion','revision'):
        raise ValidationError('未知的飞书写回方式，请重新打开预览。')
    writing_suggestion = apply and data.get('write_mode') == 'suggestion'
    writing_revision = apply and data.get('write_mode') == 'revision'
    writing_marks = apply and not writing_suggestion and not writing_revision
    if writing_marks:
        if data.get('confirmed') is not True or not isinstance(selected,list) or not 1 <= len(selected) <= 100:
            raise ValidationError('请勾选意见并确认写回。')
        ids = [required(i.get('id') if isinstance(i,dict) else None,'意见编号',100) for i in selected]
        if len(ids)!=len(set(ids)):
            raise ValidationError('所选意见与本轮审稿不匹配。')
        if all(receipts.get(i,{}).get('state')=='written' for i in ids):
            return dict(written=0, already=len(ids))
    connector = server.feishu
    reader = connector.api.client if connector.mode=='api' else connector.reader if connector.mode=='cli' else connector.manual
    key, title, revision, token, blocks = _document(reader, source, identity)
    if 'manual_pairs' in data:
        if apply and not writing_revision:
            raise ValidationError('请先预览改动，再确认写回。')
        pairs = _manual_pairs(data['manual_pairs'])
        originals = original_blocks(blocks, registered_sections(store,key))
        def check_manual(c):
            _review_context(store,c,script_id,run_id,allow_partial=True)
        view = revision_write(store,reader,key,revision,token,{b['block_id']:b for b in originals},'',None,
                              data,check_manual,apply,manual_pairs=pairs,comment_paragraphs=_paragraphs(originals))
        if apply:
            return view
        return dict(title=title,url=source['url'],identity=identity,revision_id=revision,revision=view,
                    source_type='docx',manual_revision=True,rows=[],paragraphs=[])
    if partial:
        originals = original_blocks(blocks, registered_sections(store,key))
        view = _comment_writeback(store, reader, key, revision, token, originals, snapshot, data, apply)
        if apply:
            return view
        return dict(title=title, url=source['url'], identity=identity, revision_id=revision, revision=view,
                    source_type='docx', selected_comments=True, rows=[], paragraphs=[])
    sections = registered_sections(store,key)
    blocks_by_id = {b['block_id']:b for b in blocks}
    body = snapshot['version']['package'].get('body') or snapshot['version'].get('content') or ''
    body = original_text(body,sections,blocks_by_id)
    if generated:
        # The review report describes the parent. Only the saved output is a
        # candidate for writing the new manuscript back to its source.
        rows, coverage, rewrite_reply = [], None, ''
    else:
        with store.db() as c:
            rows, coverage, rewrite_reply = _review_rows(c,run_id,snapshot,body)
    scope = coverage.pop('insertion_scope', None) if coverage else None
    inserts = {}
    for order,note in enumerate(scope['notes'] if scope else []):
        item_id = 'insert:' + str(uuid5(NAMESPACE_URL,json.dumps([run_id,order,note])))
        inserts[item_id] = dict(id=item_id,note=note,order=order)
    if writing_marks:
        known_ids = {r['id'] for r in rows} | inserts.keys()
        if any(i not in known_ids and not _MANUAL_ID.fullmatch(i) for i in ids):
            raise ValidationError('所选意见与本轮审稿不匹配。')
    suggestion_view = None
    revision_view = None
    if not writing_marks:
        from annotation_drafts import split_draft_materials, whole_draft
        previous = snapshot.get('suggestion_followup')
        context = {'context_article':snapshot['final_draft_article']} if 'final_draft_article' in snapshot else {}
        if generated:
            publication, appendix = split_draft_materials(generated['body'])
            draft = dict(article=None, heading='建议稿', text=publication, appendix=appendix) if publication.strip() else None
        else:
            draft = whole_draft(snapshot.get('instruction') or '',rewrite_reply,body,previous,**context) if rewrite_reply else None
        def check_current(c):
            return _review_context(store,c,script_id,run_id)
        if writing_revision or not apply:
            original = {b['block_id']:b for b in original_blocks(blocks,sections)}
            revision_draft = draft
            if draft and draft['article'] is None:
                # Feishu raw_content includes the page title above its child blocks.
                # An unchanged page title is already present in the target document.
                first, separator, rest = draft['text'].partition('\n')
                if title.strip() and separator and first.strip() == title.strip() and body.split('\n', 1)[0].strip() == title.strip():
                    revision_draft = dict(draft, text=rest)
            if 'edited_text' in data:
                if not revision_draft:
                    raise ValidationError('请先打开一份可写回的净稿预览。')
                publication, _ = split_draft_materials(required(data['edited_text'],'改后正文',100000))
                revision_draft = dict(revision_draft,text=required(publication,'改后正文',100000))
            revision_view = revision_write(store,reader,key,revision,token,original,body,revision_draft,data,check_current,
                                           writing_revision,previous=previous,version_id=snapshot['version']['id'],
                                           source_read_id=(snapshot.get('review_workflow') or {}).get('source_read_id'))
            if not apply and revision_draft:
                revision_view['editable_text'] = revision_draft['text']
                if draft.get('appendix'):
                    revision_view['suggestion_appendix'] = draft['appendix']
                    revision_view['notice'] = ' '.join(filter(None, (revision_view.get('notice'), '编辑建议可在「完整建议版」查看。')))
                if revision_view['mode'] == 'ready':
                    from feishu_revision_diff import CannotAlign, editable_revision_parts
                    try:
                        revision_view['editable_parts'] = editable_revision_parts(
                            key,original,revision_draft['article'],revision_draft['text'])
                    except CannotAlign:
                        # The editor can show the signed paragraph diff above
                        # the draft when the marks cannot be displayed in line.
                        pass
        if writing_revision:
            return revision_view
        previous_section = previous if previous and previous.get('origin') != 'revision' else None
        if draft and draft.get('appendix'):
            draft = dict(draft, text=draft['text'] + '\n\n' + draft['appendix'])
        if 'edited_suggestion_text' in data:
            if not draft:
                raise ValidationError('请先打开一份完整建议稿。')
            draft = dict(draft,text=required(data['edited_suggestion_text'],'改后正文',100000))
        suggestion_view = suggestion(store,reader,key,revision,token,blocks_by_id,sections,draft,data,check_current,
                                     writing_suggestion,previous=previous_section)
        if writing_suggestion:
            return suggestion_view
    blocks = original_blocks(blocks,sections)
    paragraphs = _paragraphs(blocks)
    blocks = {b['block_id']:b for b in blocks}
    _settle_pending(store,receipts,key,paragraphs,blocks,revision)
    manual = {}
    for block_id, (text, _, signature) in paragraphs.items():
        if text.strip():
            loc = _location(key, block_id, signature, text, 0, text)
            manual[loc['anchor']] = loc
    ordered = _ordered_paragraphs(key,blocks,paragraphs)
    anchors = _insertion_anchors(scope,key,blocks,ordered,manual,receipts)
    for entry in inserts.values():
        receipt = receipts.get(entry['id'],{})
        entry.update(anchors=[] if receipt else anchors, written=receipt.get('state') == 'written',
                     uncertain=receipt.get('state') == 'pending',quote=receipt.get('quote',''))
    missing_live = 0
    for row in rows:
        quotes = row['quotes']
        recovered = row['recovered']
        row['quote'] = next(iter(quotes or recovered), '')
        row['locations'] = list(_locations(key, paragraphs, quotes)) if row['id'] not in receipts else []
        row['match_kind'] = 'verified' if row['locations'] else 'manual'
        if not row['locations'] and row['id'] not in receipts and recovered:
            locations = _locations(key, paragraphs, recovered)
            if row.get('draft_candidate'):
                matches = scoped_draft_locations(row, ordered, (loc for loc in locations if loc['block'] in ordered))
                if len(matches) == 1:
                    row['locations'] = matches
                    row['match_kind'] = 'verified'
                else:
                    missing_live += 1
            else:
                row['locations'] = list(locations)
            if row['locations'] and not row.get('draft_candidate'):
                row['match_kind'] = 'suggested'
        del row['quotes'], row['recovered']
        row['written'] = receipts.get(row['id'],{}).get('state')=='written'
        row['uncertain'] = receipts.get(row['id'],{}).get('state')=='pending'
        if row['id'] in receipts:
            row.update(note=receipts[row['id']]['note'], quote=receipts[row['id']]['quote'])
    if not apply:
        represented = {row['id'] for row in rows} | inserts.keys()
        for item_id,receipt in receipts.items():
            if item_id not in represented:
                rows.append(dict(id=item_id, observation='原文标注', locations=[], quote=receipt['quote'], note=receipt['note'],
                                 written=receipt['state']=='written', uncertain=receipt['state']=='pending'))
        if coverage is not None and missing_live:
            reason = f'{missing_live} 处在当前飞书稿中无法唯一定位。'
            coverage = dict(coverage, suggested=coverage['suggested'] - missing_live,
                            unmatched=coverage['unmatched'] + missing_live, complete=False,
                            reason=' '.join(filter(None, [coverage['reason'], reason])))
        if coverage is not None:
            coverage['insertions'] = list(inserts.values())
        return dict(title=title,url=source['url'],identity=identity,revision_id=revision,source_type='docx',
                    rows=rows,paragraphs=list(manual.values()),draft_coverage=coverage,suggestion=suggestion_view,
                    revision=revision_view, generated_version=generated['number'] if generated else None)
    changes = defaultdict(list)
    records = []
    selected_inserts = []
    by_id = {r['id']:r for r in rows}
    for item in selected:
        if receipts.get(item['id'],{}).get('state') == 'pending':
            raise Conflict('上次提交的回执未收到，且原段落已变化。请在飞书核对这条标注。')
        if item['id'] in receipts:
            continue
        loc = None
        paragraph = manual.get(item.get('anchor'))
        if item['id'] in inserts:
            entry = inserts[item['id']]
            if type(data.get('revision_id')) is not int or revision != data['revision_id']:
                raise Conflict('飞书稿件已更新，请重新预览插入位置。')
            if item.get('note') != entry['note'] or 'quote' in item or 'start' in item:
                raise ValidationError('新增段落的内容与所选回复不匹配，请重新预览。')
            if item.get('anchor') not in entry['anchors']:
                raise Conflict('插入位置不属于当前稿件的可用正文段落，请重新选择。')
            selected_inserts.append((entry,paragraph))
            continue
        note = required(item.get('note'),'括号意见',4000)
        row = by_id.get(item['id'], {})
        if row.get('draft_candidate'):
            if type(data.get('revision_id')) is not int or revision != data['revision_id']:
                raise Conflict('飞书稿件版本已变化，请重新预览改稿后再确认。')
            if 'quote' not in item and 'start' not in item:
                loc = next((v for v in row['locations'] if v['anchor'] == item.get('anchor')), None)
        elif 'quote' in item or 'start' in item or item['id'] not in by_id:
            quote, start = item.get('quote'), item.get('start')
            if (paragraph and isinstance(quote,str) and quote.strip() and type(start) is int and start >= 0
                    and paragraph['quote'].startswith(quote, start)):
                block = paragraph['block']
                loc = _location(key, block, paragraphs[block][2], paragraph['quote'], start, quote)
        else:
            loc = next((v for v in by_id[item['id']]['locations'] if v['anchor']==item.get('anchor')),paragraph)
        if not loc:
            raise Conflict('原句位置或格式已变化，请重新定位后再确认。本次未提交。')
        changes[loc['block']].append(dict(loc,note=note))
        records.append((run_id,item['id'],key,loc['block'],loc['quote'],note,now(),loc['anchor']))
    requests = [dict(block_id=b,update_text_elements=dict(elements=_red_elements(paragraphs[b][1],marks)))
                for b,marks in changes.items()]
    if selected_inserts:
        revision = _insert_paragraphs(store,reader,key,token,revision,blocks,script_id,run_id,selected_inserts,inserts,receipts)
    count = len(records) + len(selected_inserts)
    if not records:
        return dict(written=count,already=len(selected)-count)
    if selected_inserts:
        time.sleep(.36)
    client_token = str(uuid5(NAMESPACE_URL,json.dumps([key,revision,requests],sort_keys=True)))
    hashes = {r['block_id']:hashlib.sha256(''.join(e['text_run']['content'] for e in
              r['update_text_elements']['elements']).encode()).hexdigest() for r in requests}
    with store.db(True) as c:
        _review_context(store,c,script_id,run_id)
        c.executemany("INSERT INTO feishu_annotations VALUES (?,?,?,?,?,?,?,?,?,'pending',NULL)",
                      [(*r,hashes[r[3]]) for r in records])
    with _send_confirmed(store,script_id,run_id,[r[1] for r in records],len(selected_inserts)):
        reader.write_annotations(key,revision,client_token,requests,token)
    return dict(written=count,already=len(selected)-count)
