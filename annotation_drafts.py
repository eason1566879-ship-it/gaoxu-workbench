"""Recover candidate annotations from the visible copy of a dialogue rewrite."""
import hashlib
import re
import unicodedata
from collections import Counter, defaultdict


_NUMBER = r'[0-9一二三四五六七八九十两]+'
_TARGET = re.compile(r'第\s*(' + _NUMBER + r')\s*篇')
_MULTIPLE = re.compile(r'(?:第\s*)?' + _NUMBER + r'\s*(?:篇\s*)?[、和及与至到～~\-]\s*(?:第\s*)?' + _NUMBER + r'\s*篇')
_TITLE = r'(?:发布标题|笔记标题|标题)'
_ARTICLE = re.compile(r'^[ \t]*(?:#{1,6}\s+)?(?:'
                      r'(' + _NUMBER + r')\s*[.．、)）]\s*(?=' + _TITLE + r'\s*[:：])|'
                      r'第\s*(' + _NUMBER + r')\s*篇(?=\s*(?:$|[·｜|:：.．、]|' + _TITLE + r')))[ \t]*')
_FIELD = re.compile(r'^(' + _TITLE + r'|正文|内容|文案|话题标签|发布话题|话题|标签)(?:调整)?'
                    r'\s*(?:[（(][^）)\n]{0,70}[）)]\s*)?(?:[:：]\s*(.*)|$)')
_TITLE_FIELDS = {'发布标题', '笔记标题', '标题'}
_TAG_FIELDS = {'话题标签', '发布话题', '话题', '标签'}
_DRAFT = re.compile(r'^(?:第\s*' + _NUMBER + r'\s*篇\s*[:：|｜·]?\s*)?(?:'
                    r'改写(?:稿|后|版)|改稿草案|重写(?:稿|后|版)|(?:改后|改完|改好|润色后|优化后|修改后|修订后)'
                    r'|优化稿|优化版|修改稿|修订稿|发布稿|最终稿|成稿)')
_SUGGESTION_HEADING = re.compile(r'^(?:第\s*' + _NUMBER + r'\s*篇\s*[·｜|]\s*)?建议稿$')
_REQUEST = re.compile(r'改写|改稿|重写|改成|改为|改一下|改一版|润色|优化|修改|调整')
_PURE_REQUEST = re.compile(r'改写|重写|润色|改一版')
_DISCUSSION = re.compile(r'分析|解读|说明|解释|建议|备选|方案|思路|举例|怎么|如何|能否|是否|为什么|什么区别|[?？]')
_REPLY_COMMENT = re.compile(r'^[#>*`]|^[-*]\s|^\d+[.、]\s|^以下|^好的|^你(?:想|希望)|'
                            r'原稿|原文|建议|供你|待确认|可改为|可以改为|可以改成|备选|改动|改写稿|[?？]')
_COMMENTARY = re.compile(r'^(?:这一稿动了什么|改动(?:说明|对照|要点)|(?:改写|改稿|修改|优化|调整|修订)(?:说明|思路|要点|理由|解析)|'
                         r'待确认|(?:有|以下|还有)?(?:[一二三四五六七八九十0-9]+[处点项个条])?需要你确认|'
                         r'如果你(?:需要|愿意)|备选(?:方案|标题)|(?:方案|版本)\s*[二三BＣBC])')
_METADATA = re.compile(r'^(?:达人(?:昵称|主页|类型)|主页链接|合作产品|发布时间|发布日期|初稿日期|'
                       r'卖点|细分场景|档期|项目名称|文件名)\s*[:：]|^https?://|'
                       r'\.(?:jpe?g|png|gif|webp|bmp|mp4|mov|docx?|xlsx?)$', re.I)


def comment_rewrite_request(instruction):
    """An editing request based on feedback, not a discussion or a request to edit a comment."""
    text = (instruction or '').strip()
    reference = re.search(r'(?:按(?:照)?|根据|参考|参照|照(?:着)?|结合|采纳|落实|依照|对照)'
                          r'[^，。？！；\n]{0,24}?(?:评论|批注|留言|意见|反馈|建议)', text)
    if not reference:
        return False
    task = text[:reference.start()] + text[reference.end():]
    if re.search(r'怎么|如何|是否|哪些|分析|总结|梳理|解释|讨论|给.{0,3}建议|修改建议|反馈给|给达人的话|'
                 r'(?:不要|不用|不必|无需|别|先不).{0,5}(?:改|调|写|生成|出稿)|'
                 r'(?:改写|修改|调整|润色|重写)(?:这条|那条|一下|这段|我的|给达人的)?(?:评论|反馈|回复)|'
                 r'(?:改|调整)(?:了什么|好了吗|了吗|过吗)|[?？]$', task):
        return False
    return bool(re.search(r'修改|改写|改稿|重写|润色|优化|调整|修订|改(?:一下|一改|下|一版|正文|这|好|完|成|为)|'
                          r'改[吧啊。！!\s]*$|(?:给|出|写|做|来)(?:我)?一版', task))


def _number(value):
    if value.isascii() and value.isdigit():
        return int(value) if len(value) < 5 else None
    digits = dict(zip('一二三四五六七八九', range(1, 10)), 两=2)
    if value in digits:
        return digits[value]
    if value.count('十') == 1:
        tens, units = value.split('十')
        if (not tens or tens in digits) and (not units or units in digits):
            return 10 * digits.get(tens, 1) + digits.get(units, 0)
    return None


def _article_markers(text):
    markers = []
    offset = 0
    for line in text.splitlines(keepends=True):
        match = _ARTICLE.match(line.rstrip('\r\n'))
        if match and not _SUGGESTION_HEADING.fullmatch(_reply_text(line)):
            markers.append((_number(match[1] or match[2]), offset, offset + match.end()))
        offset += len(line)
    return markers


def _scope(markers, number, end):
    matches = [i for i, marker in enumerate(markers) if marker[0] == number]
    if len(matches) == 1:
        i = matches[0]
        return markers[i][1], markers[i+1][1] if i+1 < len(markers) else end
    return None


def scoped_draft_locations(row, paragraphs, locations):
    """Recheck the live article boundary, including multiple articles inside one block."""
    locations = list(locations)
    if not locations:
        return []
    starts, texts, offset = {}, [], 0
    for key, (text, _, _) in paragraphs.items():
        starts[key] = offset
        texts.append(text)
        offset += len(text) + 1
    document = '\n'.join(texts)
    markers = _article_markers(document)
    if row.get('article_number') is None:
        if markers or len(_source_fields(document)['标题']) > 1:
            return []
    else:
        bounds = _scope(markers, row['article_number'], len(document))
        if not bounds:
            return []
        locations = [loc for loc in locations if bounds[0] <= starts[loc['block']] + loc['start']
                     and starts[loc['block']] + loc['end'] <= bounds[1]]
    return locations if len(locations) == 1 else []


def insertion_anchor_blocks(article, body_lines, live_lines):
    """Select whole original body blocks in their current article, in document order."""
    document = '\n'.join(live_lines.values())
    markers = _article_markers(document)
    bounds = _scope(markers, article, len(document)) if article is not None else (0, len(document))
    if not bounds or (article is None and (markers or len(_source_fields(document)['标题']) > 1)):
        return set()
    body_lines = set(body_lines)

    def is_body(line):
        label, value = _field(line)
        return (label == '正文' and value in body_lines) or (not label and line in body_lines)

    allowed, start = set(), 0
    for key, text in live_lines.items():
        if bounds[0] <= start and start + len(text) <= bounds[1]:
            lines = [s.strip() for s in text.splitlines() if s.strip()]
            if lines and all(is_body(line) for line in lines):
                allowed.add(key)
        start += len(text) + 1
    return allowed


def _field(line):
    match = _FIELD.match(line)
    if match:
        label, value = match[1], (match[2] or '').strip()
        return ('标题' if label in _TITLE_FIELDS else '话题' if label in _TAG_FIELDS else '正文'), value
    return None, ''


def _source_fields(text):
    fields = defaultdict(list)
    pending = ''
    for line in text.splitlines():
        line = _ARTICLE.sub('', line, count=1).strip()
        if not line:
            continue
        label, value = _field(line)
        if label:
            pending = '' if value else label
            if value:
                fields[label].append(value)
        elif _METADATA.search(line):
            pending = ''
        elif line.startswith(('#', '＃')) and not line.startswith('# '):
            fields['话题'].append(line)
            pending = ''
        else:
            fields[pending or '正文'].append(line)
            pending = ''
    return fields


def _reply_text(line):
    # Markdown bold markers commonly surround a label or the whole new title.
    return re.sub(r'^#{1,6}\s+', '', line.strip()).replace('**', '').replace('__', '').strip()


_PRODUCTION_HEADING = re.compile(r'(?:配图|封面|图片)(?:压字|文案)?(?:同步)?(?:修改|替换|调整|建议)(?:清单|对照表|表)?'
                                 r'|配图压字|封面[/／与和]配图')
_ADVICE_HEADINGS = {'编辑建议', '发布建议', '修改建议', '拍摄建议'}
_DRAFT_TAG_LINE = re.compile(r'^(?:(?:话题标签|发布话题|话题|标签|必备(?:话题|标签)?|必带(?:话题|标签)?)\s*[:：]\s*)?[#＃][^#＃\s]')
_TABLE_DIVIDER_CELL = re.compile(r':?-{3,}:?')


def split_draft_materials(text):
    """Recognize a separate editorial section, leaving ordinary prose and authored tables intact."""
    lines = text.splitlines(keepends=True)
    offset = 0
    previous = ''
    for i, line in enumerate(lines):
        heading = _reply_text(line).rstrip('：:').strip()
        if heading == '编辑建议（不写入正文）':
            break
        if _PRODUCTION_HEADING.fullmatch(heading) or heading in _ADVICE_HEADINGS:
            following = (row.strip() for row in lines[i+1:] if row.strip())
            header, divider = next(following, ''), next(following, '')
            cells = divider.strip('|').split('|')
            table = '|' in header and len(cells) > 1 and all(_TABLE_DIVIDER_CELL.fullmatch(cell.strip()) for cell in cells)
            labelled_list = re.match(r'^\s*(?:#{1,6}\s+|\*\*)', line) and re.match(r'(?:[-*]|\d+[.、])\s*\S', header)
            if previous and header and (table or _DRAFT_TAG_LINE.match(previous) or labelled_list):
                break
        if heading:
            previous = _reply_text(line)
        offset += len(line)
    else:
        return text, ''
    return text[:offset].rstrip(), text[offset:].strip()


def article_bounds(body, article):
    """Locate one original manuscript in a snapshot stripped of managed suggestion blocks."""
    markers = _article_markers(body)
    if article is None:
        bounds = None if markers else (0, len(body))
    else:
        bounds = _scope(markers, article, len(body))
    if not bounds:
        return None
    source = body[bounds[0]:bounds[1]]
    if len(_source_fields(source)['标题']) > 1:
        return None
    # A human-authored or externally edited suggestion section cannot safely
    # be stripped by its display name. Only the service knows its owned blocks.
    if any(_SUGGESTION_HEADING.fullmatch(_reply_text(line)) for line in source.splitlines()):
        return None
    return bounds


_COMPLETE_REQUEST = re.compile(r'整篇|整稿|全文|全篇|整份|整版|完整(?:版|稿|的?文案|脚本|正文)|从头到尾')
_FINAL_COPY = re.compile(r'最终(?:的)?(?:版本|版|稿件|稿|文案|正文|脚本)|最后(?:的)?(?:一版|版本|稿件)|终稿|定稿|发布版|完整(?:稿件|稿|版|文案|正文|脚本)|全文')


def final_draft_request(instruction):
    """Recognize an editor asking for the agreed copy at the end of a conversation."""
    text = (instruction or '').strip()
    if not _FINAL_COPY.search(text):
        return False
    if re.search(r'(?:不要|不用|不必|先别|无需|先不).{0,8}(?:最终|终稿|定稿|完整稿|全文)|'
                 r'(?:什么是|什么叫|解释|分析|评价|评估|审阅|审核|对比|比较).{0,10}(?:最终|终稿|定稿)|'
                 r'(?:最终版|最终稿|定稿|终稿).{0,5}(?:的区别|是什么意思|合适吗|怎么样|如何使用)|'
                 r'反馈.{0,4}(?:最终版|终稿)|给达人的(?:话|回复|意见)', text):
        return False
    return bool(re.search(r'给|发我|出一|生成|整理|输出|汇总|合并|整合|形成|写成|写一|产出|拿到|要一|请.{0,8}定稿', text)
                or re.fullmatch(r'(?:第\s*'+_NUMBER+r'\s*篇\s*)?(?:最终稿|最终版|最终版本|终稿|定稿)[吧。！!\s]*', text))


def _article_choice(message):
    selected = {_number(match[1]) for match in _TARGET.finditer(message)}
    ambiguous = (_MULTIPLE.search(message) or len(selected) > 1 or
                 re.search(r'所有篇|每一篇|每篇|全部稿件|另(?:外)?一篇|下一篇|换一篇', message))
    return (None, True) if ambiguous else (next(iter(selected), None), bool(selected))


def same_numbered_article(before, after, article):
    """Carry a discussion across versions only with text unique to the same numbered section."""
    def identifying_lines(body):
        markers = _article_markers(body)
        bounds = _scope(markers, article, len(body))
        if not bounds:
            return set()
        start, end = bounds
        after_marker = next(stop for number, _, stop in markers if number == article)
        outside = _normal(body[:start] + '\n' + body[end:])
        lines = {_normal(line) for line in body[after_marker:end].splitlines()}
        return {line for line in lines if len(line) >= 6 and line not in outside}
    return bool(identifying_lines(before) & identifying_lines(after))


def final_article_from_history(instruction, body, turns, version_id, same_source_article=None):
    """Use the latest single selection that still identifies the same manuscript section."""
    markers = {n for n,_,_ in _article_markers(body)}
    if len(markers) < 2 or _article_choice(instruction)[1] or not final_draft_request(instruction):
        return None
    for turn in reversed(turns):
        old_version = turn.get('version_id')
        if old_version != version_id and same_source_article is None:
            break
        selected, specified = _article_choice(turn.get('user') or '')
        if specified:
            if selected in markers and (old_version == version_id or same_source_article(old_version, selected)):
                return selected
            return None
    return None


def final_revision_dialogue(instruction, body, turns, version_id, article, same_source_article):
    """Project the permitted conversation and tag its latest draft based on the current source text."""
    markers = _article_markers(body)
    requested, specified = _article_choice(instruction)
    target = requested if specified else article
    if target is None and len(markers) == 1 and not specified:
        target = markers[0][0]
    if markers and (target is None or not _scope(markers, target, len(body))):
        return []
    active = None
    result = []
    draft, draft_index = None, None
    for turn in turns:
        source_state = 'unchanged' if turn.get('version_id') == version_id else same_source_article(turn.get('version_id'), target)
        if not source_state:
            active = None
            continue
        selected, specified = _article_choice(turn.get('user') or '')
        if specified:
            active = selected
        if markers and len(markers) > 1 and active != target:
            continue
        if selected is not None and selected != target:
            continue
        result.append(turn)
        if source_state == 'unchanged':
            candidate = whole_draft(turn.get('user'), turn.get('assistant'), body, draft, context_article=target)
            if candidate and candidate['article'] == target:
                draft, draft_index = candidate, len(result) - 1
        else:
            draft, draft_index = None, None
    if draft is not None:
        result[draft_index] = dict(result[draft_index], assistant=draft['text'], final_working_copy=True)
    return result


_EDIT_REQUEST = re.compile(r'改写|重写|润色|改稿|重做|优化|调整|修改|改(?:一|一下|下|成|为|短|长)|'
                           r'把.{1,20}改|(?:整理|输出|给我|发我|写出).{0,10}(?:完整|整篇|全文|终稿|成稿)')
_PART_REQUEST = re.compile(r'开头|开场|首段|第一句|首句|结尾|收尾|末段|最后一[句段]|第\s*' + _NUMBER
                           + r'\s*[句段]|[这那一两几][句段]|[只仅](?:改|调整|优化|修改|要|润色|重写|动)|'
                             r'(?:改写|优化|调整|改|润色|重写|换)(?:一下|一?个|下)?(?:文章的?|笔记的?|这篇的?)?'
                             r'(?:标题|话题|标签|小标题|关键词)|(?:标题|话题|标签|小标题).{0,5}(?:改|换|短|长)')
_FOLLOWUP = re.compile(r'再|继续|短一?点|长一?点|简短|精简|压缩|缩短|缩到|缩成|'
                       r'(?:自然|口语化?|生活化|少|多)(?:一?点|一些)|'
                       r'换|删|加|补|保留|去掉|收一收|不要(?:这么|那么)')
_OPTIONS = re.compile(r'(?:[多几两二三四五六2-9]|不同)\s*(?:个|份|种|套)?\s*(?:版本|方案|写法|备选|版)|'
                      r'给.{0,8}备选')
_OPTION_HEADING = re.compile(r'^(?:[（(【]?)(?:(?:版本|方案|写法|备选|选项)\s*[一二三四五12345A-E]|'
                             r'第[一二三四五12345]版|[A-E]版)(?=\s|[:：、.)）】|｜·]|$)', re.I)
_EXPLANATION = re.compile(r'^(?:这(?:一|个)?(?:稿|版|次).{0,6}(?:改了什么|调了什么|动了什么|修改说明|调整说明|改动)|'
                          r'(?:修改|改动|改稿|改写|调整|优化)(?:了什么|点|内容对照|说明|思路|理由|依据|对比|清单)|'
                          r'(?:以下|还有|有)?(?:[一二两三四五六七八九十\d]+[处点项条个])?(?:待|需(?:要)?(?:你)?)(?:确认|补充|核实|核对|补)|'
                          r'(?:[一二两三四五六七八九十\d]+[处点项条个])?顺带提醒|补充说明|写作说明|为什么(?:这样|这么)改|自查(?:说明|结果)|如果你(?:需要|愿意|想)|'
                          r'以上(?:是|就是)(?:我|这|本|改)|备选标题)')
_EDITORIAL_HEADING = re.compile(r'说明|改动|改了什么|动了什么|待确认|需要.{0,6}(?:确认|核实|补充)|'
                                r'核对项|自查|调整点|调整清单|修改清单|风险提示|为什么这样写')
_PREFACE = re.compile(r'^(?:好的|可以[，,。]|没问题|下[面列文]|以下|这是.{0,16}(?:改写|修改|建议稿)|'
                      r'我(?:把|将|会|已|按|先|帮你)|给你一版)')
_FULL_HEADING = re.compile(r'^(?:第\s*' + _NUMBER + r'\s*篇\s*[·：:｜|]?\s*)?'
                           r'(?:完整(?:改写|修改|修订|建议)?(?:稿|版|文案|脚本)|建议稿|定稿|最终版)')


def _copy_parts(reply):
    """Read the one manuscript the model returned, preserving its own paragraph breaks."""
    lines = reply.splitlines()
    copy, named, labels = [], set(), set()
    wrapped = False
    first_plain = None
    for index, line in enumerate(lines):
        clean = _reply_text(line)
        if not clean:
            if copy and copy[-1]:
                copy.append('')
            continue
        if _OPTION_HEADING.match(clean):
            return None
        editorial = re.match(r'^\s*(?:#{1,6}\s+|\*\*)', line) and _EDITORIAL_HEADING.search(clean)
        if editorial or _EXPLANATION.match(clean) or _COMMENTARY.match(clean):
            if copy:
                break
            continue
        if clean.startswith(('```', '~~~')) or re.fullmatch(r'[-—_*]{3,}', clean):
            continue
        if _DRAFT.match(clean) or _FULL_HEADING.match(clean):
            if wrapped or copy:
                return None
            wrapped = True
            named.update(_number(m[1]) for m in _TARGET.finditer(clean))
            continue
        if marker := _ARTICLE.match(clean):
            named.add(_number(marker[1] or marker[2]))
            if not (clean := clean[marker.end():].strip('·：:｜| ').strip()):
                continue
        label, value = _field(clean)
        # Some replies use the manuscript's actual title as a Markdown heading.
        if not label and not copy and re.match(r'^\s*#{1,3}\s+', line):
            if wrapped or any(_field(_reply_text(s))[0] == '正文' for s in lines[index+1:]):
                label, value = '标题', clean
        if label:
            if label in labels:
                return None
            labels.add(label)
            clean = f'{label}：{value}'
        elif not copy and _PREFACE.match(clean):
            continue
        elif '话题' in labels and not clean.startswith(('#', '＃')):
            break
        elif first_plain is None and not wrapped and not labels:
            first_plain = clean
        copy.append(clean)
    # Preamble that we could not distinguish from an analysis should never
    # travel into the Feishu document along with the draft.
    if first_plain and labels:
        return None
    text = '\n'.join(copy).strip()
    fields = _source_fields(text)
    return text, fields, named, wrapped, labels


def _retains_prior_copy(current, previous, instruction=''):
    """A local follow-up may replace a complete suggestion only with the rest of that draft present."""
    old_fields = _source_fields(previous)
    if any(old_fields[key] and not current[key] for key in ('标题', '话题')):
        return False
    prior_lines = old_fields['正文']
    old = _normal(' '.join(prior_lines))
    new = _normal(' '.join(current['正文']))
    if not old or len(new) < len(old) * .45:
        return False
    width = min(5, len(old))
    old_phrases = {old[i:i+width] for i in range(len(old)-width+1)}
    new_phrases = {new[i:i+width] for i in range(len(new)-width+1)}
    if len(old_phrases & new_phrases) < .30 * len(old_phrases):
        return False
    if len(prior_lines) == 1:
        prior_lines = [part for part in re.split(r'(?<=[。！？；!?;])', prior_lines[0]) if part.strip()]
    if re.search(r'开头|首[段句]|开场|第一[段句]', instruction):
        retained = prior_lines[1:]
    elif re.search(r'结尾|收尾|末[段句]|最后一[段句]', instruction):
        retained = prior_lines[:-1]
    else:
        return True
    for line in retained:
        phrase = _normal(line)
        if len(phrase) < width:
            continue
        pieces = {phrase[i:i+width] for i in range(len(phrase)-width+1)}
        if len(pieces & new_phrases) < .50 * len(pieces):
            return False
    return True


def suggestion_followup_request(instruction, article):
    """A request to revise the last delivered copy, rather than discuss it or return just an excerpt."""
    if not instruction or _OPTIONS.search(instruction) or _MULTIPLE.search(instruction):
        return False
    targets = {_number(m[1]) for m in _TARGET.finditer(instruction)}
    if targets and targets != {article}:
        return False
    if re.search(r'换(?:一?篇|个?话题)|另(?:一|外一)篇|下(?:一|两)篇|新(?:话题|稿件)|'
                 r'分析|解释|为什么|怎么(?:看|改|优化|调整|润色|写)|如何|是否|是不是|要不要|有没有|有什么|你觉得|评价|审核|核对|梳理|总结|看看|'
                 r'发给|给达人|反馈|记住|建议怎么|给.{0,4}(?:建议|思路)|先不(?:改稿|修改)|'
                 r'(?:只|仅)(?:需|需要|想要|用)?(?:给|要|输出|返回|写|发|看)|'
                 r'(?:给|写|列|输出|提供|来)(?:给?我)?[一两二三四五几0-9]+句|'
                 r'(?:给|要|写|列|出)(?:我)?[一两二三四五几多0-9]+(?:个|条|句|版)(?:.{0,4}(?:标题|开头|结尾|句子|写法)|[，。！!?？ ]*$)|'
                 r'几个标题|备选|不用全文|不要(?:整篇|全文)|(?:原稿|原文)的?(?:开头|结尾|标题)', instruction):
        return False
    local = _PART_REQUEST.search(instruction) or re.search(r'标题|语气|口吻|风格|上(?:一)?版|这版|建议稿', instruction)
    edit = _EDIT_REQUEST.search(instruction) or _FOLLOWUP.search(instruction)
    return bool((local and edit) or re.fullmatch(r'(?:请|可以|能不能)?(?:再|稍微|更)?'
                r'(?:短|长|自然|口语化?|精简|简洁|精炼|生活化)(?:一?点|一些|一下)[吧吗呢！!。?？\s]*', instruction.strip()))


def whole_draft(instruction, reply, body, previous_draft=None, *, context_article=None):
    """Return one verified whole-manuscript suggestion. Pass only trusted same-script history."""
    if not all(isinstance(s, str) and s.strip() for s in (instruction, reply, body)):
        return None
    if _MULTIPLE.search(instruction) or _OPTIONS.search(instruction):
        return None
    final = final_draft_request(instruction)
    if not final and re.search(r'分析|评估|点评|解读|解释|怎么改|如何改|(?:给|提).{0,3}(?:修改)?建议|先.{0,6}(?:思路|方案)|'
                               r'(?:不要|不用|不必|先别|无需|先不)(?:改写|改稿|修改|重写|润色|出稿)(?=[。！!\s]*$)', instruction):
        return None
    has_prior = (isinstance(previous_draft, dict) and 'article' in previous_draft
                 and isinstance(previous_draft.get('text'), str) and bool(previous_draft['text'].strip()))
    comment_edit = comment_rewrite_request(instruction)
    full = final or bool(_COMPLETE_REQUEST.search(instruction))
    local = bool(_PART_REQUEST.search(instruction)) and not full
    full = full or (comment_edit and not local)
    edit = final or comment_edit or bool(_EDIT_REQUEST.search(instruction))
    if local and not has_prior:
        return None
    publication, appendix = split_draft_materials(reply)
    parts = _copy_parts(publication)
    if not parts:
        return None
    text, fields, named, wrapped, labels = parts
    structured = {'标题', '正文'} <= labels and bool(fields['标题'] and fields['正文'])
    if not (edit or structured or has_prior and _FOLLOWUP.search(instruction)):
        return None
    requested = {_number(m[1]) for m in _TARGET.finditer(instruction)}
    markers = _article_markers(body)
    if len(requested) > 1 or len(named) > 1 or None in requested | named:
        return None
    if requested:
        article = next(iter(requested))
    elif context_article is not None and not local:
        article = context_article
    elif has_prior:
        article = previous_draft['article']
    elif len(markers) <= 1:
        article = markers[0][0] if markers else None
    else:
        return None
    if named and named != {article}:
        return None
    bounds = article_bounds(body, article)
    if not bounds:
        return None
    source = _source_fields(body[bounds[0]:bounds[1]])
    prose = fields['正文']
    if not prose or source['标题'] and not fields['标题']:
        return None
    followup = local or not (edit or structured)
    if followup:
        if previous_draft['article'] != article or not _retains_prior_copy(fields, previous_draft['text'], instruction):
            return None
    if not (fields['标题'] or wrapped):
        # Raw prose has no draft boundary; require manuscript correspondence
        # and avoid treating editorial advice addressed to the author as copy.
        if not followup and not _retains_prior_copy(fields, '\n'.join(source['正文'])):
            return None
        if any(re.match(r'^(?:建议|可以[先把将]|你(?:可以|应该|需要)|我(?:认为|建议)|无法|请提供)', s) for s in prose):
            return None
    if len(prose) == 1:
        if len(source['正文']) > 1 and not (full and fields['标题']):
            return None
        if not full and not fields['标题'] and not followup:
            return None
    heading = '建议稿' if article is None else f'第{article}篇 · 建议稿'
    draft = dict(article=article, heading=heading, text=text)
    if appendix:
        draft['appendix'] = appendix
    return draft


def _reply_fields(reply, instruction):
    fields = defaultdict(list)
    started = False
    pending = ''
    for line in split_draft_materials(reply)[0].splitlines():
        clean = _reply_text(line)
        if not clean:
            continue
        label, value = _field(clean)
        heading = bool(re.match(r'^#{1,6}\s+', line.strip()))
        if _COMMENTARY.match(clean) or clean.startswith(('```', '~~~', '---', '——以下')):
            if started:
                break
            continue
        if label and (started or (_REQUEST.search(instruction) and not _DISCUSSION.search(instruction))):
            started = True
            pending = '' if value else label
            if value:
                fields[label].append(value)
        elif not started:
            if _DRAFT.match(clean) and (heading or len(clean) <= 40):
                started = True
        elif heading:
            break
        else:
            fields[pending or '正文'].append(clean)
            pending = ''
    return fields, started


def _normal(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).lower() if c.isalnum())


def _features(text):
    clean = _normal(text)
    return clean, {clean[i:i+2] for i in range(len(clean)-1)}, {clean[i:i+4] for i in range(len(clean)-3)}


def _similarity(new, old):
    text, pairs, quads = new
    original, source_pairs, source_quads = old
    if text and text == original:
        return 1.0
    shared_quads = len(quads.intersection(source_quads))
    if len(text) < 6 or not shared_quads:
        return 0
    overlap = len(pairs.intersection(source_pairs))
    score = .74 * overlap / len(pairs) + .26 * overlap / len(source_pairs)
    if shared_quads >= 5 and overlap >= 12:
        score += .09
    return score


def _paragraph_groups(text, lines, reply=False):
    """Preserve authored blank-line boundaries while indexing parsed body lines."""
    group, index = 0, 0
    result = []
    for raw in text.splitlines():
        if not raw.strip():
            group += 1
            continue
        if index == len(lines):
            break
        value = _reply_text(raw) if reply else _ARTICLE.sub('', raw, count=1).strip()
        _, field_value = _field(value)
        if (field_value or value) == lines[index]:
            result.append(group)
            index += 1
    return result if len(result) == len(lines) else []


def _match_body(original, revised, source_text, reply_text):
    """Use distinctive wording and order; never pair unrelated paragraphs by index."""
    if len(original) > 300 or len(revised) > 200:
        return {}
    if (len(original) == 1 and re.search(r'(?m)^\s*(?:正文|内容)\s*[:：]', source_text)
            and any(_field(_reply_text(line))[0] == '正文' for line in reply_text.splitlines())):
        return dict.fromkeys(range(len(revised)), 0)
    old = [_features(line) for line in original]
    matches = []
    for j, line in enumerate(revised):
        new = _features(line)
        ranked = sorted(((_similarity(new, features), i) for i, features in enumerate(old)), reverse=True)
        if ranked:
            score, i = ranked[0]
            if score >= .38 and (len(ranked) == 1 or score - ranked[1][0] >= .10):
                matches.append((j, i, score))
    # A rewrite can repeat or move phrases from another section. Keep the best
    # ordered chain and leave incompatible lines for a person to locate.
    totals, previous = [], []
    for index, (_, i, score) in enumerate(matches):
        total, parent = max(((totals[k], k) for k in range(index) if matches[k][1] <= i), default=(0, -1))
        totals.append(total + score)
        previous.append(parent)
    chosen = {}
    if matches:
        k = max(range(len(totals)), key=totals.__getitem__)
        while k >= 0:
            j, i, _ = matches[k]
            chosen[j] = i
            k = previous[k]
    # New wording between two matches to the same paragraph belongs to that
    # candidate. New wording at a boundary has no unambiguous origin.
    ordered = sorted(chosen)
    for left, right in zip(ordered, ordered[1:]):
        if chosen[left] == chosen[right]:
            chosen.update((j, chosen[left]) for j in range(left+1, right))
    source_groups = _paragraph_groups(source_text, original)
    reply_groups = _paragraph_groups(reply_text, revised, reply=True)
    if source_groups and reply_groups:
        for group in set(reply_groups):
            indexes = [j for j, g in enumerate(reply_groups) if g == group]
            anchors = [chosen[j] for j in indexes if j in chosen]
            if len(anchors) < 2 or len({source_groups[i] for i in anchors}) != 1:
                continue
            # A source section with a single prose paragraph may be reflowed
            # into several lines. Give the entire paragraph to the one mark.
            members = [i for i, g in enumerate(source_groups) if g == source_groups[anchors[0]]]
            prose = [i for i in members if not original[i].endswith(('：', ':'))]
            if len(prose) == 1 and prose[0] in anchors:
                for j in indexes:
                    if not revised[j].endswith(('：', ':')):
                        chosen.setdefault(j, prose[0])
    return chosen


def draft_changes(instruction, reply, body):
    """Return suggested rows plus coverage. Ordinary dialogue returns ([], None)."""
    if not all(isinstance(v, str) for v in (instruction, reply, body)):
        return [], None
    revised, started = _reply_fields(reply, instruction)
    plain = not started
    if not started:
        lines = [line.strip() for line in reply.splitlines() if line.strip()]
        if (not _PURE_REQUEST.search(instruction) or _DISCUSSION.search(instruction) or not lines
                or any(_REPLY_COMMENT.search(line) for line in lines)):
            return [], None
        revised = {'正文': lines}
    rows, omitted = [], []

    def coverage(reason):
        return rows, dict(suggested=len(rows), unmatched=len(omitted), complete=not omitted and bool(revised),
                          reason=reason, unmatched_notes=omitted)

    def unresolved(reason):
        omitted.extend(line for lines in revised.values() for line in lines)
        return coverage(reason)

    if (re.search(r'备选|多个版本|[两二三四五2345](?:个版本|版(?:方案|稿子))', instruction)
            or any(re.match(r'^(?:版本|方案)\s*[一二三123ABC](?:[.、:： \t]|$)', _reply_text(line)) for line in reply.splitlines())):
        return [], dict(suggested=0, unmatched=0, complete=False, reason='这条回复提供了多个方案，请先选定要写回的一版。',
                        unmatched_notes=[])
    markers = _article_markers(body)
    requested = {_number(m[1]) for m in _TARGET.finditer(instruction)}
    named = {_number(m[1]) for line in reply.splitlines() if _DRAFT.match(_reply_text(line))
             for m in _TARGET.finditer(_reply_text(line))}
    article = None
    scoped_body = body
    if markers or requested or named:
        targets = requested or (named if len(markers) <= 1 else set())
        if not targets and len(markers) == 1:
            targets = {markers[0][0]}
        if _MULTIPLE.search(instruction) or len(targets) != 1 or None in targets or (named and targets != named):
            return unresolved('这份文档的篇目范围无法唯一确定。')
        article = next(iter(targets))
        bounds = _scope(markers, article, len(body))
        if not bounds:
            return unresolved(f'当前原稿中无法确定第{article}篇的范围。')
        scoped_body = body[bounds[0]:bounds[1]]
    source = _source_fields(scoped_body)
    if len(source['标题']) > 1:
        return unresolved('原稿中有多个标题，暂时无法确定本条回复对应哪一篇。')
    if plain:
        # An ordinary answer can quote the manuscript. Only interpret unlabelled
        # prose as a rewrite when changed wording retains a strong source match.
        if len(source['正文']) > 300 or len(revised['正文']) > 200:
            return [], None
        originals = [_features(line) for line in source['正文']]
        strong = 0
        for line in revised['正文']:
            new = _features(line)
            scores = sorted((_similarity(new, old) for old in originals), reverse=True)
            if (scores and scores[0] >= .55 and (len(scores) == 1 or scores[0]-scores[1] >= .10)
                    and line not in source['正文']):
                strong += 1
        if not strong or 2*strong < len(revised['正文']):
            return [], None
    prefix = f'第{article}篇 · ' if article is not None else ''

    def add(label, quote, lines):
        note = '\n'.join(lines)
        if quote == note:
            return
        if not quote or scoped_body.count(quote) != 1 or len(note) > 4000:
            omitted.extend(lines)
            return
        digest = hashlib.sha256(f'{article}|{label}|{quote}'.encode()).hexdigest()[:20]
        rows.append(dict(id='draft:'+digest, quotes=[], recovered=[quote], note=note, observation=prefix+label,
                         location=prefix+label, draft_candidate=True, article_number=article))

    for label in ('标题', '正文', '话题'):
        lines = revised.get(label, [])
        if not lines:
            continue
        original = source[label]
        if label != '正文':
            if len(original) == len(lines) == 1:
                add(label, original[0], lines)
            else:
                omitted.extend(lines)
            continue
        mapping = _match_body(original, lines, scoped_body, reply)
        matched = defaultdict(list)
        for index, line in enumerate(lines):
            if index in mapping:
                matched[mapping[index]].append(line)
            else:
                omitted.append(line)
        for i, group in matched.items():
            add(f'正文第{i+1}段', original[i], group)
    if not revised:
        return coverage('未能从这条回复中分离出改稿正文。')
    reason = '部分新稿文字缺少能唯一对应的原文。' if omitted else '已核对本条回复中的改稿。'
    rows, detail = coverage(reason)
    if omitted:
        remaining = Counter(omitted)
        notes = []
        for line in reply.splitlines():
            clean = _reply_text(line)
            label, value = _field(clean)
            note = value if label else clean
            if remaining[note]:
                remaining[note] -= 1
                notes.append(note)
        detail['insertion_scope'] = dict(article=article, body_lines=source['正文'], notes=notes)
    return rows, detail
