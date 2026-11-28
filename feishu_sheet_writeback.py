"""Preview and apply a reply to matched text cells of the original worksheet."""
import hashlib
import json
import threading
from copy import deepcopy

from domain import Conflict, ValidationError
from sheet_manuscript import manuscript


# Serialize local confirmations targeting the same remote sheet.
_WRITE_LOCKS = [threading.Lock() for _ in range(32)]


def _hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def _values(sheet):
    rows = []
    for row in sheet['rows']:
        cells = list(row)
        while cells and not cells[-1]:
            cells.pop()
        rows.append(cells)
    while rows and not rows[-1]:
        rows.pop()
    return [sheet.get('start_row',1),sheet.get('start_col',1),rows]


def sheet_writeback(server,data,snapshot,source,identity,generated,apply):
    from feishu_sheet_output import open_sheet
    store = server.store
    tables = snapshot['version']['package'].get('sheets') or []
    if len(tables)!=1:
        raise ValidationError('没有本轮所选工作表的原稿快照，请先从飞书更新。')
    sheet = tables[0]
    base = dict(title=sheet['name'],url=source['url'],identity=identity,source_type='sheet',
                rows=[],paragraphs=[],generated_version=generated['number'] if generated else None)
    if generated:
        reply = generated['body']
    else:
        with store.db() as c:
            row = c.execute("SELECT content FROM run_steps WHERE run_id=? AND stage='审核对话' ORDER BY rowid DESC LIMIT 1",
                            (data['run_id'],)).fetchone()
        reply = row[0] if row else ''
    try:
        result = manuscript(sheet,reply,'完整稿' if generated else snapshot.get('instruction') or '')
    except ValidationError as exc:
        if apply:
            raise
        return dict(base, revision_id=None, revision=None, suggestion=None,reason=str(exc))
    connector = server.feishu
    reader = connector.api.client if connector.mode=='api' else connector.reader if connector.mode=='cli' else connector.manual
    client = open_sheet(reader,source,identity)
    from feishu_sheet_output import canonical_cell
    from script_intake import column_name
    base['url']=client.url_for(client.sheet_id)
    edits=result.get('edits')
    if edits is None:
        reason='分镜行列或稿件字段无法与原表逐格对应。请先按原表的镜头和列整理改稿。'
        if apply:
            raise Conflict(reason)
        return dict(base,revision_id=None,revision=dict(mode='blocked',reason=reason),
                    suggestion=dict(mode='blocked',reason=reason,heading='完整建议版',table=result['table']))
    method=data.get('write_mode')
    lock=_WRITE_LOCKS[hash((client.workbook,client.sheet_id)) % len(_WRITE_LOCKS)]
    with lock:
        live=deepcopy(client.read_source())
        # Mask only the cells that this reply can change, then compare every other cell.
        original={e['address']:e['before'] for e in edits}
        for i,line in enumerate(live['rows'],live.get('start_row',1)):
            for j in range(len(line)):
                address=column_name(live.get('start_col',1)+j)+str(i)
                if address in original:
                    line[j]=original[address]
        if _values(live)!=_values(sheet):
            raise Conflict('飞书原表已变化，请先从飞书更新后再预览。')
        current=client.original_cells(edits)
        for item in edits:
            allowed=[item['before'],canonical_cell(item['revision']),item['suggestion']]
            if current[item['address']] not in allowed:
                raise Conflict(item['address']+' 的内容已变化，请先从飞书更新。')
        revision_id=_hash([client.workbook,client.sheet_id,_values(sheet),current])
        views={}
        for kind in ('revision','suggestion'):
            pending=[e for e in edits if current[e['address']]!=canonical_cell(e[kind])]
            plan=_hash(['original',client.workbook,client.sheet_id,data['run_id'],kind,edits])
            notice='将在原工作表「'+sheet['name']+'」更新 '+str(len(pending))+' 个单元格。' if pending else '原工作表已是这个版本。'
            if apply and method==kind:
                if data.get('confirmed') is not True or (pending and data.get('revision_id')!=revision_id) or data.get('plan_id')!=plan:
                    raise Conflict('请重新预览原工作表，再确认写回。')
                with store.db() as c:
                    from feishu_annotations import _review_context
                    _review_context(store,c,data['script_id'],data['run_id'])
                client.update_original(pending,kind)
                checked=client.original_cells(edits)
                if any(checked[e['address']]!=canonical_cell(e[kind]) for e in edits):
                    raise Conflict('飞书回读与预览不一致，请重新预览。')
                with store.db(True) as c:
                    c.execute("""INSERT OR REPLACE INTO feishu_sheet_writes
                        (run_id,mode,workbook,source_tab,title,output_tab,plan,completed) VALUES(?,?,?,?,?,?,?,1)""",
                        (data['run_id'],'original_'+kind,client.workbook,client.sheet_id,sheet['name'],client.sheet_id,plan))
                return dict(written=len(pending),already=int(not pending),url=base['url'],title=sheet['name'])
            view=dict(mode=('ready' if kind=='revision' else 'update') if pending else 'unchanged',
                      plan_id=plan,notice=notice,url=base['url'])
            if kind=='revision':
                view.update(count=len(pending),paragraphs=result['paragraphs'])
            else:
                view.update(heading='完整建议版',table=result['table'],text='')
            views[kind]=view
        if apply:
            raise ValidationError('请选择修订版或完整建议版')
        return dict(base,revision_id=revision_id,**views)
