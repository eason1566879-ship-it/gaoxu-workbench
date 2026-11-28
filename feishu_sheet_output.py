"""Write a reviewed video script to a separate worksheet in its source workbook."""
import re
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit

from delivery import document_link
from domain import Conflict, ValidationError
from feishu_scripts import API, cell_text
from feishu_sheet_layout import cell_runs
from script_intake import MAX_COLS, MAX_ROWS, column_name


INSERT_COLOR = '#D93025'


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValidationError('飞书未返回有效的表格编号，请重新读取原表')
    return value


def _shape(height, width):
    if (type(height) is not int or type(width) is not int or
            not 1 <= height <= MAX_ROWS or not 1 <= width <= MAX_COLS):
        raise ValidationError('每份脚本最多可写入 500 行、30 列')


def canonical_cell(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        raise ValidationError('脚本单元格格式不正确')
    runs = []
    for run in value:
        if (not isinstance(run, dict) or run.get('kind') not in ('equal', 'insert', 'delete')
                or not isinstance(run.get('text'), str)):
            raise ValidationError('脚本修订标记格式不正确')
        if not run['text']:
            continue
        if runs and runs[-1]['kind'] == run['kind']:
            runs[-1]['text'] += run['text']
        else:
            runs.append(dict(kind=run['kind'], text=run['text']))
    if not runs:
        return ''
    if len(runs) == 1 and runs[0]['kind'] == 'equal':
        return runs[0]['text']
    return runs


def _encode_cell(cell):
    # Explicit text keeps model output such as "=A1", "001" and dates literal.
    if isinstance(cell, str):
        runs = [dict(text=cell, kind='equal')]
    else:
        runs = cell
    if sum(len(run['text']) for run in runs) > 50000:
        raise ValidationError('单元格内容超过飞书的 50,000 字符上限')
    segments = []
    for run in runs:
        segment = dict(type='text', text=run['text'])
        if run['kind'] == 'delete':
            segment['segmentStyle'] = dict(strikeThrough=True)
        elif run['kind'] == 'insert':
            segment['segmentStyle'] = dict(foreColor=INSERT_COLOR)
        segments.append(segment)
    if not cell:
        return ''
    return segments[0] if len(segments) == 1 else segments


def _decode_cell(cell):
    if cell is None:
        return ''
    if isinstance(cell, str):
        return cell
    segments = cell if isinstance(cell, list) else [cell]
    if any(not isinstance(s, str) and not (
            isinstance(s, dict) and s.get('type', 'text') == 'text' and isinstance(s.get('text'), str)
    ) for s in segments):
        raise Conflict('结果工作表里已有其他内容，请到飞书核对')
    display = cell_text(cell)
    styles = cell_runs(cell, display)
    if not styles:
        return display
    return canonical_cell([dict(text=run['text'], kind=(
        'delete' if run.get('strike') else 'insert' if run.get('color') == INSERT_COLOR else 'equal'
    )) for run in styles])


def open_sheet(reader, source, identity='user'):
    url = source.get('url')
    clean, kind, workbook = document_link(url)
    tab_id = _identifier(source.get('sheet_id') or parse_qs(urlsplit(url).query).get('sheet', [''])[0])
    token = reader.token(identity)
    if kind == 'wiki':
        reply = reader._call(API + '/wiki/v2/spaces/get_node?' + urlencode(dict(token=workbook)), token=token)
        node = reply.get('data', {}).get('node', {})
        kind, workbook = node.get('obj_type'), node.get('obj_token')
    if kind != 'sheet':
        raise ValidationError('这份稿件关联的飞书页面当前不是电子表格')
    area = source.get('range') or ''
    if '!' in area:
        prefix, area = area.split('!', 1)
        if prefix != tab_id:
            raise Conflict('稿件的工作表与导入范围已不一致，请从飞书更新')
    return SheetOutput(reader, _identifier(workbook), tab_id, clean, source.get('requested_range', area), identity, token)


class SheetOutput:
    def __init__(self, reader, workbook, tab_id, url, area, identity, token):
        self.reader = reader
        self.workbook = workbook
        self.sheet_id = tab_id
        self.url = url
        self.area = area
        self.identity = identity
        self.token = token
        self.base = API + '/sheets/v2/spreadsheets/' + workbook + '/'

    def read_source(self):
        # Check the same values and selection as intake. No formatting is needed to detect text changes.
        origin = urlsplit(self.url)
        direct = urlunsplit((origin.scheme, origin.netloc, '/sheets/' + self.workbook, '', ''))
        result = self.reader.read_script(direct, self.identity, self.sheet_id, self.area, include_layout=False)
        return result['sheets'][0]

    def url_for(self, tab_id):
        return self.url + '?' + urlencode(dict(sheet=_identifier(tab_id)))

    def _tabs(self):
        path = API + '/sheets/v3/spreadsheets/' + self.workbook + '/sheets/query'
        sheets = self.reader._call(path, token=self.token).get('data', {}).get('sheets')
        if not isinstance(sheets, list) or not all(isinstance(sheet, dict) for sheet in sheets):
            raise ValidationError('飞书未返回工作表列表')
        return sheets

    def find_tab(self, title):
        matches = [t for t in self._tabs() if t.get('title') == title]
        if len(matches) > 1:
            raise Conflict('飞书有多个同名工作表，请核对写入位置')
        return _identifier(matches[0].get('sheet_id')) if matches else None

    def _write(self, operation, payload):
        if hasattr(self.reader, '_sheet_write_request'):
            reply = self.reader._sheet_write_request(self.workbook, operation, payload, self.token)
        else:
            method = 'PUT' if operation == 'values' else 'POST'
            reply = self.reader._call(self.base + operation, method, payload, token=self.token)
        if not isinstance(reply, dict) or not isinstance(reply.get('data'), dict):
            raise ValidationError('飞书未返回写回结果，请重试以核对工作表')
        return reply['data']

    def create_tab(self, title):
        sheets = self._tabs()
        if any(sheet.get('title') == title for sheet in sheets):
            raise Conflict('该名称的工作表已存在，请重试以核对写入记录')
        properties = dict(title=title, index=len(sheets))
        data = self._write('sheets_batch_update', dict(requests=[dict(addSheet=dict(properties=properties))]))
        replies = data.get('replies')
        if not isinstance(replies, list) or len(replies) != 1 or not isinstance(replies[0], dict):
            raise ValidationError('飞书未确认新工作表，请重试以核对写入记录')
        props = replies[0].get('addSheet', {}).get('properties', {})
        tab_id = _identifier(props.get('sheetId'))
        if props.get('title') != title or any(t.get('sheet_id') == tab_id for t in sheets):
            raise Conflict('飞书返回的工作表与预期不一致，请核对写入位置')
        return tab_id

    def _dimensions(self, tab_id):
        if _identifier(tab_id) == self.sheet_id:
            raise Conflict('需要单独的结果工作表，请保留原表')
        sheet = next((s for s in self._tabs() if s.get('sheet_id') == tab_id), None)
        if not sheet:
            raise Conflict('在飞书中找不到本次生成的结果工作表')
        dimensions = sheet.get('grid_properties') or {}
        h, w = dimensions.get('row_count'), dimensions.get('column_count')
        if type(h) is not int or h < 1 or type(w) is not int or w < 1:
            raise ValidationError('飞书未返回结果工作表的有效尺寸')
        return h, w

    def read_grid(self, tab_id, height, width):
        _shape(height, width)
        h, w = self._dimensions(tab_id)
        h, w = min(h, height), min(w, width)
        span = f'{tab_id}!A1:{column_name(w)}{h}'
        result = self.reader._call(self.base + 'values/' + quote(span, safe='') +
                                   '?valueRenderOption=FormattedValue', token=self.token)
        value_range = result.get('data', {}).get('valueRange', {})
        values = value_range.get('values')
        # The v2 read API uses an explicitly empty range for a new blank worksheet.
        if values is None and value_range.get('range') == '':
            values = []
        if not isinstance(values, list) or len(values) > h or any(
                not isinstance(row, list) or len(row) > w for row in values):
            raise ValidationError('飞书未返回可核对的结果工作表内容')
        grid = [[''] * width for _ in range(height)]
        for i, row in enumerate(values):
            for j, value in enumerate(row):
                grid[i][j] = _decode_cell(value)
        return grid

    def write_grid(self, tab_id, grid):
        if not isinstance(grid, list) or not grid or not isinstance(grid[0], list):
            raise ValidationError('没有可写入的脚本表格')
        height, width = len(grid), len(grid[0])
        _shape(height, width)
        if any(not isinstance(row, list) or len(row) != width for row in grid):
            raise ValidationError('脚本表格的行列未对齐')
        expected = [[canonical_cell(cell) for cell in row] for row in grid]
        values = [[_encode_cell(cell) for cell in row] for row in expected]
        before = self.read_grid(tab_id, height, width)
        if before == expected:
            return
        if any(any(row) for row in before):
            raise Conflict('结果工作表中已有不同内容，请到飞书核对')
        rows, cols = self._dimensions(tab_id)
        for axis, count in [('ROWS', height - rows), ('COLUMNS', width - cols)]:
            if count > 0:
                self._write('dimension_range', dict(dimension=dict(sheetId=tab_id, majorDimension=axis, length=count)))
        span = f'{tab_id}!A1:{column_name(width)}{height}'
        self._write('values', dict(valueRange=dict(range=span, values=values)))
        if self.read_grid(tab_id, height, width) != expected:
            raise Conflict('飞书返回的内容或修订样式与预览不同，请到结果工作表核对')

    def original_cells(self, edits):
        if not edits:
            return {}
        positions={}
        for item in edits:
            match=re.fullmatch(r'([A-Z]+)([1-9][0-9]*)',item['address'])
            if not match:
                raise ValidationError('改稿中有无法定位的单元格')
            col=0
            for ch in match[1]:
                col=col*26+ord(ch)-64
            positions[item['address']]=(int(match[2]),col)
        top,left=map(min,zip(*positions.values()))
        bottom,right=map(max,zip(*positions.values()))
        span=f'{self.sheet_id}!{column_name(left)}{top}:{column_name(right)}{bottom}'
        reply=self.reader._call(self.base+'values/'+quote(span,safe='')+'?valueRenderOption=Formula',token=self.token)
        values=reply['data']['valueRange'].get('values') or []
        result={}
        for address,(row,col) in positions.items():
            line=values[row-top] if row-top<len(values) else []
            value=line[col-left] if line and col-left<len(line) else None
            if isinstance(value,str) and value.startswith('='):
                raise Conflict(address+' 是公式，无法作为稿件文字改写。')
            result[address]=_decode_cell(value)
        return result

    def update_original(self, pending, mode):
        ranges=[dict(range=self.sheet_id+'!'+item['address']+':'+item['address'],
                     values=[[_encode_cell(canonical_cell(item[mode]))]]) for item in pending]
        if ranges:
            self._write('values_batch_update',dict(valueRanges=ranges))
