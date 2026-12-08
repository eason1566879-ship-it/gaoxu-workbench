"""Resolve Feishu comment IDs to exact spans in the captured plain-text manuscript."""
import re

from domain import Conflict


def _runs(block):
    field = next((value for value in block.values() if isinstance(value, dict) and 'elements' in value), {})
    return field.get('elements') or []


def _run_ids(run):
    return (run.get('text_element_style') or {}).get('comment_ids') or []


def has_comment_ids(block):
    return bool(block.get('comment_ids') or any(_run_ids(el.get('text_run') or {}) for el in _runs(block)))


def _unique(text, needle):
    if not needle or not needle.strip():
        return None
    start = text.find(needle)
    return start if start >= 0 and start == text.rfind(needle) else None


def _block_start(body, value):
    # Raw content has line breaks between blocks. Trim the same whitespace that
    # intake may have removed at the edges of the document.
    if not value.strip():
        return None
    needle = r'(?m)^[^\S\n]*' + re.escape(value.strip()) + r'[^\S\n]*(?=\n|$)'
    matches = re.finditer(needle, body)
    first = next(matches, None)
    if first and next(matches, None) is None:
        indentation = len(first[0]) - len(first[0].lstrip())
        return first.start() + indentation - (len(value) - len(value.lstrip()))
    return None


def attach_comment_locations(body, blocks, comments):
    by_id = {item['external_id']: item for item in comments if item.get('external_id')}
    precise, paragraphs = {}, {}
    native_ids, unmatched = set(), set()
    for block in blocks:
        runs = [element.get('text_run') for element in _runs(block)]
        block_ids = set(block.get('comment_ids') or [])
        run_ids = {key for run in runs if run for key in _run_ids(run)}
        ids = (block_ids | run_ids) & by_id.keys()
        native_ids.update(ids)
        if not runs or not all(runs):
            unmatched.update(ids)
            continue
        value = ''.join(run.get('content', '') for run in runs)
        start = _block_start(body, value)
        if start is None:
            unmatched.update(ids)
            continue
        cursor = start
        for run in runs:
            part = run.get('content', '')
            end = cursor + len(part)
            if part and cursor >= 0 and body[cursor:end] == part:
                for key in _run_ids(run):
                    if key not in by_id:
                        continue
                    spans = precise.setdefault(key, [])
                    if spans and spans[-1][1] == cursor:
                        spans[-1][1] = end
                    else:
                        spans.append([cursor, end])
            cursor = end
        for key in block_ids:
            if key in by_id:
                quote = by_id[key].get('quote') or ''
                offset = _unique(value, quote)
                if offset is not None and body[start+offset:start+offset+len(quote)] == quote:
                    paragraphs.setdefault(key, []).append([start+offset, start+offset+len(quote)])
    for key, item in by_id.items():
        if ((item.get('raw') or {}).get('comment') or {}).get('is_whole') or item.get('location') == '全文评论':
            continue
        ranges = None if key in unmatched else precise.get(key) or paragraphs.get(key)
        quote = item.get('quote')
        if key not in native_ids and isinstance(quote, str) and (start := _unique(body, quote)) is not None:
            ranges = [[start, start+len(quote)]]
        item['spans'] = sorted(ranges) if ranges else []


def selected_comment_targets(comments, observed, current):
    """Validate targets against the current version before allowing a local edit suggestion."""
    for item in comments:
        if item.get('location') == '全文评论':
            item['target_status'] = 'whole_document'
            continue
        spans = item.pop('spans', None)
        if spans is None:
            # Old reads may have an exact quote but no saved span.
            quote = item.get('quote')
            start = _unique(observed, quote) if isinstance(quote, str) else None
            spans = [[start, start+len(quote)]] if start is not None else []
        targets = []
        for span in spans if isinstance(spans, list) else []:
            if (not isinstance(span, list) or len(span) != 2 or any(type(i) is not int for i in span)
                    or not 0 <= span[0] < span[1] <= len(observed)):
                break
            start, end = span
            left = observed.rfind('\n', 0, start) + 1
            right = observed.find('\n', end)
            if right < 0:
                right = len(observed)
            if current != observed:
                match = _block_start(current, observed[left:right])
                if match is None or match+start-left < 0 or current[match+start-left:match+end-left] != observed[start:end]:
                    break
                start, end = match+start-left, match+end-left
            targets.append(dict(text=current[start:end], line=current.count('\n', 0, start)+1,
                                line_offset=start-current.rfind('\n', 0, start)-1,
                                context=current[max(0, start-100):min(len(current), end+100)]))
        if targets and len(targets) == len(spans):
            item.update(target_status='located', targets=targets)
        else:
            item['target_status'] = 'unlocated'


def limit_to_selected_comments(workflow, selection, observed, current):
    if (selection['read_id'] != workflow.get('source_read_id') or workflow.get('source_comments_warning')
            or observed['source'].get('kind') != 'feishu'):
        raise Conflict('飞书评论已更新或暂未读到，请重新选择本轮评论。')
    by_id = {item.get('external_id'): item for item in workflow['source_comments']}
    selected = []
    for key in selection['ids']:
        if key not in by_id or by_id[key].get('readable') is False:
            raise Conflict('有选中的飞书评论已不可用，请重新选择。')
        selected.append(dict(by_id[key]))
    selected_comment_targets(selected, observed['package']['body'], current)
    workflow.update(source_comments=selected, selected_feishu_comments=True)
