"""Check explicit literal requirements against the text of one frozen manuscript."""
import hashlib
import re
from collections import defaultdict


RULE_SOURCES = {'project_brief', 'project_brief_pdf', 'project_brief_file', 'project_skill', 'content_form_brief'}
SCOPE_NAMES = {'正文': 'body', '标题': 'publish_title', '发布标题': 'publish_title',
               '封面文字': 'cover_text', '封面文案': 'cover_text', '封面': 'cover_text',
               '字幕': 'subtitles', '口播': 'transcript'}
SCOPE_PREFIX = re.compile(r'^(' + '|'.join(SCOPE_NAMES) + r')(?:中|里|内)?\s*[:：]?\s*')
BULLET = re.compile(r'^[\s\uf0b7•●·*\-]+|^\s*\d+[.、）)]\s*')
QUALIFIED = re.compile(r'如果|仅限|只有|除外|例外|除非|可不|可用|允许|可选|任选|选一|二选一|其一|至少一|示例|举例|例如|比如|示范|若|仅当|并非|不必|无需|有条件|可酌情')
FORBIDDEN = re.compile(r'^(?:(?:禁用词(?:语)?|禁用表述|违禁词|禁词|禁用表达|禁止用词|禁止使用的词语)\s*[:：]\s*'
                       r'(?:(?:不得|不(?:能|可)|禁止)(?:出现|使用|写|含有)\s*)?|'
                       r'(?:不得|禁止|严禁)(?:出现|使用)(?:以下(?:词语|词汇|词))?\s*[:：“「"])\s*(.+)$')
TAG_RULE = re.compile(r'^(?:必(?:带|加|选)(?:的)?(?:话题(?:标签)?|标签|tag)?|必须(?:带上|包含|添加|带有|带)(?:话题(?:标签)?|标签|tag)?|'
                      r'(?:话题(?:标签)?|标签|tag)(?:必须(?:包含|带上)|必带))\s*(?:tag\s*)?(?:齐全)?\s*[:：（(]?\s*(.+)$', re.I)
TAG = re.compile(r'[#＃]([\w\-]+)')
NAME_RULE = re.compile(r'^(?:产品|品牌)(?:全名|全称|名|名称)(?:必须|务必|须)(?:完整)?(?:出现|露出|包含|使用)\s*[:：]?\s*[「“"]([^」”"\n]+)[」”"]\s*[。！!]?\s*$')
TITLE = re.compile(r'^(?:第\s*(\d{1,4})\s*篇\s*[.、:：\-]?\s*|(\d{1,4})\s*[.、）)]\s*)'
                   r'(?:发布标题|笔记标题|标题)\s*[:：]\s*\S')
TEXT_FIELDS = {'body', 'publish_title', 'cover_text', 'transcript', 'subtitles', 'tags', 'sheets'}


def _literal_rule(line):
    text = BULLET.sub('', line, count=1).strip()
    scope = ''
    prefix = SCOPE_PREFIX.match(text)
    if prefix:
        scope = SCOPE_NAMES[prefix[1]]
        text = text[prefix.end():]
    if QUALIFIED.search(text):
        return None
    match = TAG_RULE.match(text)
    if match:
        values = ['#' + s for s in TAG.findall(match[1])]
        if values and not TAG.sub('', match[1]).strip(' \t、,，；;。:：()（）「」【】/'):
            return 'required_tags', scope, values
    match = NAME_RULE.match(text)
    if match and not re.search('[或/、]', match[1]):
        return 'required_name', scope, [match[1]]
    match = FORBIDDEN.match(text)
    if match:
        raw = re.sub(r'等(?:敏感)?(?:词(?:语|汇)?|用语|表述|表达)[」”"。]*$', '', match[1])
        raw = raw.strip(' \t「」“”"。')
        parts = [s.strip(' \t「」“”"') for s in re.split(r'[、,，;；/]', raw) if s.strip()]
        if parts and all(re.fullmatch(r'[\w\- ]{1,64}', s) and not re.search(r'或|但是|可以|建议', s) for s in parts):
            return 'forbidden', scope, parts
    return None


def _rules(sources):
    rules = {}
    for source in sources:
        if source.get('kind') != 'requirement' or source.get('source_type') not in RULE_SOURCES:
            continue
        # A standalone conditional/media header can qualify several following lines.
        conditional = False
        section_scope = ''
        lines = source['text'].splitlines()
        for number, raw in enumerate(lines):
            line = raw.strip()
            if not line:
                continue
            header = re.fullmatch(r'\s*(.+?)\s*[:：]', line)
            list_header = header and re.fullmatch(r'(?:违禁词|禁用词(?:语)?|必带话题(?:标签)?|必加话题|必带标签)', header[1])
            if (header and not list_header) or re.match(r'^(?:#{1,4}\s+|\d+\.\s+)', line):
                conditional = bool(re.search(r'视频|图文|示例|举例|如果|场景|仅限|仅当|选填|选加', line))
                section_scope = SCOPE_NAMES.get(header[1], '') if header else ''
            parsed = None if conditional else _literal_rule(line)
            if list_header and not conditional:
                # Treat only an explicit list body as a continuation. Keep the
                # complete, original header/list span as the citable passage.
                entries = []
                for next_line in lines[number+1:]:
                    bullet = re.fullmatch(r'\s*[-•●\uf0b7*]\s*(.+?)\s*', next_line)
                    if not bullet or re.search(r'[:：]', bullet[1]):
                        break
                    entries.append(bullet[1])
                if entries:
                    parsed = _literal_rule(line+'、'.join(entries))
                    # Preserve CRLF in literal evidence.
                    original = source['text'].splitlines(keepends=True)
                    line = ''.join(original[number:number+len(entries)+1]).strip()
            if parsed:
                kind, scope, terms = parsed
                scope = scope or section_scope
                for term in terms:
                    key = (kind, scope, term)
                    refs = rules.setdefault(key, [])
                    ref = dict(source_id=source['id'], label=source['label'], quote=line)
                    if ref not in refs:
                        refs.append(ref)
    return rules


def _drafts(sources):
    """Keep article boundaries only if explicitly numbered headings identify them."""
    materials = [s for s in sources if s.get('kind') == 'material' and s.get('source_type') == 'manuscript'
                 and not (s.get('review_version_id') and s.get('version_id') != s['review_version_id'])]
    body = next((s for s in materials if s['source_path'].endswith('.body')), None)
    lines = body['text'].splitlines() if body else []
    headings = [(i, int(m[1] or m[2])) for i, line in enumerate(lines) if (m := TITLE.match(line.strip()))]
    multiple = len(headings) >= 2 and [n for _, n in headings] == list(range(1,len(headings)+1))
    drafts = defaultdict(list)
    heading_numbers = dict(headings) if multiple else {}
    for source in materials:
        path = source['source_path'].removeprefix('note_package.')
        field = path.partition('[')[0]
        if field not in TEXT_FIELDS:
            continue
        if field == 'body':
            draft = ''
            for index, line in enumerate(lines):
                if index in heading_numbers:
                    draft = f'第{heading_numbers[index]}篇'
                if line.strip():
                    drafts[draft].append((source, field, line, index+1, index in heading_numbers))
        elif source['text'].strip():
            drafts[''].append((source, field, source['text'], None, False))
    return drafts, multiple


def _targets(drafts, multiple, kind):
    if multiple and kind != 'forbidden':
        return [(key, body) for key, body in drafts.items() if key]
    return list(drafts.items())


def _lines(records, scope):
    return [r for r in records if not scope or r[1] == scope or scope == 'publish_title' and r[4]]


def _contains_literal(text, term):
    # English tokens have word boundaries; Chinese phrases can be embedded in prose.
    if term.isascii() and term[0].isalnum() and term[-1].isalnum():
        return bool(re.search(r'(?<![A-Za-z0-9_])' + re.escape(term) + r'(?![A-Za-z0-9_])', text))
    return term in text


def _matches(kind, term, record):
    _, field, text, _, _ = record
    if kind == 'required_tags':
        return term[1:] in TAG.findall(text) or (field == 'tags' and text.strip().lstrip('#＃') == term[1:])
    return _contains_literal(text, term)


def _opposing_rules(rules):
    """A required string cannot satisfy a ban which covers its entire scope."""
    blocked = set()
    findings = []
    bans = [key for key in rules if key[0] == 'forbidden']
    for key in rules:
        kind, scope, required = key
        if kind == 'forbidden':
            continue
        for ban in bans:
            _, banned_scope, banned = ban
            if (banned_scope and banned_scope != scope) or not _contains_literal(required,banned):
                continue
            blocked.update((key,ban))
            basis = rules[key]+rules[ban]
            item_key = repr((key,ban)).encode()
            findings.append(dict(
                id='hard-'+hashlib.sha256(item_key).hexdigest()[:12], nature='uncertain',
                rule_kind='literal_conflict', rule_terms=[required,banned], decision='verify',
                rule_scope='项目要求', location='项目要求',
                observation=f'要求使用「{required}」，同时又要求禁用其中的「{banned}」',
                action='请确认此处采用的表述或适用例外。',
                verdict_reason='两条仍适用的文字要求无法同时满足。',
                evidence=[], verified_evidence=[], verified_basis=basis,
                basis=[dict(source_id=r['source_id'],quote=r['quote']) for r in basis]))
    return blocked, findings


def _reference(record, term=''):
    source, _, text, _, _ = record
    offset = text.find(term) if term else 0
    if offset < 0:
        offset = 0
    quote = text[max(0,offset-32):offset+len(term)+48]
    return dict(source_id=source['id'], label=source['label'], quote=quote)


def _record_location(draft, record):
    source, _, _, number, _ = record
    return ' · '.join(s for s in [draft, source.get('location') or source['label'],
                                  f'第{number}行' if number else ''] if s)


def _findings(groups):
    items = []
    for (kind,loc), group in groups.items():
        basis, evidence = [], []
        for _, rule_refs, anchor, _ in group:
            for ref in rule_refs:
                if ref not in basis:
                    basis.append(ref)
            if anchor not in evidence:
                evidence.append(anchor)
        observation = {'forbidden':'原文命中项目禁用词','required_tags':'送审文字中缺少必带话题',
                       'required_name':'送审文字中缺少规定全称'}[kind]
        terms = list(dict.fromkeys(entry[0] for entry in group))
        words = '、'.join(terms)
        action = {'forbidden':f'改写含有「{words}」的原句，保留原意。',
                  'required_tags':f'请在本篇补齐话题 {words}。',
                  'required_name':f'请在本篇使用完整名称「{words}」。'}[kind]
        items.append(dict(id='hard-'+hashlib.sha256((kind+loc).encode()).hexdigest()[:12],
                          nature='requirement', rule_kind=kind,rule_scope=group[0][3],rule_terms=terms,
                          decision='required', verdict_reason='按适用项目要求逐字核对当前送审文字。',
                          location=loc, observation=observation+'「'+words+'」。', action=action,
                          evidence=[dict(source_id=r['source_id'],quote=r['quote']) for r in evidence],
                          basis=[dict(source_id=r['source_id'],quote=r['quote']) for r in basis],
                          verified_evidence=evidence if kind=='forbidden' else [],verified_basis=basis))
    return items


def scan_hard_rules(sources):
    drafts, multiple = _drafts(sources)
    checks = []
    groups = defaultdict(list)
    rules = _rules(sources)
    blocked, conflicts = _opposing_rules(rules)
    for (kind,scope,term), basis in rules.items():
        if (kind,scope,term) in blocked:
            checks.append(dict(kind=kind,scope=scope,term=term,basis=basis,evidence=[],locations=[],status='conflict'))
            continue
        locations, evidence = [], []
        examined = False
        incomplete = False
        for draft, body in _targets(drafts,multiple,kind):
            records = _lines(body,scope)
            if kind == 'required_tags' and not scope:
                records = [r for r in records if r[1] in ('body','publish_title','tags','sheets')]
            if not records:
                incomplete = True
                continue
            examined = True
            matches = [r for r in records if _matches(kind,term,r)]
            if kind == 'forbidden':
                for record in matches:
                    loc = _record_location(draft,record)
                    locations.append(loc)
                    ref = _reference(record,term)
                    if ref not in evidence:
                        evidence.append(ref)
                    groups[kind,loc].append((term,basis,ref,draft or record[0]['label']))
            elif not matches:
                # In a multi-article import, common metadata cannot establish
                # which individual article received a shared tag/name.
                shared = _lines(drafts.get('', []),scope) if multiple else []
                if any(_matches(kind,term,r) for r in shared):
                    incomplete = True
                else:
                    loc = draft or '当前稿件'
                    if scope:
                        loc += ' · '+next(s for s,k in SCOPE_NAMES.items() if k==scope)
                    locations.append(loc)
                    groups[kind,loc].append((term,basis,_reference(records[0]),draft or loc))
        status = ('hit' if kind=='forbidden' else 'missing') if locations else ('unverified' if incomplete or not examined else 'pass')
        checks.append(dict(kind=kind,scope=scope,term=term,basis=basis,evidence=evidence,
                           locations=list(dict.fromkeys(locations)),status=status))
    return dict(checks=checks,items=conflicts+_findings(groups))
