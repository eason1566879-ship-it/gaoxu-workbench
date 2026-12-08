"""Write back explicit replacements limited to the selected Feishu comments."""
from collections import defaultdict
from copy import deepcopy
import re

from domain import Conflict
from feishu_comment_locations import selected_comment_targets
from feishu_revision_diff import DOCX_RED_TEXT, _diff


_LABEL = r'[ \t]*(?:\*\*)?{}[ \t]*(?:\*\*)?[ \t]*[:：](?:\*\*)?[ \t]*\n(?:[ \t]*\n)*'
_QUOTE = r'((?:[ \t]*>[ \t]?[^\n]+\n?)+)'
_PAIRS = re.compile(r'^' + _LABEL.format(r'(?:对应)?原文(?:[（(]([^\n）)]{1,50})[）)])?')
                    + _QUOTE + r'[ \t\n]*^' + _LABEL.format(r'(?:替换为|改为)') + _QUOTE, re.M)
_WHOLE_COMMENT = re.compile(r'全文评论\s*第\s*([1-9][0-9]?)\s*条')


def _quote(text):
    return '\n'.join(line.lstrip().removeprefix('>').strip() for line in text.splitlines()).strip()


def _target_in_replacement(target, line, before):
    text = target['text']
    offset = target['line_offset']
    start = line.find(before)
    return (start >= 0 and start == line.rfind(before)
            and start <= offset and offset+len(text) <= start+len(before)
            and line[offset:offset+len(text)] == text)


def _unique_line(body, before):
    start = body.find(before)
    if start < 0 or start != body.rfind(before):
        return None
    left = body.rfind('\n', 0, start)+1
    right = body.find('\n', start+len(before))
    return body[left:right if right != -1 else len(body)]


def selected_replacements(reply, frozen_body, comments):
    lines = frozen_body.split('\n')
    local_targets = [(comment['external_id'], target) for comment in comments
                     if comment['target_status'] == 'located' for target in comment['targets']]
    edits = []
    for label, original, replacement in _PAIRS.findall((reply or '').replace('\r\n', '\n')):
        before, after = _quote(original), _quote(replacement)
        if not before or not after or before == after or '\n' in before or len(after) > 4000:
            continue
        whole_label = _WHOLE_COMMENT.fullmatch(label.strip())
        # Old replies with one whole-document comment have no numbered label.
        whole_index = (int(whole_label[1]) if whole_label else
                       1 if len(comments) == 1 and comments[0]['target_status'] == 'whole_document' else None)
        if whole_index is not None:
            if (whole_index > len(comments) or comments[whole_index-1]['target_status'] != 'whole_document'
                    or (line := _unique_line(frozen_body, before)) is None):
                raise Conflict('这条全文评论的原句无法唯一定位，请确认修改位置。')
            edits.append(dict(line=line, before=before, after=after,
                              ids=[comments[whole_index-1]['external_id']], whole_document=True))
            continue
        matches = defaultdict(set)
        for key, target in local_targets:
            line = lines[target['line']-1]
            if _target_in_replacement(target,line,before) and lines.count(line) == 1:
                matches[line].add(key)
        if len(matches) != 1:
            raise Conflict('回复中的原句无法唯一对应到勾选的评论，请重新按评论生成改法。')
        line, ids = next(iter(matches.items()))
        edits.append(dict(line=line, before=before, after=after, ids=sorted(ids)))
    if not edits:
        raise Conflict('这条回复还没有可定位的「原文／替换为」，请在对话中生成对应的替换文案。')
    return edits


def verify_replacements(edits, selected, observed, current_body):
    from review_workflow import comment_context
    current = {comment.get('external_id'): comment for comment in comment_context(observed)}
    prior = {comment.get('external_id'): comment for comment in selected}
    keys = {key for edit in edits for key in edit['ids']}
    for key in keys:
        if key not in current or any(current[key].get(field) != prior[key].get(field)
                                    for field in ('text', 'quote', 'location', 'resolved', 'readable')):
            raise Conflict('这条回复对应的飞书评论已变化，请按最新评论重新改稿。')
    targets = [current[key] for key in keys]
    selected_comment_targets(targets, observed['package']['body'], current_body)
    lines = current_body.split('\n')
    for edit in edits:
        line, before = edit['line'], edit['before']
        if edit.get('whole_document'):
            valid = current[edit['ids'][0]]['target_status'] == 'whole_document' and _unique_line(current_body,before) == line
        else:
            valid = lines.count(line) == 1 and all(any(
                lines[target['line']-1] == line and _target_in_replacement(target,line,before)
                for target in current[key].get('targets', [])) for key in edit['ids'])
        if not valid:
            raise Conflict('有一处原句已修改或无法唯一定位，请按最新稿件重新改这条评论。')


def manual_replacements(paragraphs, pairs):
    lines = [line for text, _, _ in paragraphs.values() for line in text.split('\n')]
    edits = []
    for pair in pairs:
        before = pair['before']
        matched = [line for line in lines if before in line]
        if len(matched) != 1 or matched[0].find(before) != matched[0].rfind(before):
            raise Conflict('这段文字在当前飞书正文中找不到，或出现多次。请复制一段可唯一定位的原句。')
        edits.append(dict(pair, line=matched[0]))
    return edits


def _replace_runs(elements, edits):
    runs = []
    offset = 0
    for element in elements:
        end = offset + len(element['text_run']['content'])
        runs.append((offset, end, element))
        offset = end

    def copy_range(start, end):
        for a, b, element in runs:
            left, right = max(a, start), min(b, end)
            if left < right:
                piece = deepcopy(element)
                piece['text_run']['content'] = piece['text_run']['content'][left-a:right-a]
                yield piece

    clean, cursor = [], 0
    for start, end, edit in edits:
        clean.extend(copy_range(cursor, start))
        replaced = list(copy_range(start, end))
        if edit.get('format_only'):
            for piece in replaced:
                run = piece['text_run']
                run['text_element_style'] = dict(run.get('text_element_style') or {}, text_color=DOCX_RED_TEXT)
            clean.extend(replaced)
            cursor = end
            continue
        styles = [(piece['text_run'].get('text_element_style') or {}) for piece in replaced]
        if any(style.get('strikethrough') or style.get('background_color') == 8 for style in styles):
            raise Conflict('所选原句已有需核对的飞书标记，请在原文确认后再写回。')
        style = {key: value for key, value in styles[0].items() if key != 'comment_ids'
                 and all(other.get(key) == value for other in styles)}
        comment_ids = list(dict.fromkeys(key for item in styles for key in (item.get('comment_ids') or [])))
        if comment_ids:
            style['comment_ids'] = comment_ids
        style['text_color'] = DOCX_RED_TEXT
        run = dict(content=edit['after'], text_element_style=style)
        clean.append(dict(text_run=run))
        cursor = end
    clean.extend(copy_range(cursor, offset))
    return clean


def _line_offsets(text, line):
    return [match.start() for match in re.finditer('^'+re.escape(line)+r'(?=\n|$)', text, re.M)]


def _live_comment_ranges(paragraphs, ids):
    ranges = defaultdict(list)
    for block, (_, elements, _) in paragraphs.items():
        start = 0
        for element in elements:
            run = element['text_run']
            end = start + len(run['content'])
            for key in ids.intersection((run.get('text_element_style') or {}).get('comment_ids') or []):
                spans = ranges[key]
                if spans and spans[-1][0] == block and spans[-1][2] == start:
                    spans[-1] = (block, spans[-1][1], end)
                elif start < end:
                    spans.append((block, start, end))
            start = end
    return ranges


def _recolor_edits(blocks, paragraphs, edits, receipts):
    from feishu_revision_service import _field, _plain

    grouped = defaultdict(list)
    for edit in edits:
        grouped[edit['line']].append((edit['line'].index(edit['before']), edit))
    result = []
    for original, replacements in grouped.items():
        line, cursor, offsets = '', 0, []
        for offset, edit in sorted(replacements, key=lambda item: item[0]):
            if offset < cursor:
                raise Conflict('已写回的替换范围重叠，请核对飞书原文。')
            line += original[cursor:offset]
            offsets.append((len(line),edit))
            line += edit['after']
            cursor = offset + len(edit['before'])
        line += original[cursor:]
        keys = [key for key, receipt in receipts.items() if _line_offsets(_plain(receipt['after']), line)]
        if len(keys) != 1:
            raise Conflict('无法在已写回的记录里唯一确认这段文字，请核对飞书原文。')
        key = keys[0]
        receipt = receipts[key]
        if (key not in paragraphs or _field(blocks[key]) != receipt['field']
                or blocks[key].get('parent_id') != receipt['parent']):
            raise Conflict('已写回的段落位置发生变化，请核对飞书原文。')
        result.extend(dict(edit, line=line, before=edit['after'], block=key, format_only=True, offset=offset)
                      for offset, edit in offsets)
    return result


def plan_comment_replacements(blocks, paragraphs, edits, receipts=None):
    from feishu_revision_service import _field, _plain, _same

    plan, previews, matched = defaultdict(list), [], {}
    live_ranges = {}
    if receipts is not None:
        edits = _recolor_edits(blocks, paragraphs, edits, receipts)
    else:
        ids = {key for edit in edits if not edit.get('whole_document') for key in edit.get('ids', [])}
        if ids:
            live_ranges = _live_comment_ranges(paragraphs, ids)
    wanted = {edit['line'] for edit in edits}
    if receipts is None:
        for block, (text, _, _) in paragraphs.items():
            offset = 0
            for raw in text.split('\n'):
                if raw in wanted:
                    matched.setdefault(raw, []).append((block, offset))
                offset += len(raw) + 1
    for edit in edits:
        key = edit.get('block')
        if edit.get('whole_document') and receipts is None:
            needle = edit['before']
            occurrences = [text for text, _, _ in paragraphs.values() if needle in text]
            if len(occurrences) != 1 or occurrences[0].find(needle) != occurrences[0].rfind(needle):
                raise Conflict('全文评论对应的原句在当前飞书原文中无法唯一定位。')
        hits = ([(key, offset) for offset in _line_offsets(paragraphs[key][0], edit['line'])]
                if key else matched.get(edit['line'], []))
        if len(hits) != 1:
            raise Conflict('飞书原文中有一处已变化或出现多次，请从飞书更新后重新改这条评论。')
        block, offset = hits[0]
        start = offset + (edit['offset'] if key else edit['line'].index(edit['before']))
        end = start + len(edit['before'])
        if not key and not edit.get('whole_document') and any(
            comment in live_ranges and not any(target_block == block and start <= left < right <= end
                for target_block,left,right in live_ranges[comment]) for comment in edit.get('ids', [])):
            raise Conflict('飞书评论的标注位置已变化，请更新原稿和评论后重新改稿。')
        plan[block].append((start, end, edit))
        if key:
            original_runs = paragraphs[block][1]
            if _same(original_runs, _replace_runs(original_runs, [(start, end, edit)])):
                continue
            previews.append(dict(parts=[dict(kind='insert',text=edit['after'])]))
        else:
            previews.append(dict(parts=[dict(kind='keep' if kind == 'equal' else kind, text=text)
                                        for kind, text in _diff(edit['before'], edit['after'])]))
    requests, changes, expected = [], {}, {}
    for key, replacements in plan.items():
        replacements.sort(key=lambda item: item[0])
        if any(left[1] > right[0] for left, right in zip(replacements, replacements[1:])):
            raise Conflict('两处替换范围重叠，请合并成一条后再预览。')
        _, elements, _ = paragraphs[key]
        clean = _replace_runs(elements, replacements)
        field, parent = _field(blocks[key]), blocks[key].get('parent_id')
        if receipts is not None and _same(clean, elements):
            continue
        if len(_plain(clean).encode('utf-16-le')) > 200000:
            raise Conflict('修改后的段落超过飞书写回长度上限。')
        requests.append(dict(block_id=key, update_text_elements=dict(elements=clean)))
        changes[key] = dict(field=field, parent=parent, base=elements, after=clean, accepted_text=_plain(clean), clean=True)
        expected[key] = dict(field=field, parent=parent, elements=clean)
    if receipts is not None:
        notice = '本次仅将已写回的文案标红。' if requests else '本轮局部修改已写回，替换文案已是红字。'
    else:
        notice = f'本次仅将这条回复里已定位的 {len(edits)} 处替换写回飞书。'
    return previews, requests, changes, expected, notice
