"""Keep Feishu display metadata relative to the same rectangle as its values."""
from sheet_layout import clean_style


def source_merges(sheet, rows, start_row, start_col, end_row, end_col):
    """Feishu supplies zero-based, half-open ranges in worksheet coordinates."""
    merges = []
    for area in sheet.get('merges') or []:
        if not isinstance(area, dict):
            continue
        bounds = [area.get(key) for key in ('start_row_index','start_column_index','end_row_index','end_column_index')]
        if 'rowCount' in area:
            top, left, h, w = (area.get(key) for key in ('startRowIndex','startColumnIndex','rowCount','columnCount'))
            if not all(type(v) is int for v in (top,left,h,w)):
                continue
            bounds = [top,left,top+h,left+w]
        if not all(type(v) is int for v in bounds):
            continue
        top, left, bottom, right = bounds
        r, c = top-start_row+1, left-start_col+1
        # A merge whose anchor is outside the read window has no source text here.
        if not (0 <= r < len(rows) and 0 <= c <= end_col-start_col):
            continue
        # Blank merged value boxes beside labels (for example an empty 档期)
        # also belong to the form. Do not grow the grid for empty template rows.
        if not any(text.strip() for text in rows[r]):
            continue
        h, w = min(bottom,end_row)-top, min(right,end_col)-left
        if h >= 1 and w >= 1 and h*w > 1:
            merges.append([r,c,h,w])
    if merges:
        height = max(r+h for r,c,h,w in merges)
        width = max(c+w for r,c,h,w in merges)
        rows.extend([] for _ in range(max(0,height-len(rows))))
        # normalise_sheets pads all rows to the widest row.
        rows[0].extend(['']*max(0,width-len(rows[0])))
    return merges


def cell_runs(value, display):
    """Use styled segments only when they describe the exact displayed value."""
    segments = value if isinstance(value,list) else [value]
    runs = []
    for segment in segments:
        if isinstance(segment,str):
            runs.append(dict(text=segment))
            continue
        if not isinstance(segment,dict) or not isinstance(segment.get('text'),str):
            return []
        text = segment['text']
        raw = segment.get('segmentStyle') or segment.get('segment_style') or {}
        if not isinstance(raw,dict):
            return []
        style = raw.get('style',raw)
        if not isinstance(style,dict):
            return []
        formatting = clean_style(dict(color=style.get('foreColor') or style.get('fore_color'),
                                      bold=style.get('bold'),strike=style.get('strikeThrough') or style.get('strike_through')))
        affected = raw.get('affectedText') or raw.get('affected_text') or text
        if formatting and isinstance(affected,str) and affected != text:
            if text.count(affected) != 1:
                formatting = {}
            else:
                prefix,_,suffix = text.partition(affected)
                runs.extend([dict(text=prefix),dict(text=affected,**formatting),dict(text=suffix)])
                continue
        runs.append(dict(text=text,**formatting))
    if ''.join(run['text'] for run in runs)!=display or not any(len(run)>1 for run in runs):
        return []
    return [run for run in runs if run['text']]
