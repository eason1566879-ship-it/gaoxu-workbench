"""Conservative field projection from explicit manuscript labels, without editing source text."""
import re

TITLE = re.compile(r'^\s*(?:发布标题|笔记标题|标题)\s*[:：]\s*(.*?)\s*$')
TAGS = re.compile(r'^\s*(?:话题标签|发布话题|话题|标签)\s*[:：]\s*(.*?)\s*$')
FIELD_LINE = re.compile(r'^\s*[^:：\n]{1,20}[:：]')
HASHTAGS = re.compile(r'(?:[#＃][^\s#＃][^#＃]*)+')
FILENAME = re.compile(r'\.(?:docx?|xlsx?|csv|txt|md)$', re.I)


def _label_value(lines, index, value):
    if value:
        return value
    for line in lines[index+1:]:
        if line.strip():
            return '' if FIELD_LINE.match(line) else line.strip()
    return ''


def _tags(value):
    # Match the editor: hashes and punctuation delimit tags; spaces belong to a tag.
    tags = list(dict.fromkeys(part.strip() for part in re.split(r'[#＃,，、;；\r\n]+', value) if part.strip()))
    return tags if 0 < len(tags) <= 30 and all(len(tag) <= 100 for tag in tags) else None


def extract_manuscript_fields(body, sheets=None):
    """Only a unique title marker and explicit tag lists are authoritative.

    Table coordinates remain the source of truth; never parse their flattened text
    as free-form labels, since a title marker could belong to a spoken script cell.
    """
    if sheets or not isinstance(body, str):
        return {}
    lines = body.splitlines()
    titles = [(i, match[1]) for i, line in enumerate(lines) if (match := TITLE.fullmatch(line))]
    fields = {}
    if len(titles) == 1:
        i, text = titles[0]
        title = _label_value(lines, i, text)
        if title and len(title) <= 200 and not HASHTAGS.fullmatch(title):
            fields['publish_title'] = title
    labels = [(i, match[1]) for i, line in enumerate(lines) if (match := TAGS.fullmatch(line))]
    if len(labels) == 1:
        i, text = labels[0]
        tags = _tags(_label_value(lines, i, text))
    elif len(labels) > 1:
        tags = None
    else:
        tags = _tags(' '.join(line.strip() for line in lines if HASHTAGS.fullmatch(line.strip())))
    if tags:
        fields['tags'] = tags
    return fields


def _filename_placeholder(title, package, task_title):
    source = package.get('source') or {}
    return bool(isinstance(title, str) and FILENAME.search(title.strip()) and
                title.strip() in (str(source.get('name', '')).strip(), str(task_title).strip()))


def prepare_import_package(package, task_title=''):
    """Apply fields for a new source import; explicit independent values win."""
    if not isinstance(package, dict) or not isinstance(package.get('source'), dict):
        return package
    result = dict(package)
    detected = extract_manuscript_fields(package.get('body', ''), package.get('sheets'))
    title = package.get('publish_title', '')
    if isinstance(title, str) and (not title or _filename_placeholder(title, package, task_title)):
        result['publish_title'] = detected.get('publish_title', '')
    tags = package.get('tags', [])
    if isinstance(tags, (str, list)) and not tags and detected.get('tags'):
        result['tags'] = detected['tags']
    return result


def adopt_manuscript_fields(current, observed, task_title=''):
    """Update fields that still track old source text, preserving independent edits."""
    result = dict(current, body=observed['body'], sheets=observed.get('sheets', []), source=observed.get('source', {}))
    old = extract_manuscript_fields(current.get('body', ''), current.get('sheets'))
    new = extract_manuscript_fields(observed.get('body', ''), observed.get('sheets'))
    title = current.get('publish_title', '')
    placeholder = _filename_placeholder(title, current, task_title)
    derived_title = old.get('publish_title') and title == old['publish_title']
    if not title or placeholder or derived_title:
        # A vanished/ambiguous source title must not leave a stale derived value.
        if new.get('publish_title'):
            result['publish_title'] = new['publish_title']
        elif placeholder or derived_title:
            result['publish_title'] = ''
    tags = current.get('tags', [])
    if not tags or (old.get('tags') and tags == old['tags']):
        if new.get('tags'):
            result['tags'] = new['tags']
        elif old.get('tags'):
            result['tags'] = []
    return result
