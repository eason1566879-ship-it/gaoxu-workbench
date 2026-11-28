"""Human-recognized writing examples, separate from factual or approval evidence."""
import json
from domain import Conflict, ValidationError, now, required, rows, uid


class StyleReferencesMixin:
    @staticmethod
    def init_style_references(c):
        c.executescript('''
            CREATE TABLE IF NOT EXISTS style_references (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                current_version_id TEXT, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS style_reference_versions (
                id TEXT PRIMARY KEY, reference_id TEXT NOT NULL REFERENCES style_references(id),
                number INTEGER NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL,
                UNIQUE(reference_id, number));
            CREATE INDEX IF NOT EXISTS style_references_project ON style_references(project_id);
        ''')
        for action in ('UPDATE', 'DELETE'):
            c.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_style_reference_versions_{action} BEFORE {action} ON style_reference_versions BEGIN SELECT RAISE(ABORT, '历史样稿不可修改'); END")

    def save_style_reference(self, reference_id, data):
        project_id = required(data.get('project_id'), '所属项目', 100)
        scope = data.get('scope')
        if scope not in ('content_form', 'creator'):
            raise ValidationError('请选择按内容形式或按达人使用样稿')
        guidance = data.get('guidance', '')
        if not isinstance(guidance, str):
            raise ValidationError('参考重点须为文字')
        if len(guidance) > 2000:
            raise ValidationError('参考重点最多支持 2,000 字符')
        payload = dict(title=required(data.get('title'), '样稿名称', 150), guidance=guidance.strip())
        enabled = data.get('enabled', True)
        if not isinstance(enabled, bool): raise ValidationError('样稿启用状态不正确')
        with self.db(True) as c:
            self.one(c, 'projects', project_id)
            if reference_id:
                record = self.one(c, 'style_references', reference_id)
                if record['project_id'] != project_id: raise ValidationError('不能更换样稿所属项目')
                if data.get('base_version_id') != record['current_version_id']:
                    raise Conflict('样稿已更新，请刷新后再修改')
            form = self.checked_content_form(c, project_id, data.get('content_form_id'))
            creator_id = data.get('creator_id') or None
            creator = self.one(c, 'creators', creator_id) if creator_id else None
            if creator and creator['project_id'] != project_id:
                raise ValidationError('达人不属于当前项目')
            if scope == 'content_form' and (not form or creator):
                raise ValidationError('形式样稿必须指定内容形式，且不绑定单个达人')
            if scope == 'creator' and not creator:
                raise ValidationError('请选择使用这份样稿的达人')
            source_script_id = data.get('source_script_id') or None
            source_version_id = data.get('source_version_id') or None
            body = data.get('body', '')
            if source_script_id or source_version_id:
                if not source_script_id or not source_version_id: raise ValidationError('样稿来源需要同时指定稿件与版本')
                script = self.one(c, 'scripts', source_script_id)
                version = self.one(c, 'versions', source_version_id)
                if script['project_id'] != project_id or version['script_id'] != source_script_id:
                    raise ValidationError('样稿来源不属于本项目稿件')
                package = self.package_for(c, version, script)
                original = package['body']
                if body and body != original:
                    raise ValidationError('引用版本的正文不能改写；修改内容请改用粘贴样稿')
                body = original
                payload.update(source_title=script['title'], source_number=version['number'])
            payload.update(body=required(body, '样稿正文（过长时请改为粘贴代表性片段）', 6000), scope=scope,
                creator_id=creator_id, creator_name=creator['name'] if creator else '',
                content_form_id=form['id'] if form else None, content_form_name=form['name'] if form else '',
                source_script_id=source_script_id, source_version_id=source_version_id, enabled=enabled)
            if not reference_id:
                reference_id = uid()
                c.execute('INSERT INTO style_references VALUES (?,?,?,?)', (reference_id, project_id, None, now()))
            number = c.execute('SELECT COALESCE(MAX(number),0)+1 FROM style_reference_versions WHERE reference_id=?', (reference_id,)).fetchone()[0]
            version_id, stamp = uid(), now()
            c.execute('INSERT INTO style_reference_versions VALUES (?,?,?,?,?)', (version_id, reference_id, number, json.dumps(payload, ensure_ascii=False), stamp))
            c.execute('UPDATE style_references SET current_version_id=? WHERE id=?', (version_id, reference_id))
            self.event(c, project_id, None, '保存认可样稿' if enabled else '停用认可样稿', f'{payload["title"]} · V{number}')
        return dict(id=reference_id, project_id=project_id, version_id=version_id, version_number=number, created_at=stamp, **payload)

    @staticmethod
    def _style_references(c, project_id=None):
        records = rows(c.execute('''SELECT r.id,r.project_id,v.id version_id,v.number version_number,v.payload,v.created_at
            FROM style_references r JOIN style_reference_versions v ON v.id=r.current_version_id'''
            + (' WHERE r.project_id=?' if project_id else '') + ' ORDER BY v.created_at DESC,v.rowid DESC', (project_id,) if project_id else ()))
        for record in records: record.update(json.loads(record.pop('payload')))
        return records

    def style_references(self, project_id=None):
        with self.db() as c: return self._style_references(c, project_id)

    def select_style_references(self, c, script):
        candidates = []
        for item in self._style_references(c, script['project_id']):
            if not item['enabled']: continue
            form = item['content_form_id']
            if form and form != script.get('content_form_id'): continue
            if item['scope'] == 'creator' and item['creator_id'] != script['creator_id']: continue
            if item['scope'] == 'content_form' and not form: continue
            priority = 0 if item['scope'] == 'creator' and form else 1 if form else 2
            basis = '当前达人 · 当前内容形式' if priority == 0 else '当前内容形式' if priority == 1 else '当前达人 · 所有内容形式'
            candidates.append((priority, dict(item, match_basis=basis)))
        return [item for _, item in sorted(candidates, key=lambda pair: pair[0])[:3]]
