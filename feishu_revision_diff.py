"""Build revision-marked Feishu text runs from a frozen manuscript and one finished draft."""
from copy import deepcopy
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from annotation_drafts import _ARTICLE, _METADATA, _field, article_bounds, split_draft_materials


_TEXT_KINDS = ('text', 'bullet', 'ordered', 'quote', 'todo', *(f'heading{i}' for i in range(1, 10)))
_FIELD_ORDER = ('标题', '正文', '话题')
_OPAQUE = '\ufffc'
DOCX_RED_TEXT = 1


class CannotAlign(ValueError):
    pass


@dataclass
class Line:
    block: str
    offset: int
    value: str
    zone: int = 0
    blank_before: int = 0


def _read_blocks(document, blocks, excluded):
    by_id = blocks if isinstance(blocks, dict) else {b['block_id']: b for b in blocks}
    root = by_id.get(document, {})
    children = root.get('children')
    if not isinstance(children, list):
        raise CannotAlign('没有取得飞书正文顺序，请重新读取稿件。')
    seen, lines, contents = {document}, [], {}
    zone = 0
    def read(key):
        nonlocal zone
        if key in excluded:
            return
        if key in seen or key not in by_id:
            raise CannotAlign('飞书正文结构已变化，请重新读取稿件。')
        seen.add(key)
        block = by_id[key]
        kind = next((name for name in _TEXT_KINDS if name in block), None)
        if not kind:
            if 'image' not in block and 'divider' not in block:
                lines.append(Line(key, 0, _OPAQUE))
            zone += 1
            return
        elements = block[kind].get('elements', [])
        if any(not isinstance(x.get('text_run', {}).get('content'), str) for x in elements):
            lines.append(Line(key, 0, _OPAQUE))
        else:
            contents[key] = elements
            value = ''.join(x['text_run']['content'] for x in elements)
            pos = 0
            for chunk in value.split('\n'):
                lines.append(Line(key, pos, chunk, zone))
                pos += len(chunk) + 1
        for nested in block.get('children') or []:
            read(nested)
    for key in children:
        read(key)
    return lines, contents, ''.join(x.get('text_run',{}).get('content','') for x in root.get('page',{}).get('elements',[]))


def _scope_lines(lines, article):
    text = '\n'.join(line.value for line in lines)
    bounds = article_bounds(text, article)
    if bounds is None:
        raise CannotAlign('无法唯一确定最终稿对应的篇目，请从当前稿件生成最终稿。')
    start, end = bounds
    out, outside, pos = [], set(), 0
    for line in lines:
        if start <= pos and pos + len(line.value) <= end:
            out.append(line)
        elif line.value.strip():
            outside.add(line.block)
        pos += len(line.value) + 1
    if outside.intersection(line.block for line in out):
        raise CannotAlign('多篇内容共用同一个飞书段落，可将最终稿写为独立建议稿。')
    return out


def _publication_field(line):
    label, value = _field(line)
    if not label:
        tags = re.fullmatch(r'(?:必备(?:话题|标签)?|必带(?:话题|标签))\s*[:：]\s*([#＃].+)?', line)
        if tags:
            return '话题', tags[1] or ''
    return label, value


def _template_fields(lines):
    """Bound a headed manuscript without treating its brief or artwork tables as copy."""
    values = [line.value.strip() for line in lines]
    fields = [_publication_field(value) for value in values]
    titles = [i for i, (label, _) in enumerate(fields) if label == '标题']
    bodies = [i for i, (label, _) in enumerate(fields) if label == '正文']
    if not titles or len(bodies) != 1 or titles[0] >= bodies[0]:
        return None
    title, body = titles[0], bodies[0]
    first_body = next((i for i in range(body+1,len(lines)) if values[i]), None)
    # Earlier writebacks can leave the outer title placeholder empty and put
    # the active title on the first line under 正文. Accept that exact shape.
    inline_title = (len(titles) == 2 and titles[1] == first_body and fields[titles[1]][1]
                    and not fields[title][1] and not fields[body][1] and not any(values[title+1:body]))
    if len(titles) != 1 and not inline_title:
        return None
    # A plain "初稿" may be part of the text. Only recognize the trailing artwork
    # section after a terminal run of tags and a matching section heading.
    end = len(lines)
    last = ''
    for i in range(body + 1, len(lines)):
        if not values[i] or fields[i] == ('话题',''):
            continue
        if (values[i].rstrip('：:') in ('初稿', '封面/配图', '封面／配图', '配图参考', '封面参考')
                and (last.startswith(('#','＃')) or _publication_field(last)[0] == '话题')):
            end = i
            break
        last = values[i]
    # With an explicit title section, every nonblank line before 正文 is a
    # candidate title. Preserve all of them when the final draft proposes one.
    options = []
    if fields[title][1]:
        line, text = lines[title], fields[title][1]
        options.append(Line(line.block,line.offset + line.value.rindex(text),text,line.zone))
    for line in lines[title+1:body]:
        text = line.value.strip()
        if not text or _METADATA.search(text):
            continue
        if text == _OPAQUE or _publication_field(text)[0]:
            raise CannotAlign('标题区包含其他资料，无法确定备选标题范围。')
        options.append(Line(line.block,line.offset + line.value.index(text),text,line.zone))
    result = _fields(lines[body:end])
    if not inline_title:
        result['标题'] = options
    return result, end < len(lines)


def _fields(lines, *, final_copy=False):
    fields = {name: [] for name in _FIELD_ORDER}
    pending = None
    gap = 0
    first_label = next((i for i,line in enumerate(lines) if _field(
        _ARTICLE.sub('',line.value.strip(),count=1).strip())[0] in ('标题','正文')), None)
    # Project/author data before the publication fields belongs to the source document.
    for i,line in enumerate(lines):
        raw = line.value
        content = raw.strip()
        if not content:
            gap += 1
            continue
        if content == _OPAQUE:
            raise CannotAlign('这篇稿件包含表格、提及或嵌入内容，可将最终稿写为独立建议稿。')
        if first_label is not None and i < first_label:
            if final_copy:
                raise CannotAlign('最终稿在标题或正文之前还有一段未归属的文字，可写为独立建议稿。')
            continue
        start = raw.index(content)
        marker = _ARTICLE.match(content)
        if marker:
            start += marker.end()
            content = content[marker.end():]
            start += len(content) - len(content.lstrip())
            content = content.strip()
        if _METADATA.search(content):
            if final_copy:
                raise CannotAlign('最终稿包含单独的项目资料字段，请核对写回的正文。')
            pending = None
            continue
        label, value = _publication_field(content)
        if label:
            if not value:
                pending = label
                gap = 0
                continue
            start += content.rindex(value)
        else:
            label = pending or ('话题' if content.startswith(('#', '＃')) and not content.startswith('# ') else '正文')
            value = content
        pending = None
        if value:
            fields[label].append(Line(line.block, line.offset + start, value, line.zone, gap))
        gap = 0
    return fields


def _grams(text):
    return {text[i:i+2] for i in range(len(text)-1)}


def _strength(a, b):
    shared = len(a & b)
    return shared / max(1,min(len(a),len(b))) if shared >= 2 else 0.


def _split_extras(lines, left, right):
    # Keep new lines that match a later paragraph next to that paragraph.
    # A single split keeps all the intervening lines in final-draft order.
    scores = [0.]
    for line in lines:
        scores.append(scores[-1]+_strength(line,left)-_strength(line,right))
    return max(range(len(scores)),key=lambda i:(scores[i],i))


def _align_groups(old, new):
    """Monotone paragraph alignment; insertions between anchors keep final-draft order."""
    old_text = [x.value for x in old]
    new_text = [x.value for x in new]
    if old_text == new_text:
        return [[index] for index in range(len(old))]
    # Exact unchanged paragraphs partition the common (often long) case first.
    mapping = [[] for _ in old]
    for kind,i,j,k,l in SequenceMatcher(None, old_text, new_text, autojunk=False).get_opcodes():
        if kind == 'equal':
            for a,b in zip(range(i,j),range(k,l)):
                mapping[a].append(b)
        elif kind == 'insert':
            mapping[max(i-1,0)].extend(range(k,l))
        elif kind == 'replace':
            m, n = j-i, l-k
            if m == 1:
                mapping[i].extend(range(k,l))
                continue
            # Pick the best ordered text correspondences in this changed region.
            # Unrelated prose is distributed in order between the accepted anchors.
            if m*n > 200000:
                raise CannotAlign('连续重写的段落太多，无法可靠定位，可使用独立建议稿。')
            left = [_grams(t) for t in old_text[i:j]]
            right = [_grams(t) for t in new_text[k:l]]
            choices = [bytearray(n+1) for _ in range(m+1)]
            prev = [0.]*(n+1)
            for a,grams in enumerate(left,1):
                row = [0.]*(n+1)
                for b,other in enumerate(right,1):
                    score = _strength(grams,other)
                    match = prev[b-1] + score if score >= .16 else -1
                    if match >= max(prev[b],row[b-1]):
                        row[b],choices[a][b] = match,1
                    elif prev[b] >= row[b-1]:
                        row[b],choices[a][b] = prev[b],2
                    else:
                        row[b],choices[a][b] = row[b-1],3
                prev = row
            a,b = m,n
            anchors = []
            while a and b:
                move = choices[a][b]
                if move == 1:
                    a,b = a-1,b-1
                    anchors.append((i+a,k+b))
                elif move == 2:
                    a -= 1
                else:
                    b -= 1
            pa,pb = i-1,k-1
            for a,b in [*reversed(anchors),(j,l)]:
                missing = b-pb-1
                # With an image between potential destination paragraphs, a wholly
                # unrecognizable rewrite cannot be placed by proportions alone.
                if missing and a-pa-1 > 1 and old[pa+1].zone != old[a-1].zone:
                    raise CannotAlign('配图前后的几段都已重写，无法确定图文位置，可写为独立建议稿。')
                split = missing
                if a == pa+1 and pa>=i and a<j:
                    split = _split_extras(right[pb+1-k:b-k],left[pa-i],left[a-i])
                for t in range(missing):
                    if a>pa+1:
                        slot = pa+1+t*(a-pa-1)//missing
                    else:
                        slot = min(j-1,max(i,pa if t<split else a))
                    mapping[slot].append(pb+1+t)
                if a<j:
                    mapping[a].append(b)
                pa,pb = a,b
    if [index for group in mapping for index in group] != list(range(len(new))):
        raise CannotAlign('最终稿的段落顺序无法对齐，请重新生成最终稿。')
    return mapping


def _align(old, new):
    return [''.join(('\n'*(1+new[idx].blank_before) if p else '')+new[idx].value
                    for p,idx in enumerate(group)) for group in _align_groups(old, new)]


def _diff(old, new):
    """Trim identical boundaries first. Keep isolated characters inside rewrites readable."""
    lead = 0
    while lead < min(len(old),len(new)) and old[lead] == new[lead]:
        lead += 1
    tail = 0
    while tail < min(len(old),len(new))-lead and old[-1-tail] == new[-1-tail]:
        tail += 1
    a,b = old[lead:len(old)-tail],new[lead:len(new)-tail]
    matches = []
    if a and b and len(a)*len(b) <= 3000000:
        spans = SequenceMatcher(None,a,b,autojunk=False).get_matching_blocks()
        # A substantial rewrite usually shares incidental particles or short
        # nouns. Keep longer phrases as anchors to avoid a line of tiny marks.
        threshold = 4 if min(len(a),len(b))>22 and sum(m.size for m in spans)/max(len(a),len(b))<.68 else 2
        matches = [(m.a,m.b,m.size) for m in spans if m.size >= threshold]
    parts = [('equal',old[:lead])]
    i=j=0
    for x,y,n in [*matches,(len(a),len(b),0)]:
        parts.extend([('delete',a[i:x]),('insert',b[j:y]),('equal',a[x:x+n])])
        i,j=x+n,y+n
    parts.append(('equal',old[len(old)-tail:]))
    return [(kind,value) for kind,value in parts if value]


def editable_revision_parts(document, blocks, article, text):
    """Compare publication fields in the live original with their editable draft text."""
    live, elements, _ = _read_blocks(document, blocks, set())
    scope = _scope_lines(live, article)
    return publication_revision_parts(scope, text, elements)


def publication_revision_parts(scope, text, elements=None):
    elements = elements or {}
    template = _template_fields(scope)
    source = template[0] if template else _fields(scope)
    lines, offset = [], 0
    publication, _ = split_draft_materials(text)
    for line in publication.splitlines(keepends=True):
        lines.append(Line('', offset, line.rstrip('\r\n')))
        offset += len(line)
    draft = _fields(lines, final_copy=True)
    titles = source['标题']
    if len(titles) > 1:
        active = [title for title in titles if title.block not in elements
                  or not _struck_option(title, elements[title.block])]
        # The write plan preserves multiple choices and adds a new option beside them.
        proposed = draft['标题'][0].value if draft['标题'] else ''
        source['标题'] = [title for title in active if title.value == proposed][:1] if len(active) > 1 else active
    spans = []
    for field in _FIELD_ORDER:
        wanted, before = draft[field], source[field]
        if not wanted:
            if field == '话题' and before:
                spans.append((len(publication), 0, [('delete', '\n' + '\n'.join(line.value for line in before))]))
            continue
        # The write plan assigns draft lines to the original paragraphs. Use
        # that same direction so a paragraph split across lines stays one diff.
        groups = _align_groups(before, wanted) if before else [list(range(len(wanted)))]
        originals = [line.value for line in before] if before else ['']
        cursor = wanted[0].offset
        for original, indexes in zip(originals, groups):
            if not indexes:
                deleted = original+'\n' if cursor == wanted[0].offset else '\n'+original
                spans.append((cursor, 0, [('delete', deleted)]))
                continue
            group = [wanted[index] for index in indexes]
            start = group[0].offset
            cursor = group[-1].offset + len(group[-1].value)
            if any(text[left.offset+len(left.value):right.offset].strip() for left, right in zip(group, group[1:])):
                raise CannotAlign('改稿标签穿插在同一段改动中，无法把增删标记放到对应位置。')
            revised = text[start:cursor]
            if original != revised:
                spans.append((start, len(revised), _diff(original, revised)))
    parts, cursor = [], 0
    for start, length, diff in sorted(spans, key=lambda span: (span[0], span[1])):
        parts.append(dict(kind='equal', text=text[cursor:start]))
        parts.extend(dict(kind=kind, text=value) for kind, value in diff)
        cursor = start + length
    parts.append(dict(kind='equal', text=text[cursor:]))
    return [part for part in parts if part['text']]


def _render(elements, edits, *, red_insertions=False):
    raw = ''.join(e['text_run']['content'] for e in elements)
    parts, marked, accepted = [], [], []
    pos=0
    def add(kind,value):
        if not value:
            return
        if parts and parts[-1]['kind']==kind:
            parts[-1]['text'] += value
        else:
            parts.append(dict(kind=kind,text=value))
    def original(begin,end,kind):
        if begin == end:
            return
        add(kind,raw[begin:end])
        offset=0
        for element in elements:
            text = element['text_run']['content']
            stop = offset+len(text)
            if begin < stop and offset < end:
                piece = deepcopy(element)
                run = piece['text_run']
                run['content'] = text[max(begin-offset,0):min(end,stop)-offset]
                if kind=='delete':
                    run.setdefault('text_element_style',{})['strikethrough']=True
                else:
                    accepted.append(deepcopy(piece))
                marked.append(piece)
            offset=stop
    for begin,old,new in sorted(edits):
        original(pos,begin,'equal')
        pos=begin
        for kind,value in _diff(old,new):
            if kind=='insert':
                add(kind,value)
                marked.append(dict(text_run=dict(content='（'+value+'）',text_element_style=dict(text_color=DOCX_RED_TEXT))))
                run = dict(content=value)
                if red_insertions:
                    run['text_element_style'] = dict(text_color=DOCX_RED_TEXT)
                accepted.append(dict(text_run=run))
            else:
                original(pos,pos+len(value),kind)
                pos+=len(value)
    original(pos,len(raw),'equal')
    return parts, marked, accepted


def _struck_option(option, elements):
    """Native strikeout over every character explicitly removes this option from consideration."""
    start, end, pos = option.offset, option.offset + len(option.value), 0
    for element in elements:
        run = element['text_run']
        stop = pos + len(run['content'])
        if pos < end and start < stop and not (run.get('text_element_style') or {}).get('strikethrough'):
            return False
        pos = stop
    return True


def plan_revisions(document, blocks, article, draft_text, source_body, excluded_ids=(), *, red_insertions=False):
    result = dict(mode='blocked',reason='',requests=[],rows=[],count=0,covered=[],accepted={})
    try:
        live, elements, title = _read_blocks(document, blocks, set(excluded_ids))
        frozen = [Line(str(i),0,s) for i,s in enumerate(source_body.splitlines())]
        if article is None and frozen and title and frozen[0].value.strip() == title.strip():
            frozen = frozen[1:]
        live_scope, frozen_scope = _scope_lines(live, article), _scope_lines(frozen, article)
        template, captured = _template_fields(live_scope), _template_fields(frozen_scope)
        if bool(template) != bool(captured) or (template and template[1] != captured[1]):
            raise CannotAlign('飞书文档的标题、正文或配图区已经变化，请更新原稿后重新预览。')
        refs = template[0] if template else _fields(live_scope)
        expected = captured[0] if captured else _fields(frozen_scope)
        publication, _ = split_draft_materials(draft_text)
        wanted = _fields([Line('',0,s) for s in publication.splitlines()], final_copy=True)
        for name in _FIELD_ORDER:
            if [r.value for r in refs[name]] != [r.value for r in expected[name]]:
                raise CannotAlign('飞书原文与本轮使用的稿件已有差异，请先从飞书更新原稿。')
        if not refs['正文'] or not wanted['正文'] or (refs['标题'] and not wanted['标题']):
            raise CannotAlign('需要一份与原稿对应的完整改稿。')
        if len(wanted['标题'])>1 or (len(refs['标题'])>1 and not template):
            raise CannotAlign('稿件含多个标题，无法确定本轮改写的范围。')
        edits = {}
        replacements = {}
        notices = []
        if template and template[1]:
            notices.append('只修订标题、正文和话题，文末的制作资料保留原样。')
        if publication != draft_text:
            notices.append('改稿里的配图清单随完整建议版保留。')
        for name in _FIELD_ORDER:
            if name == '标题' and len(refs[name]) > 1:
                options = refs[name]
                proposed = wanted[name][0].value
                active = [o for o in options if not _struck_option(o, elements[o.block])]
                if len(active) == 1:
                    current = active[0]
                    replacements[(current.block,current.offset)] = (current,proposed)
                    notices.append(f'只核对当前标题，另外 {len(options)-1} 个已划掉的备选标题保留原样。')
                elif not active:
                    raise CannotAlign('原稿的备选标题都已划掉，请先在飞书确定要用的标题。')
                else:
                    prefix = f'原有 {len(options)} 个备选标题全部保留'
                    if proposed not in [option.value for option in active]:
                        first = active[0]
                        edits[first.block] = [(first.offset, '', proposed+'\n')]
                        notices.append(prefix+'，新标题加在首个在用标题之前。')
                    else:
                        notices.append(prefix+'，本次标题已在其中。')
                for option in options:
                    replacements.setdefault((option.block,option.offset), (option,option.value))
                continue
            if refs[name]:
                for ref,new_value in zip(refs[name],_align(refs[name],wanted[name])):
                    replacements[(ref.block,ref.offset)] = (ref,new_value)
        if wanted['话题'] and not refs['话题']:
            anchor = refs['正文'][-1]
            k = (anchor.block,anchor.offset)
            tags = '\n'.join(x.value for x in wanted['话题'])
            replacements[k] = (anchor,replacements[k][1]+'\n'+tags)
        if wanted['标题'] and not refs['标题']:
            anchor = refs['正文'][0]
            raw = ''.join(e['text_run']['content'] for e in elements[anchor.block])
            line_start = raw.rfind('\n',0,anchor.offset)+1
            editable = raw[line_start:anchor.offset].lstrip()
            if editable and _ARTICLE.match(editable):
                raise CannotAlign('原标题和篇号共用一行，无法在此处添加新标题，可写为独立建议稿。')
            edits[anchor.block] = [(line_start,'','标题：'+wanted['标题'][0].value+'\n')]
        for ref,new_value in replacements.values():
            if ref.value != new_value:
                edits.setdefault(ref.block,[]).append((ref.offset,ref.value,new_value))
        for key in edits:
            for elm in elements[key]:
                style = elm['text_run'].get('text_element_style') or {}
                if style.get('strikethrough') or style.get('background_color')==8:
                    raise CannotAlign('原文中还有未经核对的修订标记，请先在飞书核对，或写为独立建议稿。')
        rows,requests,accepted = [],[],{}
        for key,runs in elements.items():
            if key not in edits:
                continue
            parts,marked,clean = _render(runs,edits[key],red_insertions=red_insertions)
            rows.append(dict(block_id=key,segments=parts))
            requests.append(dict(block_id=key,update_text_elements=dict(elements=marked)))
            accepted[key]=clean
        return dict(mode='ready' if rows else 'unchanged',reason='',notice=''.join(notices),rows=rows,requests=requests,
                    count=len(rows),covered=list(dict.fromkeys(key for key,_ in replacements)),accepted=accepted)
    except CannotAlign as exc:
        result['reason']=str(exc)
        return result
