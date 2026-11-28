"""A publication revision is a complete note, including references to immutable media."""
import json
import re
from collections import Counter
from domain import ValidationError,required

TEXT_FIELDS={'publish_title':200,'body':100000,'cover_text':3000,'transcript':100000,'subtitles':100000,'visual_notes':20000}

# Include ASCII URI path parentheses and IPv6 hosts. Chinese parenthetical notes
# and sentence punctuation belong to the adjoining manuscript text.
_URL = re.compile(r'''https?://(?:[^\s<>"\\，。；：！？、（）【】《》「」『』“”‘’\[\]()]|\[[0-9a-f:.%]+\]|(?a:\([\w./%~=:?&+,$#;@!-]*\)))+''', re.I)

def map_links(text, replacement):
    def redact(match):
        raw = match.group()
        url = raw.rstrip('.,;:!?')
        return replacement(url) + raw[len(url):]
    return _URL.sub(redact, text)

def sheet_cell_for_model(cell):
    links = {}
    def mark(url):
        number = len(links) + 1
        key = f'[原链接{number}]'
        while key in cell or key in links:
            number += 1
            key = f'[原链接{number}]'
        links[key] = url
        return key
    return map_links(cell, mark), links

def without_sheet_layout(value):
    """Keep worksheet presentation in local revisions, outside model context and SDK tools."""
    if isinstance(value, list):
        return [without_sheet_layout(item) for item in value]
    if isinstance(value, dict):
        is_sheet = 'name' in value and 'rows' in value
        return {key:without_sheet_layout(item) for key,item in value.items() if key!='layout' or not is_sheet}
    return value

def sheet_package_for_model(package):
    from script_intake import sheets_text
    sheets = [dict(sheet, rows=[[sheet_cell_for_model(cell)[0] for cell in row] for row in sheet['rows']])
              for sheet in without_sheet_layout(package['sheets'])]
    return dict(package, sheets=sheets, body=sheets_text(sheets))

_LINK_MARKER = re.compile(r'\[(?:原链接\d+|稿件链接\d+|链接已省略)\]')
REWRITE_FIELDS = ('publish_title','body','cover_text','tags','visual_notes')

def note_for_rewrite(package):
    """Give editable note fields unique, locally reversible link markers."""
    visible = dict(package)
    links = {}
    reserved = set(_LINK_MARKER.findall(json.dumps(package, ensure_ascii=False)))
    number = 0
    def mark(url):
        nonlocal number
        while True:
            number += 1
            marker = f'[稿件链接{number}]'
            if marker not in reserved:
                links[marker] = url
                return marker
    for field in REWRITE_FIELDS:
        if field == 'tags':
            visible[field] = [map_links(tag, mark) for tag in package[field]]
        elif field != 'body' or not package.get('sheets'):
            visible[field] = map_links(package[field], mark)
    if package.get('sheets'):
        visible = sheet_package_for_model(visible)
    return visible, links

def restore_field_links(before, after, links):
    if not isinstance(after,str):
        raise ValidationError('改稿字段应为文本，原版本已保留。')
    if Counter(_LINK_MARKER.findall(before)) != Counter(_LINK_MARKER.findall(after)) or _URL.search(after):
        raise ValidationError('改稿中的链接或原有占位文字与原字段不一致，原版本已保留。请保留每个链接标记或手动改稿。')
    return _LINK_MARKER.sub(lambda match: links.get(match.group(), match.group()), after)

def restore_note_fields(visible, links, changes):
    result = dict(changes)
    for field in REWRITE_FIELDS:
        if field not in changes:
            continue
        if field != 'tags':
            result[field] = restore_field_links(visible[field], changes[field], links)
            continue
        tags = changes[field]
        if not isinstance(tags,list) or any(not isinstance(tag,str) for tag in tags):
            raise ValidationError('改稿话题应为文字列表，原版本已保留。')
        restore_field_links('\n'.join(visible[field]), '\n'.join(tags), links)
        result[field] = [_LINK_MARKER.sub(lambda m: links.get(m.group(),m.group()), tag) for tag in tags]
        # Normalising tags merges duplicates. That must never erase a restored link.
        seen = set()
        for tag in result[field]:
            cleaned = tag.strip().lstrip('#')
            if cleaned in seen and (_URL.search(cleaned) or _LINK_MARKER.search(cleaned)):
                raise ValidationError('改稿合并了带链接的话题，原版本已保留。')
            seen.add(cleaned)
    return result

def normalise_package(value, fallback_title='', fallback_body=''):
    if not isinstance(value,dict):raise ValidationError('整篇笔记格式不正确')
    result={}
    for name,limit in TEXT_FIELDS.items():
        default=fallback_title if name=='publish_title' else fallback_body if name=='body' else ''
        text=value.get(name,default)
        if not isinstance(text,str) or len(text)>limit:raise ValidationError(f'{name} 应为文本，最多 {limit:,} 字符')
        result[name]=text.strip()
    if 'sheets' in value:
        from script_intake import normalise_sheets, sheets_text
        result['sheets']=normalise_sheets(value['sheets'])
        if result['sheets']:result['body']=sheets_text(result['sheets'])
    if value.get('source'):
        source=value['source']
        if not isinstance(source,dict) or source.get('kind') not in ('paste','file','feishu'):raise ValidationError('稿件来源格式不正确')
        result['source']={k:str(source[k])[:2000] for k in ('kind','name','url','imported_at','warning','range','requested_range','sheet_id','file_id','image_file_id','image_count','image_total','image_missing','image_status','media_hash') if k in source}
        if source['kind']=='feishu' and isinstance(source.get('layout_partial'),str):
            missing = source['layout_partial'].split(',')
            if missing==['1'] or all(part in ('merges','cells','widths','heights') for part in missing):
                result['source']['layout_partial'] = ','.join(sorted(set(missing)))
        if source.get('url'):
            from delivery import document_link
            result['source']['url']=document_link(source['url'])[0]
        if source.get('xlsx_scope') in ('selected','visible-cells'):
            result['source']['xlsx_scope'] = source['xlsx_scope']
            if source.get('xlsx_scope_key'):
                result['source']['xlsx_scope_key'] = str(source['xlsx_scope_key'])[:64]
            if source.get('xlsx_hidden_axes') is True:
                result['source']['xlsx_hidden_axes'] = True
            for field in ('xlsx_included_hidden','xlsx_included_axes'):
                included = source.get(field,[])
                if not isinstance(included,list) or len(included)>3000 or any(not isinstance(name,str) or len(name)>150 for name in included):
                    raise ValidationError('工作表范围清单无效，请重新读取文件')
                if included:
                    result['source'][field] = included
        if 'xlsx_image_indices' in source:
            indexes = source['xlsx_image_indices']
            if not isinstance(indexes,list) or len(indexes)>3000 or any(type(i) is not int or not 0<=i<3000 for i in indexes):
                raise ValidationError('工作表配图范围无效，请重新读取文件')
            result['source']['xlsx_image_indices'] = indexes
    result['body']=required(result['body'],'正文或脚本文案')
    kind=value.get('content_type','script')
    if kind not in ('script','image','video'):raise ValidationError('内容形式请选择脚本、图文或视频')
    result['content_type']=kind
    tags=value.get('tags',[])
    if isinstance(tags,str):tags=tags.replace('，',',').replace('#',',').split(',')
    if not isinstance(tags,list) or len(tags)>30 or any(not isinstance(t,str) or len(t)>100 for t in tags):raise ValidationError('话题标签最多 30 个，每个不超过 100 字符')
    result['tags']=list(dict.fromkeys(t.strip().lstrip('#') for t in tags if t.strip().lstrip('#')))
    ids=value.get('asset_ids',[])
    if not isinstance(ids,list) or len(ids)>32 or any(not isinstance(x,str) for x in ids):raise ValidationError('素材引用格式不正确或数量超过 32 个')
    result['asset_ids']=list(dict.fromkeys(ids))
    return result

def package_text(package):
    labels={'publish_title':'发布标题','body':'正文','cover_text':'封面文字','transcript':'口播原文','subtitles':'字幕','visual_notes':'画面备注'}
    return '\n\n'.join(f'{label}：\n{package.get(name,"")}' for name,label in labels.items())+'\n\n话题：'+ ' '.join(package.get('tags',[]))


def apply_sheet_rewrite(package, changes):
    """Apply anchored cell edits to a copy, keeping every sheet, row and original coordinate."""
    from script_intake import cell_position
    editable_fields = {'publish_title', 'cover_text', 'tags', 'visual_notes'}
    if not isinstance(changes, dict) or set(changes) - (editable_fields | {'cell_edits'}):
        raise ValidationError('表格改稿格式不正确，原版本已保留')
    edits = changes.get('cell_edits')
    if not isinstance(edits, list):
        raise ValidationError('表格改稿缺少单元格修改清单，原版本已保留')
    sheets = [dict(sheet, rows=[row.copy() for row in sheet['rows']]) for sheet in package['sheets']]
    seen = set()
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {'sheet', 'cell', 'before', 'after'}:
            raise ValidationError('单元格修改需要工作表序号、坐标、原文及新文')
        index = edit['sheet']
        if type(index) is not int or not 1 <= index <= len(sheets) or not isinstance(edit['cell'], str):
            raise ValidationError('工作表序号或坐标无效')
        sheet = sheets[index - 1]
        row, col = cell_position(edit['cell'])
        row -= sheet['start_row']
        col -= sheet['start_col']
        if not (0 <= row < len(sheet['rows']) and 0 <= col < len(sheet['rows'][row])):
            raise ValidationError('改稿坐标超出原表范围，原版本已保留')
        key = (index, row, col)
        visible, links = sheet_cell_for_model(sheet['rows'][row][col])
        if key in seen or visible != edit['before'] or not isinstance(edit['after'], str):
            raise ValidationError('修改重复、单元格原文不匹配或新文无效，原版本已保留')
        seen.add(key)
        sheet['rows'][row][col] = restore_field_links(visible, edit['after'], links)
    result = dict(package, sheets=sheets)
    result.update({key: changes[key] for key in editable_fields if key in changes})
    return normalise_package(result)

def coverage(package,media,vision=False,has_transcript=False):
    visuals=[m for m in media if m['kind'] in ('cover','image','video_frame')]
    videos=[m for m in media if m['kind']=='video']
    gaps=[]
    source=package.get('source',{})
    if source.get('image_status')=='partial':
        missing=source.get('image_missing')
        gaps.append((f'飞书原文第 {missing} 张配图未读取。' if missing else '飞书配图未完整读取。')
                    +'本轮配图按当前工作台可见素材编号，未读到的图片尚未核验。')
    if package['content_type']=='image' and not any(m['kind']=='image' for m in media):gaps.append('未提供正文配图')
    if visuals and not vision:gaps.append('模型未开启图片输入，本次不包含实际图片检查')
    if package['content_type']=='video':
        if not videos:gaps.append('未提供视频文件')
        if not has_transcript and not package.get('transcript'):gaps.append('没有口播转写，音频内容未核验；字幕不等于实际口播')
        gaps.append('视频画面仅按时间抽帧检查，未采样片段、连续动作与背景音乐版权需人工确认' if vision else '视频画面尚未检查；采样帧未发送给模型，全部视频画面需人工确认')
    return dict(vision_enabled=bool(vision),visuals_available=len(visuals),visuals_sent=len(visuals) if vision else 0,
                sampled_timestamps=[m['metadata'].get('timestamp') for m in visuals if m['kind']=='video_frame'],
                transcript_present=bool(has_transcript or package.get('transcript')),gaps=gaps,
                basis='仅说明本轮已提供素材的实际审核范围；是否需要补充素材以本轮要求和审阅阶段为准')
