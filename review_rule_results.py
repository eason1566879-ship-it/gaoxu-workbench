"""Merge local rule checks into the confirmed review and group their chat summary."""
from collections import defaultdict
from copy import deepcopy
import re


def _overlapping_refs(a, b):
    return (a['source_id'] == b['source_id'] and bool(a['quote'] and b['quote'])
            and (a['quote'] in b['quote'] or b['quote'] in a['quote']))


def _duplicate_finding(item, checked):
    # A repeated word can serve different purposes, e.g. a style suggestion
    # about the same sentence. Only collapse the same requirement and location.
    if item['nature'] != 'requirement' or checked['decision'] != 'required':
        return False
    if item['location'] == checked['location'] and item['observation'] == checked['observation']:
        return True
    evidence = item.get('verified_evidence') or []
    same_location = item['location'] and item['location'] == checked['location']
    same_quote = evidence and all(any(_overlapping_refs(r, c) for c in checked['verified_evidence'])
                                  for r in evidence)
    if not (same_location or same_quote):
        return False
    basis = item.get('verified_basis', [])
    same_rule = basis and all(any(_overlapping_refs(r, c) for c in checked['verified_basis']) for r in basis)
    return bool(same_rule and checked['rule_terms']
                and all(term in item['observation'] for term in checked['rule_terms']))


def _applies_disputed_rule(item, checked):
    if checked.get('rule_kind') != 'literal_conflict' or item.get('decision') != 'required':
        return False
    if not any(term in item['action'] for term in checked['rule_terms']):
        return False
    return any(_overlapping_refs(r, c) for r in item.get('verified_basis', []) for c in checked['verified_basis'])


def merge_rule_findings(envelope, findings):
    if not findings:
        return envelope
    result = deepcopy(envelope)
    if result['kind'] == 'answer':
        result = dict(kind='review', items=[], model_answer=result['answer'])
    checked = deepcopy(findings)
    other_items = []
    for item in result['items']:
        duplicate = next((r for r in checked if _applies_disputed_rule(item, r)), None)
        if duplicate is None:
            matches = [r for r in checked if _duplicate_finding(item, r)]
            if len(matches) > 1:
                matches = [r for r in matches if r['location'] == item['location']]
            duplicate = matches[0] if len(matches) == 1 else None
        if duplicate is None:
            other_items.append(item)
        else:
            duplicate.setdefault('related_suggestions', []).append(item)
    used_ids = {item['id'] for item in other_items}
    for item in checked:
        base = item['id']
        counter = 1
        while item['id'] in used_ids:
            item['id'] = f'{base}-{counter}'
            counter += 1
        used_ids.add(item['id'])
    result['items'] = checked + other_items
    return result


def _scope_list(locations):
    locations = list(dict.fromkeys(loc for loc in locations if loc))
    if len(locations) > 2 and all(re.fullmatch(r'第\d+篇', loc) for loc in locations):
        numbers = sorted(int(loc[1:-1]) for loc in locations)
        if len(numbers) == numbers[-1] - numbers[0] + 1:
            return f'第{numbers[0]}至{numbers[-1]}篇'
    if len(locations) > 3:
        return '、'.join(locations[:2]) + f'等 {len(locations)} 处'
    return '、'.join(locations)


def grouped_rule_lines(items):
    """Summarize repeated checks while each location remains a separate item."""
    groups = defaultdict(list)
    for item in items:
        groups[(item['decision'], item['rule_kind'])].append(item)
    labels = dict(forbidden='出现项目禁用词', required_tags='缺少必带话题', required_name='缺少规定名称')
    for (decision, kind), group in groups.items():
        if decision != 'required' or kind not in labels:
            parts = dict.fromkeys(f'{i["location"]} {i["observation"]}。{i["action"]}' for i in group)
            yield decision, '；'.join(parts), group
            continue
        by_scope = defaultdict(dict)
        for item in group:
            scope = item.get('rule_scope') or item['location']
            by_scope[scope].update(dict.fromkeys(item['rule_terms']))
        by_terms = defaultdict(list)
        for scope, terms in by_scope.items():
            by_terms[tuple(sorted(terms))].append(scope)
        parts = []
        for terms, scopes in by_terms.items():
            scope = _scope_list(scopes)
            parts.append((scope + ' ' if scope else '') + '、'.join(terms))
        yield decision, labels[kind] + '：' + '；'.join(parts) + '。', group
