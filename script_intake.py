"""Bounded, loss-aware script imports with spreadsheet coordinates and presentation."""
import csv
import hashlib
import io
import json
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from itertools import islice
from domain import ValidationError, required, now
from feedback_ai import decode_text_file, extract_text, word_text
from xlsx_display import BUILTINS, display_number
from sheet_layout import normalise_layout, theme_colors, cell_styles, worksheet_layout, rich_runs, string_value

NS = {'x': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
MAX_ROWS, MAX_COLS = 500, 30


def column_name(index):
    out = ''
    while index:
        index, remainder = divmod(index - 1, 26)
        out = chr(65 + remainder) + out
    return out


def cell_position(ref):
    match = re.fullmatch(r'([A-Z]+)([1-9][0-9]*)', ref or '')
    if not match:
        raise ValidationError('表格单元格坐标无效')
    col = 0
    for ch in match[1]:
        col = col * 26 + ord(ch) - 64
    return int(match[2]), col


def normalise_sheets(sheets):
    if not isinstance(sheets, list) or len(sheets) > 10:
        raise ValidationError('每次最多读取 10 个工作表')
    clean = []
    size = 0
    for sheet in sheets:
        if not isinstance(sheet, dict):
            raise ValidationError('工作表格式不正确')
        name = required(sheet.get('name'), '工作表名称', 150)
        grid = sheet.get('rows')
        if not isinstance(grid, list) or not grid or len(grid) > MAX_ROWS:
            raise ValidationError('每个工作表支持 1–500 行，请缩小范围')
        rows = []
        for row in grid:
            if not isinstance(row, list) or len(row) > MAX_COLS:
                raise ValidationError('每个工作表最多 30 列，请缩小范围')
            if any(not isinstance(cell, str) or len(cell) > 20000 for cell in row):
                raise ValidationError('单元格须为文本，且不超过 20,000 字符')
            size += sum(len(cell) for cell in row)
            rows.append(list(row))
        width = max(map(len, rows), default=0)
        if not width or not any(cell.strip() for row in rows for cell in row):
            raise ValidationError('工作表中没有可读文字')
        start_row, start_col = sheet.get('start_row', 1), sheet.get('start_col', 1)
        if type(start_row) is not int or type(start_col) is not int or not 1 <= start_row <= 1000000 or not 1 <= start_col <= 16384:
            raise ValidationError('工作表起始坐标不正确')
        table = dict(name=name,rows=[row + ['']*(width-len(row)) for row in rows],start_row=start_row,start_col=start_col)
        if layout := normalise_layout(sheet.get('layout'),table['rows']):
            table['layout'] = layout
        clean.append(table)
    if size > 80000:
        raise ValidationError('表格文字过多，请拆分脚本后再导入')
    return clean


def sheets_text(sheets):
    parts = []
    for sheet in sheets:
        parts.append('[工作表：' + sheet['name'] + ']')
        for i, row in enumerate(sheet['rows'], sheet.get('start_row', 1)):
            cells = [f'{column_name(j)}{i}：{value}' for j, value in enumerate(row, sheet.get('start_col', 1)) if value]
            if cells:
                parts.append(' | '.join(cells))
    return required('\n'.join(parts), '表格内容', 100000)


def related_parts(archive, part):
    folder, name = posixpath.split(part)
    rels = posixpath.join(folder, '_rels', name+'.rels')
    if rels not in archive.namelist():
        return []
    return [(rel.get('Id'),rel.get('Type','').rsplit('/',1)[-1],posixpath.normpath(posixpath.join(folder,rel.get('Target',''))).lstrip('/'))
            for rel in ET.fromstring(archive.read(rels)) if rel.get('TargetMode') != 'External']


@dataclass
class HiddenCells:
    rows: set
    columns: list

    @classmethod
    def read(cls, sheet):
        rows = {int(row.attrib['r']) for row in sheet.findall('x:sheetData/x:row', NS) if row.get('hidden') in ('1','true')}
        columns = [(int(col.attrib['min']),int(col.attrib['max'])) for col in sheet.findall('x:cols/x:col', NS) if col.get('hidden') in ('1','true')]
        return cls(rows, sorted(columns))

    def contains(self, row, col):
        return row in self.rows or any(start <= col <= end for start,end in self.columns)

    def drawing_images(self, archive, drawing):
        links = {rid:path for rid,kind,path in related_parts(archive,drawing) if kind=='image'}
        if not self.rows and not self.columns:
            return set(links.values())
        visible = set()
        for anchor in ET.fromstring(archive.read(drawing)):
            start = anchor.find('{*}from')
            if start is None:
                continue
            end = anchor.find('{*}to')
            if end is None:
                end = start
            r,c = int(start.findtext('{*}row'))+1, int(start.findtext('{*}col'))+1
            r2,c2 = int(end.findtext('{*}row'))+1, int(end.findtext('{*}col'))+1
            if any(r<=row<=r2 for row in self.rows) or any(a<=c2 and b>=c for a,b in self.columns):
                continue
            for image in anchor.findall('.//{*}blip'):
                rid = image.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
                if rid in links:
                    visible.add(links[rid])
        return visible


def xlsx_data(blob, include_hidden, include_axes=()):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        entries = z.infolist()
        if len(entries) > 3000 or sum(e.file_size for e in entries) > 30000000:
            raise ValidationError('文档解压后过大，请拆分后上传')
        def xml(path):
            if z.getinfo(path).file_size > 5000000:
                raise ValidationError('工作表数据过大，请拆分后上传')
            return ET.fromstring(z.read(path))
        theme = {}
        if 'xl/theme/theme1.xml' in z.namelist():
            try:
                theme = theme_colors(xml('xl/theme/theme1.xml'))
            except (ET.ParseError, ValidationError):
                pass  # An unavailable color theme does not change cell values.
        shared,shared_runs = [],{}
        if 'xl/sharedStrings.xml' in z.namelist():
            for i,e in enumerate(xml('xl/sharedStrings.xml').findall('x:si', NS)):
                shared.append(string_value(e))
                if runs := rich_runs(e,theme):
                    shared_runs[i] = runs
        targets = {r.get('Id'): r.get('Target', '') for r in xml('xl/_rels/workbook.xml.rels') if r.get('TargetMode') != 'External'}
        book = xml('xl/workbook.xml')
        props = book.find('x:workbookPr',NS)
        date1904 = props is not None and props.get('date1904') in ('1','true')
        styles, presentation = [],[]
        if 'xl/styles.xml' in z.namelist():
            style_xml = xml('xl/styles.xml')
            presentation = cell_styles(style_xml,theme)
            formats = dict(BUILTINS)
            formats.update((int(e.get('numFmtId')), e.get('formatCode','')) for e in style_xml.findall('x:numFmts/x:numFmt',NS))
            styles = [formats.get(int(e.get('numFmtId','0')), '') for e in style_xml.findall('x:cellXfs/x:xf',NS)]
        sheets, selected_paths, unsupported, hidden_axes = [], {}, [], {}
        legacy_display_changed = False
        all_sheets = book.findall('.//x:sheet',NS)
        hidden = [s.get('name','') for s in all_sheets if s.get('state','visible') != 'visible']
        if not isinstance(include_hidden, list) or any(not isinstance(n,str) or n not in hidden for n in include_hidden):
            raise ValidationError('所选隐藏工作表已变化，请重新选择')
        for sheet in all_sheets:
            sheet_name = sheet.get('name','工作表')
            if sheet_name in hidden and sheet_name not in include_hidden:
                continue
            target = targets.get(sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'), '')
            path = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/' + target)
            if not path.startswith('xl/worksheets/'):
                raise ValidationError('工作簿包含不支持的工作表类型，请另存为普通 XLSX')
            sheet_xml = xml(path)
            mask = HiddenCells.read(sheet_xml)
            if mask.rows or mask.columns:
                hidden_axes[sheet_name] = [sorted(mask.rows),mask.columns]
                if sheet_name in include_axes:
                    mask = HiddenCells(set(),[])
            selected_paths[path] = (mask, sheet_name)
            cells = {}; height = width = 0
            for cell in sheet_xml.findall('.//x:sheetData/x:row/x:c', NS):
                if (mask.rows or mask.columns) and mask.contains(*cell_position(cell.get('r'))):
                    continue
                value = cell.findtext('x:v', '', NS)
                if cell.get('t') == 's':
                    index = int(value)
                    if index < 0 or index >= len(shared):
                        raise ValidationError('工作簿字符串索引无效')
                    value = shared[index]
                elif cell.get('t') == 'inlineStr':
                    value = string_value(cell.find('x:is', NS))
                elif cell.get('t','n') == 'n' and value:
                    index = int(cell.get('s','0'))
                    pattern = styles[index] if 0 <= index < len(styles) else ('General' if index==0 else '')
                    raw = value
                    value, supported = display_number(value,pattern,date1904)
                    legacy_display_changed |= value != raw or not supported
                    if not supported:
                        if len(unsupported) < 5:
                            unsupported.append(f"{sheet_name} {cell.get('r','')}")
                        value += ' [原始数值，显示格式请核对原件]'
                elif cell.get('t') == 'b' and value in ('0','1'):
                    value = 'TRUE' if value=='1' else 'FALSE'
                formula = cell.findtext('x:f', '', NS)
                if formula:
                    value += f' [公式：{formula}；缓存值，未重新计算]'
                if not value:
                    continue
                row, col = cell_position(cell.get('r'))
                if row > MAX_ROWS or col > MAX_COLS:
                    raise ValidationError('有效单元格超出 500 行 / 30 列，请拆分后上传')
                cells[row, col] = value; height = max(height, row); width = max(width, col)
            if cells:
                layout,height,width = worksheet_layout(sheet_xml,presentation,shared_runs,theme,height,width,mask,
                                                        cell_position,MAX_ROWS,MAX_COLS)
                sheets.append(dict(name=sheet_name,layout=layout,rows=[[cells.get((r,c),'') for c in range(1,width+1)] for r in range(1,height+1)]))
        if any(name not in hidden_axes for name in include_axes):
            raise ValidationError('要纳入的隐藏行列已变化，请重新核对工作表')
        if not sheets and not (set(hidden)-set(include_hidden)) and not (set(hidden_axes)-set(include_axes)):
            raise ValidationError('工作簿所选范围没有可读文字，请检查原件后重新上传')
        comments, images = {}, set()
        for path,(mask,sheet_name) in selected_paths.items():
            for _,kind,part in related_parts(z,path):
                if kind=='comments':
                    comments[part] = (mask, sheet_name)
                elif kind=='drawing':
                    images.update(mask.drawing_images(z,part))
        return normalise_sheets(sheets), hidden, comments, images, unsupported, legacy_display_changed, hidden_axes


def excel_context_boundary(c, script_id, number):
    """Find the first version in the uninterrupted current Excel selection."""
    versions = c.execute("""SELECT v.id, json_extract(p.payload,'$.source.kind') AS kind,
                   json_extract(p.payload,'$.source.name') AS name,
                   json_extract(p.payload,'$.source.xlsx_scope') AS policy,
                   json_extract(p.payload,'$.source.xlsx_scope_key') AS scope
            FROM versions v LEFT JOIN version_packages p ON p.version_id=v.id
            WHERE v.script_id=? AND v.number<=? ORDER BY v.number DESC""",(script_id,number))
    first = scope = None
    for row in versions:
        excel = row['kind']=='file' and (row['name'] or '').lower().endswith('.xlsx')
        candidate = (row['scope'] if row['policy']=='visible-cells' and row['scope'] else row['id']) if excel else None
        if first is not None and candidate != scope:
            return first
        first,scope = row['id'],candidate
    return first if scope is not None else None


def check_legacy_excel(c, package, *, subject='当前稿件', current=None):
    source = package.get('source') or {}
    if source.get('kind')!='file' or not source.get('name','').lower().endswith('.xlsx'):
        return
    target = (current or {}).get('source') or {}
    def check_reference(included):
        if target.get('kind')!='file' or not target.get('name','').lower().endswith('.xlsx'):
            return
        if target.get('xlsx_scope_key') and target['xlsx_scope_key']==source.get('xlsx_scope_key'):
            return
        allowed = {s['name'] for s in current.get('sheets',[])} | set(target.get('xlsx_included_hidden',[]))
        prior_axes=set(source.get('xlsx_included_axes',[]))
        if set(included)-allowed or prior_axes-set(target.get('xlsx_included_axes',[])) or target.get('xlsx_hidden_axes'):
            remedy = '请登记范围一致的客户批准版本' if subject=='客户批准的拍摄基准' else '请用核对后的版本建立反馈轮次，或先单独审当前稿'
            raise ValidationError(f'{subject}与当前 Excel 的可见范围不一致。为避免带入已排除的资料，{remedy}。')
    if source.get('xlsx_scope')=='visible-cells':
        check_reference(source.get('xlsx_included_hidden',[]))
        return
    original = c.execute('SELECT content FROM review_files WHERE id=?',(source.get('file_id'),)).fetchone()
    if original:
        try:
            _, hidden, _, _, _, changed, axes = xlsx_data(original['content'], [])
            if source.get('xlsx_scope')=='selected':
                included = hidden if 'xlsx_image_indices' not in source else [s['name'] for s in package.get('sheets',[]) if s['name'] in hidden]
                if included:
                    *_,axes = xlsx_data(original['content'],included)
                compatible = not axes
            elif not hidden and not changed and not axes:
                included,compatible = [],True
            else:
                compatible = False
        except (ValidationError, ValueError, KeyError, IndexError, zipfile.BadZipFile, ET.ParseError):
            compatible = False
        if compatible:
            check_reference(included)
            return
    reason = {'当前稿件':'再保存新版审稿', '客户批准的拍摄基准':'并重新登记客户批准的版本', '所选反馈轮次的来源稿':'用已核对的版本建立新轮次，或先单独审当前稿'}[subject]
    raise ValidationError(f'{subject}来自尚未核对范围的旧版 Excel。请用“更新此稿”重新上传原件，在预览中核对隐藏表、行列、日期、比例和编号，{reason}。可通过“原件”下载留档文件。')


def import_script(name, blob, include_hidden=None, include_axes=None):
    name = required(name, '文件名称', 255).replace('\\', '/').split('/')[-1]
    if not blob or len(blob) > 20000000:
        raise ValidationError('请上传非空且不超过 20 MB 的文件')
    try:
        sheets, hidden, unsupported = [], [], []
        image_indexes = None
        is_excel = name.lower().endswith('.xlsx')
        if is_excel:
            include_axes = [] if include_axes is None else include_axes
            if not isinstance(include_axes,list) or any(not isinstance(n,str) for n in include_axes):
                raise ValidationError('请选择需要纳入隐藏行列的工作表')
            sheets, hidden, selected_comments, selected_images, unsupported, _, axes = xlsx_data(blob,include_hidden if include_hidden is not None else [],include_axes)
        elif name.lower().endswith('.csv'):
            reader = csv.reader(io.StringIO(decode_text_file(blob), newline=''))
            try:
                grid = list(islice(reader, MAX_ROWS + 1))
            except csv.Error as error:
                raise ValidationError('CSV 无法读取，请检查分列格式和单元格长度。') from error
            sheets = normalise_sheets([dict(name=name, rows=grid)])
        content = sheets_text(sheets) if sheets else ('' if is_excel else extract_text(name, blob))
        comments = []
        word_extras = []
        image_count = 0
        media_hash = ''
        if name.lower().endswith(('.docx', '.xlsx')):
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                # Both extractors already enforce archive decompression limits.
                if name.lower().endswith('.docx'):
                    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
                    document = ET.fromstring(z.read('word/document.xml'))
                    content = word_text(document)
                    references = {node.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id') for kind in ('header','footer') for node in document.findall('.//w:'+kind+'Reference',ns)}
                    included = set()
                    for rid,kind,path in related_parts(z,'word/document.xml'):
                        if kind not in ('header','footer') or rid not in references or path in included:
                            continue
                        included.add(path)
                        if z.getinfo(path).file_size > 5000000:
                            raise ValidationError('文档单个数据区过大，请拆分')
                        extra = word_text(ET.fromstring(z.read(path)))
                        if extra:
                            label = '页眉' if kind=='header' else '页脚'
                            content += '\n\n['+label+']\n'+extra
                            if label not in word_extras:
                                word_extras.append(label)
                    content = required(content,'文件中的可读文字',100000)
                    if 'word/comments.xml' in z.namelist():
                        for comment in ET.fromstring(z.read('word/comments.xml')).findall('w:comment', ns):
                            comments.append(dict(external_id=comment.get('{'+ns['w']+'}id', ''), author=comment.get('{'+ns['w']+'}author', ''), text=word_text(comment), location='Word 批注（具体位置请核对原件）', resolved=False))
                else:
                    for path in z.namelist():
                        if path in selected_comments:
                            mask,sheet_name = selected_comments[path]
                            root = ET.fromstring(z.read(path))
                            authors = [author.text or '' for author in root.findall('x:authors/x:author',NS)]
                            for comment in root.findall('.//x:comment', NS):
                                if mask.contains(*cell_position(comment.get('ref'))):
                                    continue
                                author_id = comment.get('authorId','')
                                author = authors[int(author_id)] if author_id.isdigit() and int(author_id)<len(authors) else ''
                                comments.append(dict(external_id=path+':'+comment.get('ref', ''), text=''.join(t.text or '' for t in comment.findall('.//x:t', NS)), location=sheet_name+'!'+comment.get('ref', ''), author=author, resolved=False))
                images = [path for path in z.namelist() if path.startswith(('word/media/', 'xl/media/')) and path.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.webp'))]
                if is_excel:
                    images = sorted(images)
                    image_indexes = [i for i,name in enumerate(images) if name in selected_images]
                    images = [images[i] for i in image_indexes]
                image_count = len(images)
                if images:
                    digest = hashlib.sha256()
                    for path in sorted(images):
                        digest.update(path.encode()); digest.update(z.read(path))
                    media_hash = digest.hexdigest()
        warning = '已读取单元格文字与位置。' if sheets else ('已提取正文，请在原件中核对排版。' if name.lower().endswith('.docx') else '')
        if is_excel:
            warning += ' 表格视图呈现可读取的原表版式，公式使用文件中的缓存值。'
        if word_extras:
            warning += ' 已读取'+ '、'.join(word_extras)+'文字，列在正文末尾供核对。'
        if comments:
            warning += ' 已读取批注。确认接稿后，批注将作为待核对的来源意见留存。'
        if image_count:
            warning += f' 原件中有 {image_count} 张内嵌图片，接入后显示在稿件中，开启图片输入时一并送审。'
        if unsupported:
            warning += ' 部分数值格式无法还原，请核对原件：'+'、'.join(unsupported)+'。'
        source = dict(kind='file', name=name, imported_at=now(), warning=warning, image_count=str(image_count), media_hash=media_hash)
        if is_excel:
            source['xlsx_scope'] = 'visible-cells'
            source['xlsx_included_hidden'] = sorted(include_hidden or [])
            source['xlsx_included_axes'] = sorted(include_axes)
            scope = [sorted(s['name'] for s in sheets), sorted(hidden), axes, source['xlsx_included_axes']]
            source['xlsx_scope_key'] = hashlib.sha256(json.dumps(scope,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            if set(axes)-set(include_axes):
                source['xlsx_hidden_axes'] = True
                source['warning'] += ' 已排除未勾选的隐藏行列、对应批注及相关图片。'
            if include_axes:
                source['warning'] += ' 已按勾选纳入指定工作表的隐藏行列、对应批注及相关图片。'
        if image_indexes is not None:
            source['xlsx_image_indices'] = image_indexes
        if is_excel and set(hidden)-set(include_hidden or []):
            source['warning'] += f' 已按选择排除 {len(set(hidden)-set(include_hidden or []))} 张隐藏工作表。'
        result = dict(content=content, sheets=sheets, comments=comments, source=source)
        if is_excel and axes:
            result['hidden_axes'] = axes
            result['included_axes'] = include_axes
        if hidden:
            result['hidden_sheets'] = hidden
            result['included_hidden'] = include_hidden or []
        return result
    except (ValueError, KeyError, IndexError, zipfile.BadZipFile, ET.ParseError, UnicodeError):
        raise ValidationError('无法读取文件，请使用有效的 TXT、MD、CSV、DOCX 或 XLSX 文件') from None
