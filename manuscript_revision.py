"""Read-only comparison of saved manuscript versions and verified AI drafts."""
from difflib import SequenceMatcher

from annotation_drafts import article_bounds, whole_draft
from content import package_text
from feishu_revision_diff import CannotAlign, Line, _diff, publication_revision_parts


def _parts_rows(parts):
    rows = [dict(parts=[])]
    for kind, text in parts:
        if kind == 'delete':
            rows[-1]['parts'].append(dict(kind=kind, text=text))
            continue
        for index, line in enumerate(text.split('\n')):
            if index:
                rows.append(dict(parts=[]))
            if line:
                rows[-1]['parts'].append(dict(kind=kind, text=line))
    return rows


def revision_rows(before, after):
    old, new = before.split('\n'), after.split('\n')
    rows = []
    for kind, i, j, x, y in SequenceMatcher(None, old, new, autojunk=max(len(old),len(new))>1000).get_opcodes():
        if kind == 'replace':
            rows.extend(_parts_rows(_diff('\n'.join(old[i:j]), '\n'.join(new[x:y]))))
        else:
            if kind in ('replace', 'delete'):
                rows.extend(dict(deleted=True,parts=[dict(kind='delete', text=line)]) for line in old[i:j])
            if kind in ('equal', 'replace', 'insert'):
                name = 'equal' if kind == 'equal' else 'insert'
                rows.extend(dict(parts=[dict(kind=name, text=line)]) for line in new[x:y])
    return rows


def _saved_version(store, c, script, current, package):
    before_id = current['parent_id']
    if not before_id:
        return None
    previous = store.one(c, 'versions', before_id)
    if previous['script_id'] != script['id']:
        return None
    old_package = store.package_for(c, previous, script)
    old_body, new_body = old_package['body'], package['body']
    if package_text(dict(old_package, body='')) == package_text(dict(package, body='')):
        before, after = old_body, new_body
    else:
        before, after = package_text(old_package), package_text(package)
    if before == after:
        return None
    return dict(id='version', label=f"V{previous['number']} → V{current['number']} · 版本改动",
                before_id=previous['id'], before_number=previous['number'], after_number=current['number'],
                rows=revision_rows(before, after))


def _latest_draft(store, c, script_id):
    runs = c.execute("""SELECT r.snapshot, (SELECT content FROM run_steps s
             WHERE s.run_id=r.id AND s.stage='审核对话' ORDER BY s.rowid DESC LIMIT 1) AS answer
        FROM runs r WHERE r.script_id=? AND r.status='completed' AND r.mode='review'
          AND json_extract(r.snapshot,'$.dialogue')=1
          AND COALESCE(json_extract(r.snapshot,'$.legacy_private_reply'),0)=0
          AND COALESCE(json_extract(r.snapshot,'$.context_erased'),0)=0
          AND EXISTS (SELECT 1 FROM run_steps s WHERE s.run_id=r.id AND s.stage='审稿结构化结果'
            AND json_valid(s.content) AND json_extract(s.content,'$.kind')='answer')
        ORDER BY r.rowid DESC LIMIT 20""", (script_id,))
    for row in runs:
        snap = store._decode_run(dict(row))['snapshot']
        version = snap['version']
        if not row['answer'] or (version.get('package') or {}).get('sheets'):
            continue
        body = store._final_sources(c, snap)[0] if version.get('package') else version.get('content', '')
        draft = whole_draft(snap.get('instruction'), row['answer'], body, snap.get('suggestion_followup'),
                            context_article=snap.get('final_draft_article'))
        if not draft:
            continue
        bounds = article_bounds(body, draft['article'])
        if not bounds:
            continue
        scope = f"第{draft['article']}篇 · " if draft['article'] is not None else ''
        before = body[slice(*bounds)].strip()
        try:
            lines = [Line(str(index), 0, line) for index, line in enumerate(before.split('\n'))]
            draft_rows = _parts_rows((part['kind'], part['text'])
                                     for part in publication_revision_parts(lines, draft['text']))
        except CannotAlign:
            draft_rows = revision_rows(before, draft['text'])
        return dict(id='draft', label=scope+'AI 改稿', before_id=version['id'], before_number=version['number'],
                    rows=draft_rows, comment_scope=before if draft['article'] is not None else None)
    return None


def manuscript_revision(store, script_id):
    with store.db() as c:
        script = store.one(c, 'scripts', script_id)
        current = store.one(c, 'versions', script['current_version_id'])
        package = store.package_for(c, current, script)
        version = _saved_version(store, c, script, current, package)
        draft = _latest_draft(store, c, script_id)
        views = [draft, version] if draft and draft['before_id'] == current['id'] else [version, draft]
        return dict(views=[view for view in views if view])
