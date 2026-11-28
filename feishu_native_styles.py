"""Read presentation from the Feishu Sheet AI tools used by lark-cli.

get_cell_ranges maps each returned matrix through row_indices / col_indices.
get_sheet_structure reports pixel dimensions over inclusive, absolute spans.
Callers decode the service's data.output JSON string before passing it here.
"""
import math
import re

from sheet_layout import clean_style


def _column_number(label):
    if not isinstance(label, str) or not re.fullmatch(r'[A-Z]{1,3}', label):
        return None
    index = 0
    for letter in label:
        index = index * 26 + ord(letter) - ord('A') + 1
    return index


def native_cells_layout(output, start_row, start_col, rows):
    """Return coordinate-keyed cell styles, or None for an incomplete response."""
    if not isinstance(output, dict) or output.get('has_more') or output.get('truncated'):
        return None
    ranges = output.get('ranges')
    if not isinstance(ranges, list) or not ranges:
        return None
    width = max(map(len, rows), default=0)
    result = {}
    for area in ranges:
        if not isinstance(area, dict) or area.get('truncated'):
            return None
        matrix = area.get('cells')
        row_ids, col_ids = area.get('row_indices'), area.get('col_indices')
        if not all(isinstance(v, list) for v in (matrix, row_ids, col_ids)) or len(row_ids) != len(matrix):
            return None
        columns = [_column_number(label) for label in col_ids]
        if any(col is None for col in columns) or any(type(row) is not int or row < 1 for row in row_ids):
            return None
        for row_number, row in zip(row_ids, matrix):
            if not isinstance(row, list) or len(row) > len(columns):
                return None
            r = row_number - start_row
            if not 0 <= r < len(rows):
                continue
            for column, cell in zip(columns, row):
                c = column - start_col
                if cell is None or not 0 <= c < width:
                    continue
                if not isinstance(cell, dict):
                    return None
                style = cell.get('cell_styles')
                if style is None:
                    continue
                if not isinstance(style, dict):
                    return None
                clean = clean_style(dict(bg=style.get('background_color'), color=style.get('font_color'),
                                         bold=style.get('font_weight') == 'bold', strike=style.get('font_line') == 'line-through',
                                         align=style.get('horizontal_alignment'), valign=style.get('vertical_alignment')))
                if clean:
                    result[f'{r},{c}'] = clean
    return result


def _dimension_groups(groups, span_key, size_key, start, count):
    sizes = {}
    for group in groups:
        if not isinstance(group, dict):
            return None
        span = str(group.get(span_key, ''))
        first, sep, last = span.partition(':')
        last = last if sep else first
        if span_key == 'cols':
            low, high = _column_number(first), _column_number(last)
        else:
            if not re.fullmatch(r'[1-9][0-9]{0,6}', first) or not re.fullmatch(r'[1-9][0-9]{0,6}', last):
                return None
            low, high = int(first), int(last)
        value = group.get(size_key)
        if low is None or high is None or high < low or isinstance(value, bool):
            return None
        try:
            pixels = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(pixels) or pixels < 0:
            return None
        if pixels > 0:
            for index in range(max(start, low), min(start + count - 1, high) + 1):
                sizes[str(index - start)] = max(1, round(min(pixels, 4096)))
    return sizes


def native_dimensions_layout(output, start_row, start_col, rows, sheet_id=None):
    """Return widths / heights within this view, or None when the shape is unknown."""
    if not isinstance(output, dict):
        return None
    sheet = output.get('sheets', output.get('sheet', output))
    if isinstance(sheet, list):
        matching = [item for item in sheet if isinstance(item, dict) and sheet_id and item.get('sheet_id') == sheet_id]
        if len(matching) == 1:
            sheet = matching[0]
        elif len(sheet) == 1:
            sheet = sheet[0]
        else:
            return None
    if not isinstance(sheet, dict) or (sheet_id and sheet.get('sheet_id') not in (None, sheet_id)):
        return None
    height_groups = sheet.get('row_heights')
    width_groups = sheet.get('col_widths', sheet.get('column_widths'))
    if not isinstance(height_groups, list) or not isinstance(width_groups, list):
        return None
    widths = _dimension_groups(width_groups, 'cols', 'width', start_col, max(map(len, rows), default=0))
    heights = _dimension_groups(height_groups, 'rows', 'height', start_row, len(rows))
    if widths is None or heights is None:
        return None
    return {key:value for key,value in (('widths',widths), ('heights',heights)) if value}
