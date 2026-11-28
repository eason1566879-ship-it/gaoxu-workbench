"""Map a finished storyboard table to the source worksheet, retaining untouched script fields."""
import re
from collections import Counter
from difflib import SequenceMatcher

from domain import ValidationError
from feishu_revision_diff import _diff
from script_intake import column_name, MAX_ROWS, MAX_COLS


_NAMES = {
    '画面内容': ('画面', '镜头画面', '画面描述', '画面说明', '拍摄画面'),
    '字幕内容': ('口播', '口播内容', '台词', '口播文案', '旁白', '口播台词', '字幕'),
    '时长': ('时间', '时间段', '时间轴', '时间码'),
    '花字': ('屏幕花字', '花字内容'),
    '镜号': ('编号', '镜头序号', '镜头号', '序号'),
    '标题': ('发布标题', '笔记标题'),
    '文案': ('发布文案', '正文', '笔记正文'),
    '话题': ('话题标签', '标签'),
    '拍摄背景拍摄服装': ('拍摄背景服装',),
}
_COLUMNS = {'画面内容', '字幕内容', '时长', '花字', '镜号', '景别', '画面参考', '运镜', '镜头', '分镜'}
_META = {'标题','文案','话题','预计时长','拍摄背景拍摄服装','拍摄背景','拍摄服装','封面文案','封面文字'}


def _name(text):
    key = re.sub(r'[\s/／·、：:*#]+', '', text)
    for name, aliases in _NAMES.items():
        if key in aliases:
            return name
    return key


def _cell(text):
    return re.sub(r'<br\s*/?>', '\n', text.strip(), flags=re.I).replace(r'\|', '|').strip()


def _table_row(line):
    escaped = re.split(r'(?<!\\)\|', line.strip().strip('|'))
    return [_cell(s) for s in escaped]


def parse_reply(reply):
    lines = reply.splitlines()
    starts = [i-1 for i in range(1,len(lines)) if '|' in lines[i-1] and '|' in lines[i]
              and all(re.fullmatch(r':?-{2,}:?',v) for v in _table_row(lines[i]))]
    if len(starts) != 1:
        raise ValidationError('需要一份完整分镜表。请整理最终稿后再写回。')
    start = starts[0]
    headers = _table_row(lines[start])
    if not 1 <= len(headers) <= MAX_COLS or any(not h for h in headers) or len(set(map(_name,headers))) != len(headers):
        raise ValidationError('分镜表的列名为空或重复，请整理出列名清楚的最终稿。')
    rows = []
    for line in lines[start+2:]:
        if '|' not in line or not line.strip():
            break
        row = _table_row(line)
        if len(row) != len(headers):
            raise ValidationError('分镜表的列数不一致，请整理最终稿后再写回。')
        rows.append(row)
    if not 1 <= len(rows) <= MAX_ROWS:
        raise ValidationError('本次回复没有可写回的分镜，或已超过工作表行数上限。')
    fields = {}
    current = None
    # Presentation outside the final table can contain a lead-in and editorial notes.
    for line in lines[:start]:
        line = line.strip()
        if not line:
            continue
        label, sep, text = re.sub(r'^#{1,6}\s+','',line).replace('**','').partition('：')
        if not sep:
            label, sep, text = label.partition(':')
        label = label.strip()
        if _name(label) in _META:
            current = _name(label)
            fields[current] = [label, text.strip()]
        elif line.startswith(('**','# ')) and not line.startswith(('#话题','#标签')):
            current = None
        elif current:
            fields[current][1] = (fields[current][1]+'\n'+line).strip()
    return list(fields.values()),headers,rows


def _source(sheet, headers):
    grid = sheet['rows']
    names = list(map(_name,headers))
    candidates = []
    for index, row in enumerate(grid):
        keys = list(map(_name,row))
        matching = set(keys) & set(names)
        if len(matching & _COLUMNS) >= 2:
            candidates.append((len(matching),index,keys))
    if not candidates:
        return None
    high = max(item[0] for item in candidates)
    best = [c for c in candidates if c[0] == high]
    if len(best) != 1:
        return None
    _, head, keys = best[0]
    counts = Counter(key for key in keys if key)
    if any(count != 1 for count in counts.values()):
        return None
    originals = []
    for row in grid[head+1:]:
        if not any(str(v).strip() for v in row):
            break
        originals.append(row)
    fields = {}
    for i,row in enumerate(grid[:head]):
        cells = [(j,v) for j,v in enumerate(row) if v.strip()]
        if len(cells) == 2 and _name(cells[0][1]) in _META:
            key = _name(cells[0][1])
            if key in fields:
                return None
            fields[key] = (cells[0][1], cells[1][1],i,cells[1][0])
    return grid[head],keys,head,originals,fields


def _get(row, col):
    return row[col] if col is not None and col<len(row) else ''


def _marked(before,after):
    parts = [dict(kind=k,text=t) for k,t in _diff(before,after)]
    return parts, [dict(kind=p['kind'],text='（'+p['text']+'）' if p['kind']=='insert' else p['text']) for p in parts]


def _prepare(sheet,reply,instruction):
    fields, headers, rows = parse_reply(reply)
    layout = _source(sheet,headers)
    if not layout:
        if len(set(map(_name,headers)) & _COLUMNS)<2:
            raise ValidationError('这条回复没有可识别的分镜稿，请整理最终稿后再写回。')
    elif len(rows)<len(layout[3]):
        from annotation_drafts import final_draft_request
        full = final_draft_request(instruction) or re.search(r'整篇|整支|整条|完整|全稿|全文|合并镜头|删[除掉].{0,8}(?:分镜|镜头)',instruction)
        if not full:
            raise ValidationError(f'本次回复只有 {len(rows)} 个分镜，原稿有 {len(layout[3])} 个。请整理完整最终稿后再写回。')
    return fields,headers,rows,layout


def has_sheet_manuscript(sheet,reply,instruction):
    if '|' not in reply:
        return False
    try:
        _prepare(sheet,reply,instruction)
    except ValidationError:
        return False
    return True


def manuscript(sheet, reply, instruction=''):
    fields,headers,rows,layout = _prepare(sheet,reply,instruction)
    if not layout:
        clean = fields + [headers] + rows
        return dict(table=dict(fields=fields,headers=headers,rows=rows),clean=clean,marked=None,
                    reason='原表和改稿的分镜列无法唯一对应，可以写回完整建议版。')
    source_headers, keys, head, originals, old_fields = layout
    cols = list(map(_name, headers))
    common = [keys.index(name) if name in keys else None for name in cols]
    old_rows = [[_get(row,c) for c in common] for row in originals]
    # Pair equal shots first, then changed shots in narrative order.
    pairs = []
    for tag,a,b,c,d in SequenceMatcher(None,list(map(tuple,old_rows)),list(map(tuple,rows)),autojunk=False).get_opcodes():
        for offset in range(max(b-a,d-c)):
            pairs.append((a+offset if a+offset<b else None, c+offset if c+offset<d else None))
    meta = dict((_name(label),[label,value]) for label,value in fields)
    for key,(label,value,_,_) in old_fields.items():
        meta.setdefault(key, [label,value])
    extras = [j for j,key in enumerate(keys) if key and key not in cols and any(_get(row,j).strip() for row in originals)]
    columns = common+extras
    table_headers = headers + [source_headers[j] for j in extras]
    if len(table_headers)>MAX_COLS:
        raise ValidationError('合并原稿与改稿后列数过多，请收窄分镜表范围。')
    clean_rows, marked_rows, paragraphs, edits = [], [], [], []
    def change(before,after,label):
        if before == after:
            return after
        parts,cell = _marked(before,after)
        paragraphs.append(dict(label=label,parts=parts))
        edits.append(dict(address=label.split(' · ')[0],before=before,revision=cell,suggestion=after))
        return cell
    def address(i,j):
        return column_name(sheet.get('start_col',1)+j)+str(sheet.get('start_row',1)+i)
    marked_fields = []
    for key,(label,value) in meta.items():
        old = old_fields.get(key)
        where = address(old[2],old[3])+' · ' if old else ''
        marked_fields.append([label,change(old[1] if old else '',value,where+label)])
    for old,new in pairs:
        src = originals[old] if old is not None else []
        before = [_get(src,j) for j in columns]
        after = rows[new]+[_get(src,j) for j in extras] if new is not None else ['']*len(before)
        marked_row = []
        for j,(a,b) in enumerate(zip(before,after)):
            ref = columns[j]
            where = address(head+1+old,ref) if old is not None and ref is not None else '新增'
            marked_row.append(change(a,b,where+' · '+table_headers[j]))
        marked_rows.append(marked_row)
        if new is not None:
            clean_rows.append(after)
    table_fields = list(meta.values())
    clean = table_fields+[table_headers]+clean_rows
    marked = marked_fields+[table_headers]+marked_rows
    if max(len(marked),len(clean))>MAX_ROWS or any(len(v)>48000 for row in clean for v in row):
        raise ValidationError('这份改稿超出工作表可写入的范围。')
    return dict(table=dict(fields=table_fields,headers=table_headers,rows=clean_rows),clean=clean,
                marked=marked,paragraphs=paragraphs,reason='',
                edits=edits if len(rows)==len(originals) and all(a==b for a,b in pairs)
                    and all(c is not None for c in common) and all(k in old_fields for k in meta) else None)
