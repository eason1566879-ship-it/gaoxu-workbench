"""Read presentation metadata for a selected spreadsheet rectangle."""
import colorsys
import math
import re


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else 0
    except (ValueError, TypeError, OverflowError):
        return 0


def clean_style(style):
    if not isinstance(style, dict):
        return {}
    out = {}
    for key in ('bg','color'):
        if isinstance(style.get(key),str) and re.fullmatch(r'#[0-9a-fA-F]{6}',style[key]):
            out[key] = style[key].upper()
    for key in ('bold','strike'):
        if style.get(key) is True:
            out[key] = True
    for key, choices in (('align',('left','center','right')), ('valign',('top','middle','bottom'))):
        if style.get(key) in choices:
            out[key] = style[key]
    return out


def normalise_layout(raw, rows):
    if not isinstance(raw, dict):
        return {}
    h,w = len(rows),len(rows[0])
    out = {}
    for key,limit in (('widths',w),('heights',h)):
        data = raw.get(key)
        if isinstance(data, dict):
            sizes = {str(i):round(min(px,4096)) for i in range(limit)
                     if (px := _number(data.get(str(i),data.get(i)))) >= 1}
            if sizes:
                out[key] = sizes
    merges, occupied = [],set()
    for entry in raw.get('merges',[]) if isinstance(raw.get('merges'),list) else []:
        if not isinstance(entry,(list,tuple)) or len(entry)!=4 or not all(type(n) is int for n in entry):
            continue
        r,c,rh,cw = entry
        if not (0<=r<h and 0<=c<w and 1<=rh<=h-r and 1<=cw<=w-c) or rh*cw==1:
            continue
        region = [(i,j) for i in range(r,r+rh) for j in range(c,c+cw)]
        if occupied.intersection(region) or any(rows[i][j] for i,j in region[1:]):
            continue
        merges.append(list(entry))
        occupied.update(region)
    if merges:
        out['merges'] = merges
    cells = {}
    for coord,style in raw.get('cells',{}).items() if isinstance(raw.get('cells'),dict) else ():
        match = re.fullmatch(r'(\d{1,3}),(\d{1,2})',coord) if isinstance(coord,str) else None
        if not match or not isinstance(style,dict):
            continue
        r,c = map(int,match.groups())
        if r>=h or c>=w:
            continue
        clean = clean_style(style)
        runs = style.get('runs')
        if isinstance(runs,list) and runs and all(isinstance(s,dict) and isinstance(s.get('text'),str) for s in runs):
            if ''.join(s['text'] for s in runs)==rows[r][c]:
                clean['runs'] = [dict(clean_style(s),text=s['text']) for s in runs if s['text']]
        if clean:
            cells[f'{r},{c}'] = clean
    if cells:
        out['cells'] = cells
    return out


def _color(element, theme):
    if element is None:
        return None
    raw = element.get('rgb','')
    if not raw and element.get('theme','').isdigit():
        raw = theme.get(int(element.get('theme')),'')
    if not re.fullmatch(r'(?:[0-9A-Fa-f]{2})?[0-9A-Fa-f]{6}',raw):
        return None
    rgb = raw[-6:]
    tint = max(-1,min(1,_number(element.get('tint'))))
    if tint:
        # OOXML applies tint to HSL luminance, not to each channel independently.
        h,l,s = colorsys.rgb_to_hls(*(int(rgb[i:i+2],16)/255 for i in (0,2,4)))
        l = l*(1+tint) if tint<0 else l+(1-l)*tint
        rgb = ''.join(f'{round(255*v):02X}' for v in colorsys.hls_to_rgb(h,l,s))
    return '#'+rgb.upper()


def theme_colors(xml):
    colors = {}
    if xml is None:
        return colors
    scheme = xml.find('.//{*}clrScheme')
    if scheme is not None:
        for i,key in enumerate(('lt1','dk1','lt2','dk2','accent1','accent2','accent3','accent4','accent5','accent6','hlink','folHlink')):
            child = scheme.find('{*}'+key+'/*')
            if child is not None:
                colors[i] = child.get('lastClr') or child.get('val','')
    return colors


def _font(el, theme):
    if el is None:
        return {}
    result = {}
    for tag,key in (('b','bold'),('strike','strike')):
        flag = el.find('{*}'+tag)
        if flag is not None and flag.get('val','1') not in ('0','false'):
            result[key] = True
    if color := _color(el.find('{*}color'),theme):
        result['color'] = color
    return result


def rich_runs(si,theme):
    if si is None:
        return []
    segments = [dict(_font(r.find('{*}rPr'),theme),text=r.findtext('{*}t','')) for r in si.findall('{*}r')]
    return segments if any(len(s)>1 for s in segments) else []

def string_value(element):
    """Only visible characters belong to the cell, even when it has phonetic guides."""
    if element is None:
        return ''
    return element.findtext('{*}t', '') + ''.join(run.findtext('{*}t', '') for run in element.findall('{*}r'))


def cell_styles(style_xml,theme):
    if style_xml is None:
        return []
    fonts = [_font(f,theme) for f in style_xml.findall('{*}fonts/{*}font')]
    fills = []
    for fill in style_xml.findall('{*}fills/{*}fill'):
        pattern = fill.find('{*}patternFill')
        fills.append(_color(pattern.find('{*}fgColor'),theme)
                     if pattern is not None and pattern.get('patternType')=='solid' else None)
    styles = []
    for xf in style_xml.findall('{*}cellXfs/{*}xf'):
        font,fill = int(_number(xf.get('fontId',0))),int(_number(xf.get('fillId',0)))
        style = dict(fonts[font]) if 0<=font<len(fonts) else {}
        if 0<=fill<len(fills) and fills[fill]:
            style['bg'] = fills[fill]
        alignment = xf.find('{*}alignment')
        if alignment is not None:
            style.update(align=alignment.get('horizontal'),valign={'center':'middle'}.get(alignment.get('vertical'),alignment.get('vertical')))
        styles.append(clean_style(style))
    return styles


def worksheet_layout(xml,styles,shared_runs,theme,height,width,mask,position,max_rows,max_cols):
    merges,widths,heights,cells = [],{},{},{}
    for element in xml.findall('{*}mergeCells/{*}mergeCell'):
        a,sep,b = element.get('ref','').partition(':')
        if not sep or not re.fullmatch(r'[A-Z]{1,3}[1-9][0-9]{0,6}',a) or not re.fullmatch(r'[A-Z]{1,3}[1-9][0-9]{0,6}',b):
            continue
        r,c = position(a)
        end_r,end_c = position(b)
        if not (1<=r<=height and 1<=c<=width and r<=end_r<=max_rows and c<=end_c<=max_cols):
            continue
        if any(r<=n<=end_r for n in mask.rows) or any(c<=hi and lo<=end_c for lo,hi in mask.columns):
            continue
        merges.append([r-1,c-1,end_r-r+1,end_c-c+1])
        height,width = max(height,end_r),max(width,end_c)
    column_styles = {}
    for col in xml.findall('{*}cols/{*}col'):
        # OOXML widths already include padding. Use the default 7px digit at 96 DPI.
        chars = min(255, max(0, _number(col.get('width'))))
        px = int((chars + (128//7)/256)*7)
        for i in range(max(1,int(_number(col.get('min',1)))),min(width,int(_number(col.get('max',1))))+1):
            if not any(a<=i<=b for a,b in mask.columns):
                if px:
                    widths[str(i-1)] = round(px)
                if col.get('style'):
                    column_styles[i] = col.get('style')
    for row in xml.findall('{*}sheetData/{*}row'):
        idx = int(_number(row.get('r')))
        if 1<=idx<=height and idx not in mask.rows and (pt := _number(row.get('ht'))) > 0:
            heights[str(idx-1)] = round(pt*96/72)
        for cell in row.findall('{*}c'):
            if not cell.get('r'):
                continue
            r,c = position(cell.get('r'))
            if r>height or c>width or mask.contains(r,c):
                continue
            row_style = row.get('s') if row.get('customFormat') in ('1','true') else None
            sid = int(_number(cell.get('s',row_style or column_styles.get(c))))
            style = dict(styles[sid]) if 0<=sid<len(styles) else {}
            runs = []
            if cell.get('t')=='s':
                runs = shared_runs.get(int(cell.findtext('{*}v','0')),[])
            elif cell.get('t')=='inlineStr':
                runs = rich_runs(cell.find('{*}is'),theme)
            if runs:
                style['runs'] = runs
            if style:
                cells[f'{r-1},{c-1}'] = style
    return dict(merges=merges,widths=widths,heights=heights,cells=cells),height,width
