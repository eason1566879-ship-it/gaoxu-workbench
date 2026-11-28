"""Read a project's Feishu rejection log and version its local case records."""
import json
import re
from urllib.parse import quote

from delivery import document_link
from domain import Conflict, ValidationError, now
from feishu_scripts import API, cell_text
from script_intake import column_name


def read_case_rows(client, workbook, sheet, token):
    grid = sheet.get('grid_properties', {})
    height, width = grid.get('row_count'), grid.get('column_count')
    if type(height) is not int or type(width) is not int or min(height,width) < 1:
        raise ValidationError('未读到卡审工作表尺寸，请重新选择工作表。')
    sheet_id = sheet['sheet_id']
    rows = []
    revision = None
    # Feishu grids include allocated blank rows. Read successive windows even
    # after a blank window so a later record cannot be silently missed.
    width = min(width, 30)
    for first in range(1, height + 1, 200):
        last = min(first + 199, height)
        area = f'{sheet_id}!A{first}:{column_name(width)}{last}'
        result = client._call(API+'/sheets/v2/spreadsheets/'+workbook+'/values/'+quote(area,safe='')+'?valueRenderOption=ToString',token=token)
        page = result.get('data',{})
        stamp = page.get('revision')
        if revision is not None and stamp is not None and stamp != revision:
            raise Conflict('读取期间飞书表已被修改，请重新点击更新。')
        if stamp is not None:
            revision = stamp
        values = page.get('valueRange',{}).get('values')
        if not isinstance(values,list) or len(values)>last-first+1:
            raise ValidationError('飞书未完整返回卡审表，本次更新未保存。')
        for number, row in enumerate(values, first):
            if not isinstance(row,list) or len(row)>width:
                raise ValidationError('卡审表返回了无效的行，本次更新未保存。')
            cells = [cell_text(cell).strip() for cell in row]
            if any(cells):
                rows.append((number,cells))
    return dict(workbook=workbook,sheet_id=sheet_id,name=sheet.get('title') or sheet_id,rows=rows)


def parse_records(rows, url):
    if not rows:
        raise ValidationError('卡审表为空，请先填写表头。')
    _, header = rows[0]
    columns = {}
    for i,label in enumerate(header):
        columns.setdefault(re.sub(r'\s+', '', label).lower(), []).append(i)
    reasons = columns.get('卡审原因',[]) or columns.get('退回原因',[])
    if not reasons or not {'序号','笔记id'} & columns.keys():
        raise ValidationError('首个非空行须有“卡审原因”或“退回原因”，以及“序号”或“笔记ID”。请检查工作表和前 30 列。')
    records, skipped = {}, []
    for number,row in rows[1:]:
        def at(i):
            return row[i] if i < len(row) else ''
        def field(*names):
            return next((at(i) for name in names for i in columns.get(name,[]) if at(i)), '')
        serial, note = field('序号'), field('笔记id')
        reason = at(reasons[-1]) or at(reasons[0])
        original = field('问题原文','卡审原文','原文') or at(reasons[0])
        if not (serial or note) or not reason:
            skipped.append(number)
            continue
        key = '序号/'+serial if serial else '笔记/'+note
        if key in records:
            raise ValidationError(f'第 {number} 行的 {key} 重复。请为每条记录填写唯一且固定的序号。')
        creator,scene,form = field('达人','达人名称'),field('笔记细分场景','场景'),field('笔记形式','内容形式')
        evidence = '\n'.join(k+'：'+v for k,v in [('序号',serial),('记录日期',field('记录日期')),('达人',creator),
            ('笔记ID',note),('场景',scene),('笔记形式',form)] if v)
        records[key] = (note, dict(title=' · '.join(filter(None,[creator,reason]))[:150],original=original or reason,
            reason=reason,revised=field('修改反馈','参考改法','修改建议'),evidence=evidence,
            occurred_at=field('记录日期'),source_url=url,trigger_terms=[t for t in (scene,form) if t and len(t)<=100]))
    return records,skipped


def sync_project_sheet(store, feishu, request):
    pid = request.get('project_id')
    with store.db() as db:
        store.one(db,'projects',pid)
        saved = db.execute('SELECT * FROM project_case_sheets WHERE project_id=?',(pid,)).fetchone()
    binding = [saved['url'],saved['sheet_id']] if saved else []
    if request.get('expected_binding') != binding:
        raise Conflict('这个项目绑定的工作表已变化，请刷新项目页后再操作。')
    url = request.get('url') or (saved and saved['url'])
    clean,kind,_ = document_link(url)
    if kind not in ('sheet','wiki'):
        raise ValidationError('请粘贴飞书电子表格链接。')
    sheet_id = request.get('sheet_id','') if request.get('url') else (saved and saved['sheet_id'])
    result = feishu.read_script(url,'user',sheet_id or '',case_rows=True)
    if 'choices' in result:
        return result
    sheet_id, workbook = result['sheet_id'], result['workbook']
    records, skipped = parse_records(result['rows'], clean+'?sheet='+quote(sheet_id))
    if not records and skipped:
        raise ValidationError(f'没有可收录记录，请检查第 {skipped[0]} 行的序号、笔记ID和卡审原因。')
    added = changed = unchanged = 0
    with store.db(True) as db:
        store.one(db,'projects',pid)
        current_binding = db.execute('SELECT url,sheet_id FROM project_case_sheets WHERE project_id=?',(pid,)).fetchone()
        if (list(current_binding) if current_binding else []) != binding:
            raise Conflict('读取期间项目绑定已变化，请刷新后再操作。')
        if request.get('removal') in ('preview','apply'):
            if not saved or request.get('url') or skipped:
                raise ValidationError('请先绑定表格并补齐缺少编号或原因的行，再同步移除。')
            removed=[]
            for item in db.execute('''SELECT r.row_key,r.case_id,v.id version_id,v.payload FROM case_sheet_rows r
                    JOIN review_cases c ON c.id=r.case_id JOIN case_versions v ON v.id=c.current_version_id
                    WHERE r.project_id=? AND r.workbook=? AND r.sheet_id=? ORDER BY r.row_key''',(pid,workbook,sheet_id)):
                payload=json.loads(item['payload'])
                if item['row_key'] not in records and payload['enabled']:
                    removed.append(dict(id=item['case_id'],version=item['version_id'],title=payload['title'],key=item['row_key']))
            if request['removal']=='preview':
                return dict(removed=removed)
            if request.get('expected_removed')!=removed:
                raise Conflict('待移除记录发生变化，请重新预览。')
            for item in removed:
                payload=json.loads(store.one(db,'case_versions',item['version'])['payload'])
                store._save_case(db,item['id'],dict(payload,project_id=pid,enabled=False,base_version_id=item['version']))
            return dict(count=len(removed))
        for key,(note,fields) in records.items():
            identity = (pid,workbook,sheet_id,key)
            old = db.execute('SELECT * FROM case_sheet_rows WHERE project_id=? AND workbook=? AND sheet_id=? AND row_key=?',identity).fetchone()
            baseline = json.dumps(dict(note=note,fields=fields),ensure_ascii=False)
            if old:
                prior = json.loads(old['baseline'])
                if prior['note'] and note and prior['note'] != note:
                    raise Conflict(f'{key} 的笔记ID发生变化，请核对飞书表中是否重复使用了序号。')
                if prior['fields'] == fields and prior['note']==note:
                    unchanged += 1
                    continue
                case_id = old['case_id']
                case = store.one(db,'review_cases',case_id)
                current = json.loads(store.one(db,'case_versions',case['current_version_id'])['payload'])
                for field,value in fields.items():
                    previous = prior['fields'][field]
                    if value != previous:
                        if current[field] not in (value,previous):
                            raise Conflict(f'{key} 在本地和飞书均有修改，请先核对两处内容后再更新。')
                        current[field] = value
                store._save_case(db,case_id,dict(current,project_id=pid))
                db.execute('UPDATE case_sheet_rows SET baseline=? WHERE case_id=?',(baseline,case_id))
                changed += 1
            else:
                case = store._save_case(db,None,dict(fields,project_id=pid,confirmed=True,location='other',outcome='needs_changes'))
                db.execute('INSERT INTO case_sheet_rows VALUES (?,?,?,?,?,?)',(*identity,case['id'],baseline))
                added += 1
        db.execute('INSERT OR REPLACE INTO project_case_sheets VALUES (?,?,?,?,?)',(pid,clean,sheet_id,result['name'],now()))
    return dict(added=added,updated=changed,unchanged=unchanged,skipped=skipped)
