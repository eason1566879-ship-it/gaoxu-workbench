"""Read-only script intake using official Feishu docx and Sheets APIs."""
import json
import re
import urllib.parse
from domain import ValidationError, required, now
from script_intake import normalise_sheets, sheets_text, cell_position, column_name
from feishu_sheet_layout import cell_runs, source_merges

API = 'https://open.feishu.cn/open-apis'


def cell_text(value):
    if value is None:return ''
    if isinstance(value, (str, int, float, bool)):return str(value)
    if isinstance(value, list):return ''.join(cell_text(x) for x in value)
    if isinstance(value, dict):
        if isinstance(value.get('text'), str):return value['text']
        if isinstance(value.get('text'), dict):return str(value['text'].get('text', ''))
        if isinstance(value.get('link'), str):return value['link']
    return '[非文字单元格，请核对飞书原文]'


class ScriptReaderMixin:
    def _download_media(self, file_token, document_id, token):
        from feishu_images import download_media
        return download_media(file_token, document_id, token)

    def read_script(self, url, identity='user', sheet_id='', cell_range='', *, revision_receipts=None, include_layout=True, case_rows=False, include_comment_blocks=False):
        from delivery import document_link
        clean_url, kind, file_token = document_link(url)
        if not self.vault.get('script_enabled'):
            raise ValidationError('请在飞书连接设置中启用脚本读取，并重新授权文档和电子表格的只读权限')
        sheet_id = str(sheet_id or urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get('sheet', [''])[0])
        token = self.token(identity)
        if kind == 'wiki':
            if not self.vault.get('wiki_enabled'):raise ValidationError('请先启用知识库读取权限并重新授权')
            result = self._call(API+'/wiki/v2/spaces/get_node?'+urllib.parse.urlencode(dict(token=file_token)), token=token)
            node = result.get('data', {}).get('node', {})
            kind, file_token = node.get('obj_type'), node.get('obj_token')
        if not isinstance(file_token, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', file_token):
            raise ValidationError('飞书文档编号无效')
        source = dict(kind='feishu', url=clean_url, imported_at=now())
        if case_rows and kind != 'sheet':
            raise ValidationError('请选择飞书电子表格或指向电子表格的知识库链接。')
        if kind == 'docx':
            info = self._call(API+'/docx/v1/documents/'+file_token, token=token)
            result = self._call(API+'/docx/v1/documents/'+file_token+'/raw_content?lang=1', token=token)
            content = required(result.get('data', {}).get('content'), '飞书文档正文', 100000)
            from feishu_images import read_doc_images
            receipts = (revision_receipts or {}).get(file_token, {})
            observed = dict.fromkeys(receipts)
            comment_blocks = [] if include_comment_blocks else None
            media = read_doc_images(self, file_token, token, observed_blocks=observed, comment_blocks=comment_blocks)
            if comment_blocks is not None:
                media['comment_blocks'] = comment_blocks
            if receipts:
                from feishu_revision_service import clean_read_revisions
                content = clean_read_revisions(content, receipts, observed)
            warning = '已读取纯文本正文及可访问的配图；原始排版请核对飞书原文。'
            if media['image_errors']: warning += ' 配图未完整读取，详见本次读取范围。'
            source.update(name=info.get('data', {}).get('document', {}).get('title') or '飞书文档', warning=warning)
            return dict(content=content, sheets=[], source=source, **media)
        if kind != 'sheet':
            raise ValidationError('脚本读取支持新版飞书文档和电子表格；其他类型请导出为文件后上传')
        result = self._call(API+'/sheets/v3/spreadsheets/'+file_token+'/sheets/query', token=token)
        sheets = result.get('data', {}).get('sheets')
        if not isinstance(sheets, list) or not sheets:raise ValidationError('飞书未返回可读取的工作表')
        choices = [dict(id=s.get('sheet_id'), name=s.get('title') or '工作表') for s in sheets]
        if not sheet_id and len(sheets) > 1:return dict(choices=choices)
        selected = next((s for s in sheets if s.get('sheet_id') == (sheet_id or sheets[0].get('sheet_id'))), None)
        if not selected or not re.fullmatch(r'[A-Za-z0-9_-]+', str(selected.get('sheet_id', ''))):
            raise ValidationError('找不到选中的工作表，请重新读取工作表列表')
        sheet_id = selected['sheet_id']
        if case_rows:
            from case_sheets import read_case_rows
            return read_case_rows(self, file_token, selected, token)
        if cell_range:
            match = re.fullmatch(r'([A-Z]+[1-9][0-9]*):([A-Z]+[1-9][0-9]*)', str(cell_range).strip().upper())
            if not match:raise ValidationError('读取范围请填写 A1:D20 这样的单元格范围')
            r1, c1 = cell_position(match[1]); r2, c2 = cell_position(match[2])
        else:
            grid = selected.get('grid_properties', {})
            r1 = c1 = 1
            r2, c2 = grid.get('row_count'), grid.get('column_count')
            if type(r2) is not int or type(c2) is not int:raise ValidationError('工作表尺寸未返回，请填写读取范围')
        if not 1 <= r2-r1+1 <= 500 or not 1 <= c2-c1+1 <= 30 or r2 > 1000000 or c2 > 16384:
            raise ValidationError('每次最多读取 500 行、30 列；请填写需要审核的范围，例如 A1:D50')
        span = f'{sheet_id}!{column_name(c1)}{r1}:{column_name(c2)}{r2}'
        result = self._call(API+'/sheets/v2/spreadsheets/'+file_token+'/values/'+urllib.parse.quote(span, safe='')+'?valueRenderOption=ToString', token=token)
        values = result.get('data', {}).get('valueRange', {}).get('values')
        if not isinstance(values, list) or any(not isinstance(row, list) for row in values):raise ValidationError('飞书未返回完整的单元格内容，本次未导入')
        if len(values)>r2-r1+1 or any(len(row)>c2-c1+1 for row in values):raise ValidationError('飞书返回内容超出所选范围，本次未导入')
        rows = [[cell_text(cell) for cell in row] for row in values]
        layout = {}
        if include_layout:
            layout, missing = self._sheet_layout(file_token, selected, rows, r1, c1, r2, c2, token)
            if missing:
                source['layout_partial'] = ','.join(sorted(missing))
        tables = normalise_sheets([dict(name=selected.get('title') or '工作表', rows=rows, layout=layout, start_row=r1, start_col=c1)])
        source.update(name=selected.get('title') or '飞书表格', sheet_id=sheet_id, range=span,
                      requested_range=span.split('!', 1)[1] if cell_range else '',
                      warning='表格按所选范围显示。完整配色和配图可查看飞书原表。')
        return dict(content=sheets_text(tables), sheets=tables, source=source)

    def _request_sheet_display(self, file_token, payload, token):
        url = API+'/sheet_ai/v2/spreadsheets/'+file_token+'/tools/invoke_read'
        return self._call(url,'POST',payload,token=token)

    def _read_sheet_display(self, file_token, sheet_id, area, tool, token):
        # Same two read-only display tools as the bundled Feishu CLI.
        inputs = dict(excel_id=file_token,sheet_id=sheet_id)
        if tool == 'get_cell_ranges':
            inputs.update(ranges=[area],include_styles=True,cell_limit=15000,max_chars=1000000)
        elif tool == 'get_sheet_structure':
            inputs.update(range=area,info_type='row_heights_column_widths')
        else:
            raise ValueError('Unknown worksheet display tool')
        payload = dict(tool_name=tool,input=json.dumps(inputs))
        try:
            reply = self._request_sheet_display(file_token,payload,token)
            data = reply.get('data')
            output = data.get('output') if isinstance(data,dict) else None
            return json.loads(output) if isinstance(output,str) else output
        except (ValidationError,ValueError):
            return None

    def _sheet_layout(self, file_token, selected, rows, r1, c1, r2, c2, token):
        from feishu_native_styles import native_cells_layout, native_dimensions_layout
        missing = set()
        sheet_id = selected['sheet_id']
        if not selected.get('merges'):
            try:
                # The v3 sheet list can omit merge information. The metadata API
                # includes the original spans for workbooks read through wiki links.
                meta = self._call(API+'/sheets/v2/spreadsheets/'+file_token+'/metainfo',token=token).get('data',{})
                info = next((s for s in meta.get('sheets',[]) if s.get('sheetId')==sheet_id),None)
                if info is not None:
                    selected = info
                elif 'merges' not in selected:
                    missing.add('merges')
            except ValidationError:
                missing.add('merges')
        merges = source_merges(selected, rows, r1, c1, r2, c2)
        used = [(i,j) for i,row in enumerate(rows) for j,text in enumerate(row) if text.strip()]
        layout = {'merges':merges} if merges else {}
        if not used:
            return layout, missing
        height = max(i for i,j in used)+1
        width = max(j for i,j in used)+1
        if merges:
            height = max(height,max(r+h for r,c,h,w in merges))
            width = max(width,max(c+w for r,c,h,w in merges))
        area = f'{column_name(c1)}{r1}:{column_name(c1+width-1)}{r1+height-1}'
        output = self._read_sheet_display(file_token,sheet_id,area,'get_cell_ranges',token)
        native = native_cells_layout(output,r1,c1,rows)
        if native is None:
            missing.add('cells')
        elif native:
            layout['cells'] = native
        dimensions = None
        if output is not None:
            structure = self._read_sheet_display(file_token,sheet_id,area,'get_sheet_structure',token)
            dimensions = native_dimensions_layout(structure,r1,c1,rows,sheet_id)
        if dimensions is None:
            missing.update(('widths','heights'))
        else:
            layout.update(dimensions)
        # The text-only API also works on old connections and keeps dates,
        # mentions and formulas identical to earlier local revisions. Enrich only
        # matching text with formatting from the second, bounded read.
        span = f'{sheet_id}!{area}'
        path = API+'/sheets/v2/spreadsheets/'+file_token+'/values/'+urllib.parse.quote(span,safe='')
        try:
            response = self._call(path+'?valueRenderOption=FormattedValue',token=token)
        except ValidationError:
            missing.add('cells')
            return layout, missing
        rich = response.get('data',{}).get('valueRange',{}).get('values')
        cells = layout.get('cells',{})
        if isinstance(rich,list):
            for i,row in enumerate(rich[:height]):
                if not isinstance(row,list):
                    continue
                for j,value in enumerate(row[:min(width,len(rows[i]))]):
                    if isinstance(value,(list,dict)) and (runs := cell_runs(value,rows[i][j])):
                        cells.setdefault(f'{i},{j}',{})['runs'] = runs
        if cells:
            layout['cells'] = cells
        return layout, missing
