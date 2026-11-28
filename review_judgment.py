"""Trace contextual checks to frozen requirements and literal manuscript evidence."""
from collections import Counter
from difflib import SequenceMatcher
import hashlib
import json
import re

from review_verdicts import _object, parse_review, verified_manuscript_refs


_AUTHORED = {'project_brief', 'project_brief_pdf', 'project_brief_file', 'project_skill', 'content_form_brief',
             'memory', 'confirmed_feedback', 'feedback_round'}
_INSTRUCTION = re.compile(
    r'不得|不要|不能|不许|不出现|禁止|禁用|避免|保留|保持|应当|必须|务必|要求|需要|需(?:要|展现|展示|保留)|'
    r'核对|检查|是否|勿|必[带提压须]|优先|建议|真实感受|真实痛点|靠前位置|'
    r'\b(?:must|shall|avoid|required|ensure|never)\b', re.I)
_BULLET = re.compile(r'^\s*(?:[•●▪◆\uf0b7*-]|\d+[.、)）])\s*')
_YEAR = re.compile(r'(?<![\d.])(\d{1,3})\s*年(?!龄|级|前)')
_TENURE = re.compile(r'(?:品牌|创立|创办|专研|成立|深耕|研发|耕耘|专注|历史|做[\u4e00-\u9fff]{1,3}(?=\d+年))')


def _applicable_source(source):
    if source.get('kind') != 'requirement' or source.get('source_type') not in _AUTHORED:
        return False
    if source.get('status') in ('done', 'ignored'):
        return False
    return not (source.get('source_stage') and source.get('review_stage')
                and source['source_stage'] != source['review_stage'])


def judgment_rules(sources, hard_checks=()):
    """Keep rule lines traceable; identical Brief and Skill text shares one check."""
    literal = {(ref['source_id'], ref['quote'].strip()) for check in hard_checks for ref in check.get('basis', [])}
    rows = {}
    for source in sources:
        if not _applicable_source(source):
            continue
        text = source.get('text', '')
        document = hashlib.sha256(text.encode()).hexdigest()
        source_kind = source['source_type']
        for original in text.splitlines():
            original = original.strip()
            line = _BULLET.sub('', original).strip()
            if len(line) < 4 or line.endswith(('：', ':')) or (source['id'], original) in literal:
                continue
            if source_kind not in ('confirmed_feedback', 'feedback_round', 'memory') and not _INSTRUCTION.search(line):
                # An explicit bullet can also be an imperative without a modal verb.
                if source_kind in ('project_brief_pdf', 'project_brief_file') or not _BULLET.match(original) or re.match(r'^\d', original):
                    continue
            key = (document, line)
            if key not in rows:
                rule_id = 'J' + hashlib.sha256((document + line).encode()).hexdigest()[:12]
                rows[key] = dict(id=rule_id, source_id=source['id'], label=source['label'],
                                 requirement=line, source_ids=[], source_types=[])
            row = rows[key]
            if source['id'] not in row['source_ids']:
                row['source_ids'].append(source['id'])
                row['source_types'].append(source_kind)
    return list(rows.values())


def judgment_prompt():
    return ('只在kind=review时额外返回rule_checks数组。按context.judgment_rules每个适用要求逐项对照当前稿。'
            '每项带id（J编号）、status（issue/observed/conflict/unverified）。issue在常规items中给出有原句和规则逐字依据的意见，'
            '检查记录用item_id指向它；同一问题只列一次。不要用重点回复的1—3条限制后台检查；遵守本轮限定的稿件和审查范围。'
            'observed仅表示实际核对了一个片段，evidence给出该处正文的{source_id,quote}，不代表整篇通过。'
            '证据不足、媒介/阶段不适用或本轮未检查用unverified。风格偏好不得当硬性错误。'
            '若另一条仍有效的项目口径直接冲突，用conflict，other_basis给出另一条要求的{source_id,quote}，'
            '在items给出待核实意见并用item_id指向它，先请人确认，不选一方强制改稿。'
            '已列过的词或话题问题不重复。普通kind=answer直接回答，不展开核对记录。')


def _ref(raw):
    return (isinstance(raw, dict) and isinstance(raw.get('source_id'), str)
            and isinstance(raw.get('quote'), str) and 0 < len(raw['quote'].strip()) <= 4000)


def _cites(item, rule):
    return any(ref['source_id'] in rule['source_ids'] and ref['quote'].strip()
               and (ref['quote'] in rule['requirement'] or rule['requirement'] in ref['quote'])
               for ref in item['basis'])


def _tenure_pair(rule, other):
    """Narrow local fallback for two differently dated versions of the same brand claim."""
    a, b = rule['requirement'], other['requirement']
    years_a, years_b = set(_YEAR.findall(a)), set(_YEAR.findall(b))
    if (len(years_a) != 1 or len(years_b) != 1 or years_a == years_b
            or not _TENURE.search(a) or not (_TENURE.search(b) or re.search(r'(?:再接|再写|补上)\s*\d+年', b))):
        return False
    overlaps = [a[m.a:m.a+m.size] for m in SequenceMatcher(None,a,b,autojunk=False).get_matching_blocks() if m.size >= 3]
    return (any(re.search(r'[开创领]先|开创者|创始|品牌|创立|专研|深耕|成立|研发', chunk) for chunk in overlaps)
            and sum(len(chunk) for chunk in overlaps) >= 7)


def _mark_conflict(envelope, rule, ref, label, named_id=None):
    items = envelope['items']
    basis = [dict(source_id=rule['source_id'], quote=rule['requirement']), ref]
    signature = {(r['source_id'], r['quote']) for r in basis}
    years = set(_YEAR.findall(rule['requirement'])) | set(_YEAR.findall(ref['quote']))
    related = []
    for item in items:
        cites = _cites(item,rule) or any(x['source_id'] == ref['source_id'] and x['quote'].strip()
                     and (x['quote'] in ref['quote'] or ref['quote'] in x['quote']) for x in item['basis'])
        already_flagged = (item['nature'] == 'uncertain' and signature ==
                           {(r['source_id'], r['quote']) for r in item['basis']})
        if already_flagged or item['id'] == named_id or (cites and years & set(_YEAR.findall(item['action']))):
            related.append(item)
    obs = f"{rule['label']}写有「{rule['requirement']}」，{label}写有「{ref['quote']}」，两处口径需要核对。"
    action = '请确认本稿采用哪一个口径，再调整涉及这处表述的原句。'
    if not related:
        # Stable IDs keep trace links valid, even if the model chose a similar ID.
        identifier = 'conflict-' + rule['id']
        ids = {i['id'] for i in items}
        while identifier in ids:
            identifier += '-c'
        target = dict(id=identifier, evidence=[], location='')
        items.append(target)
        related.append(target)
    target = related[0]
    target.update(nature='uncertain', observation=obs, action=action, basis=basis)
    for duplicate in related[1:]:
        items.remove(duplicate)
    return target['id'], [i['id'] for i in related[1:]]


def parse_judgment_review(raw, rules, sources):
    value = _object(raw)
    records = value.pop('rule_checks', [])
    envelope = parse_review(json.dumps(value, ensure_ascii=False))
    if envelope['kind'] != 'review' or not rules:
        return envelope, []
    records = [v for v in records if isinstance(v, dict) and isinstance(v.get('id'), str)] if isinstance(records, list) else []
    counts = Counter(v['id'] for v in records)
    checks = {v['id']:v for v in records if counts[v['id']] == 1}
    catalog = {s['id']:s for s in sources}
    items = {i['id']:i for i in envelope['items']}
    feedback = [r for r in rules if 'confirmed_feedback' in r['source_types']]
    result = []
    merged = {}
    for rule in rules:
        check = checks.get(rule['id'], {})
        row = dict(rule, status='unverified', reason='本轮没有可核对的逐项证据。')
        result.append(row)
        item_id = check.get('item_id')
        item = items.get(item_id) if isinstance(item_id, str) else None
        if check.get('status') == 'observed' and _ref(check.get('evidence')):
            refs = verified_manuscript_refs([check['evidence']], sources)
            if refs:
                row.update(status='observed', reason='已核对引用片段。', evidence=refs)
        if check.get('status') == 'issue' and item and _cites(item, rule):
            refs = verified_manuscript_refs(item['evidence'], sources)
            if refs:
                row.update(status='issue', reason='审稿意见引用了本规则与稿件原句。', evidence=refs, item_id=item_id)
        other = check.get('other_basis')
        source = catalog.get(other['source_id']) if _ref(other) else None
        if not (check.get('status') == 'conflict' and item and source and _applicable_source(source)
                and source['id'] not in rule['source_ids'] and other['quote'] in source['text']
                and _cites(item, rule) and any(other == x for x in item['basis'])):
            match = next((r for r in feedback if 'confirmed_feedback' not in rule['source_types']
                          and _tenure_pair(rule,r)), None)
            if not match:
                continue
            other = dict(source_id=match['source_id'], quote=match['requirement'])
            source = catalog[other['source_id']]
            item_id = None
        target, duplicates = _mark_conflict(envelope, rule, other, source['label'], item_id)
        merged.update((i, target) for i in duplicates)
        row.update(status='conflict', reason='两处有效要求给出口径差异，待人工核对。',
                   conflicting_basis=other, item_id=target)
    for row in result:
        while row.get('item_id') in merged:
            row['item_id'] = merged[row['item_id']]
    return envelope, result
