"""Project content forms, separate from the manuscript's media/file format."""
import json
from domain import Conflict, EditConflict, ValidationError, merge_edited_fields, now, required, rows, uid


def same_content_form(snapshot, script):
    return snapshot.get('script', {}).get('content_form_id') == script.get('content_form_id')


class ContentFormsMixin:
    @staticmethod
    def init_content_forms(c):
        c.executescript('''
          CREATE TABLE IF NOT EXISTS content_forms (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            name TEXT NOT NULL, brief TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
          CREATE UNIQUE INDEX IF NOT EXISTS content_forms_name ON content_forms(project_id,name COLLATE NOCASE);
          CREATE TABLE IF NOT EXISTS version_content_forms (
            version_id TEXT PRIMARY KEY REFERENCES versions(id), payload TEXT NOT NULL);
        ''')
        if 'content_form_id' not in {row['name'] for row in c.execute('PRAGMA table_info(scripts)')}:
            c.execute('ALTER TABLE scripts ADD COLUMN content_form_id TEXT REFERENCES content_forms(id)')
        c.execute('CREATE INDEX IF NOT EXISTS scripts_content_form ON scripts(content_form_id)')
        for action in ('UPDATE', 'DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_version_content_forms_{action} BEFORE {action} ON version_content_forms BEGIN SELECT RAISE(ABORT, '历史记录不可修改'); END")

    def checked_content_form(self, c, project_id, content_form_id):
        if content_form_id in (None, ''):
            return None
        if not isinstance(content_form_id, str):
            raise ValidationError('内容形式不正确')
        form = self.one(c, 'content_forms', content_form_id)
        if form['project_id'] != project_id:
            raise ValidationError('内容形式不属于当前项目')
        return form

    def content_form_for(self, c, script):
        return self.checked_content_form(c, script['project_id'], script.get('content_form_id'))

    @staticmethod
    def version_content_form(c, version_id):
        record = c.execute('SELECT payload FROM version_content_forms WHERE version_id=?', (version_id,)).fetchone()
        return json.loads(record['payload']) if record else None

    def content_forms(self, project_id=None):
        with self.db() as c:
            return rows(c.execute('SELECT * FROM content_forms' + (' WHERE project_id=?' if project_id else '') + ' ORDER BY created_at,id', (project_id,) if project_id else ()))

    def create_content_form(self, project_id, name, brief=''):
        with self.db(True) as c:
            self.one(c, 'projects', project_id)
            return self._insert_content_form(c, project_id, name, brief)

    def _insert_content_form(self, c, project_id, name, brief='', *, reuse=False):
        name = required(name, '内容形式名称', 100)
        if not isinstance(brief, str) or len(brief) > 100000:
            raise ValidationError('内容形式要求最多支持 100,000 字符')
        brief = brief.strip()
        existing = c.execute('SELECT * FROM content_forms WHERE project_id=? AND name=? COLLATE NOCASE', (project_id, name)).fetchone()
        if existing:
            if reuse and (not brief or existing['brief'] == brief):
                return dict(existing)
            if reuse:
                raise ValidationError('项目已有同名形式，且形式要求不同。请换一个名称，或切回选择已有形式。')
            raise ValidationError('当前项目已有这个内容形式，请使用已有分类')
        stamp = now()
        item = dict(id=uid(), project_id=project_id, name=name, brief=brief, created_at=stamp, updated_at=stamp)
        c.execute('INSERT INTO content_forms VALUES (:id,:project_id,:name,:brief,:created_at,:updated_at)', item)
        self.event(c, project_id, None, '新建内容形式', name)
        return item

    def update_content_form(self, content_form_id, name, brief='', base=None):
        name = required(name, '内容形式名称', 100)
        if not isinstance(brief, str) or len(brief) > 100000:
            raise ValidationError('内容形式要求最多支持 100,000 字符')
        with self.db(True) as c:
            item = self.one(c, 'content_forms', content_form_id)
            values = merge_edited_fields(item, dict(name=name, brief=brief.strip()), base)
            name = values['name']
            if c.execute('SELECT 1 FROM content_forms WHERE project_id=? AND name=? COLLATE NOCASE AND id!=?', (item['project_id'], name, content_form_id)).fetchone():
                raise ValidationError('当前项目已有这个内容形式，请换一个名称')
            c.execute('UPDATE content_forms SET name=?,brief=?,updated_at=? WHERE id=?', (name, values['brief'], now(), content_form_id))
            self.event(c, item['project_id'], None, '更新内容形式', name)
            return self.one(c, 'content_forms', content_form_id)

    def assign_content_form(self, script_id, content_form_id, base_version_id, base=None):
        required(base_version_id, '稿件版本', 100)
        with self.db(True) as c:
            self.ensure_script_writable(c,script_id)
            script = self.one(c, 'scripts', script_id)
            if script['current_version_id'] != base_version_id:
                raise Conflict('稿件已有新版本，请刷新后调整内容形式')
            if c.execute("SELECT 1 FROM runs WHERE script_id=? AND status IN ('queued','running')", (script_id,)).fetchone():
                raise Conflict('稿件正在审阅，请等待完成后再调整内容形式')
            form = self.checked_content_form(c, script['project_id'], content_form_id)
            selected = form['id'] if form else None
            if script.get('content_form_id') != selected:
                old = self.content_form_for(c, script)
                if base is not None and (not isinstance(base, dict) or 'content_form_id' not in base):
                    raise ValidationError('请重新打开稿件归类窗口')
                if base is not None and (base['content_form_id'] or None) != script.get('content_form_id'):
                    raise EditConflict(dict(content_form_id=script.get('content_form_id'), name=old['name'] if old else '未分类'), ['content_form_id'])
                c.execute("UPDATE scripts SET content_form_id=?,updated_at=?,status='draft' WHERE id=?", (selected, now(), script_id))
                self.event(c, script['project_id'], script_id, '调整内容形式', f"{old['name'] if old else '未分类'} → {form['name'] if form else '未分类'}")
            return dict(script_id=script_id, content_form_id=selected, content_form=form)
