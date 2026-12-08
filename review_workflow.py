"""Observed source history and human-confirmed review opinions; never remote writes."""
import difflib
import hashlib
import json
import re

from content import normalise_package
from domain import Conflict, ValidationError, now, required, rows, uid
from script_intake import column_name
from review_handoff import HandoffMixin, detail_source_reads, feedback_text, review_applies, current_review_inputs, is_dialogue_only_answer, opinion_scope_matches
from manuscript_fields import adopt_manuscript_fields

STAGES = {'outline': '选题 / 大纲', 'script': '图文初稿 / 视频脚本', 'production': '成片 / 配图', 'prepublish': '发布前复核'}


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


COMMENT_FIELDS = ('external_id','text','quote','location','resolved','author','spans')


def comment_context(source):
    if not source:
        return []
    feishu = source['source'].get('kind') == 'feishu'
    result = []
    for comment in source.get('comments', []):
        item = {k:comment[k] for k in COMMENT_FIELDS if k in comment}
        if feishu:
            # Keep the original thread and author IDs in its read receipt. Chat needs the words.
            item.pop('author', None)
            if isinstance(item.get('text'), str):
                item['text'] = re.sub(r'^ou_[0-9a-zA-Z]+：', '', item['text'], flags=re.M)
            if comment.get('confirmed') is False:  # In Feishu's reader this marks unreadable replies/attachments.
                item['readable'] = False
        result.append(item)
    return result


def comment_fingerprint(source, comments):
    # Remote timestamps and ordering can change without changing any review evidence.
    entries = sorted(packed({k:item[k] for k in COMMENT_FIELDS if k in item}) for item in comments)
    return hashlib.sha256(packed([source,entries]).encode()).hexdigest()


def content_value(package, *, include_layout=False):
    result = {k: v for k, v in package.items() if k != 'source'}
    if package.get('source', {}).get('xlsx_scope'):
        result['xlsx_scope'] = package['source'].get('xlsx_scope_key') or package['source']['xlsx_scope']
    if package.get('source', {}).get('media_hash'):
        result['source_visual_hash'] = package['source']['media_hash']
    source = package.get('source', {})
    if source.get('image_status') == 'partial':
        # A newly unreadable image changes the evidence even with identical downloaded pixels.
        result['unread_images'] = (source.get('image_total'), source.get('image_missing'))
    if include_layout and source.get('layout_partial'):
        result['layout_partial'] = source['layout_partial']
    if not result.get('sheets'):
        result.pop('sheets', None)
    elif not include_layout:
        # A formatted or merged blank area can extend the observed grid. Compare the
        # cells that carry content, keeping their coordinates and the worksheet order.
        result['sheets'] = [dict(name=sheet['name'], start_row=sheet.get('start_row', 1),
                                 start_col=sheet.get('start_col', 1),
                                 cells=[(i,j,value) for i,row in enumerate(sheet['rows'])
                                        for j,value in enumerate(row) if value])
                            for sheet in result['sheets']]
    return result


def source_key(package):
    source = package.get('source', {})
    if source.get('kind') == 'file':
        return 'file'
    # A whole-sheet source keeps its identity when the sheet grows. For older
    # records only the observed bounds are known, so preserve their scope.
    span = '' if source.get('requested_range') == '' else source.get('range', '')
    return packed([source.get('kind', 'local'), source.get('url') or source.get('name', ''), source.get('sheet_id', ''), span])


def sheet_writeback_key(package):
    source = package.get('source') or {}
    if source.get('kind') == 'feishu' and source.get('sheet_id') and len(package.get('sheets') or []) == 1:
        return source_key(package), content_value(package)


def attach_sheet_writeback_status(script):
    from sheet_manuscript import has_sheet_manuscript
    current = next(v for v in script['versions'] if v['id'] == script['current_version_id'])
    key = sheet_writeback_key(current['package'])
    if key is None:
        return
    equivalent = {v['id'] for v in script['versions'] if v['id'] != current['id'] and sheet_writeback_key(v['package']) == key}
    workflow = script['review_workflow']
    reads = detail_source_reads(workflow)
    for run in script['runs']:
        snap = run['snapshot']
        message = next((s['content'] for s in reversed(run['steps']) if s['stage']=='审核对话'),'')
        run['sheet_writeback_current'] = bool(message and run['status'] == 'completed'
                and run['mode'] == 'review' and not snap.get('legacy_private_reply')
                and not script['archived_at'] and script['status'] != 'approved'
                and review_applies(snap,script,workflow['stage'],reads,equivalent_versions=equivalent,
                                   summary=bool(run.get('summary_only')))
                and has_sheet_manuscript(current['package']['sheets'][0],message,snap.get('instruction') or ''))


def adoption_package(current, observed, task_title=''):
    """Only fields the reader actually observed may replace local editorial metadata."""
    result = adopt_manuscript_fields(current, observed, task_title)
    source = observed.get('source', {})
    previous = current.get('source', {})
    partial = source.get('layout_partial')
    if (partial and source.get('kind') == 'feishu' and source.get('sheet_id') and
            source_key(current) == source_key(observed) and previous.get('range') == source.get('range') and
            current['body'] == observed['body'] and len(current.get('sheets', [])) == len(result.get('sheets', [])) == 1):
        sheet, old = result['sheets'][0], current['sheets'][0]
        if all(sheet.get(key) == old.get(key) for key in ('name','start_row','start_col')):
            missing = ('merges','cells','widths','heights') if partial == '1' else partial.split(',')
            layout = sheet.get('layout', {})
            retained = {field:old['layout'][field] for field in missing
                        if field in old.get('layout', {}) and field not in layout}
            if retained:
                # Earlier merge bounds can include trailing blank cells that the
                # values-only response omits when the formatting call fails.
                height = max(len(sheet['rows']), len(old['rows']))
                width = max(len(sheet['rows'][0]), len(old['rows'][0]))
                grid = [row + ['']*(width-len(row)) for row in sheet['rows']]
                grid.extend([['']*width for _ in range(height-len(grid))])
                result['sheets'] = [dict(sheet, rows=grid, layout={**retained, **layout})]
    return normalise_package(result)


def package_changes(before, after):
    """Deterministic local comparison; table coordinates refer to each observed grid."""
    changes = []
    def add(location, old, new):
        if old != new:
            changes.append(dict(location=location, before=old, after=new))
    labels = {'publish_title': '发布标题', 'cover_text': '封面文字', 'transcript': '口播', 'subtitles': '字幕', 'visual_notes': '画面说明', 'tags': '话题', 'asset_ids': '素材', 'content_type': '内容形式'}
    for key, label in labels.items():
        add(label, before.get(key, ''), after.get(key, ''))
    if before.get('source', {}).get('media_hash') != after.get('source', {}).get('media_hash'):
        add('内嵌图片（请查看原件核对画面）', before.get('source', {}).get('image_count', '0'), after.get('source', {}).get('image_count', '0')+'；图片内容已变化')
    if before.get('sheets') and after.get('sheets'):
        def cells(package):
            return {f"{sheet['name']} · {column_name(col)}{row}": value
                    for sheet in package['sheets']
                    for row, values in enumerate(sheet['rows'], sheet.get('start_row', 1))
                    for col, value in enumerate(values, sheet.get('start_col', 1)) if value}
        left, right = cells(before), cells(after)
        for location in dict.fromkeys([*left, *right]):
            add(location, left.get(location, ''), right.get(location, ''))
    else:
        old, new = before.get('body', '').splitlines(), after.get('body', '').splitlines()
        for kind, i, j, x, y in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
            if kind != 'equal':
                add(f'正文 · 旧第 {i+1}–{j} 行 / 新第 {x+1}–{y} 行', '\n'.join(old[i:j]), '\n'.join(new[x:y]))
    return changes


class ReviewWorkflowMixin(HandoffMixin):
    @staticmethod
    def init_review_workflow(c):
        c.executescript('''
          CREATE TABLE IF NOT EXISTS review_restores(
            version_id TEXT PRIMARY KEY REFERENCES versions(id), restored_from_id TEXT NOT NULL REFERENCES versions(id));
          CREATE TABLE IF NOT EXISTS review_source_snapshots(
            id TEXT PRIMARY KEY, script_id TEXT NOT NULL REFERENCES scripts(id),
            source_key TEXT NOT NULL, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
            created_at TEXT NOT NULL, UNIQUE(script_id,source_key,fingerprint));
          CREATE TABLE IF NOT EXISTS review_reads(
            id TEXT PRIMARY KEY, script_id TEXT NOT NULL REFERENCES scripts(id),
            snapshot_id TEXT REFERENCES review_source_snapshots(id), previous_snapshot_id TEXT REFERENCES review_source_snapshots(id),
            base_version_id TEXT NOT NULL REFERENCES versions(id), identity TEXT NOT NULL,
            source TEXT NOT NULL, comments_error TEXT NOT NULL, error TEXT NOT NULL, created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS review_adoptions(
            read_id TEXT PRIMARY KEY REFERENCES review_reads(id), version_id TEXT NOT NULL REFERENCES versions(id), created_at TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS review_adopted_version ON review_adoptions(version_id);
          CREATE TABLE IF NOT EXISTS review_opinions(
            id TEXT PRIMARY KEY, script_id TEXT NOT NULL REFERENCES scripts(id), version_id TEXT NOT NULL REFERENCES versions(id),
            run_id TEXT NOT NULL REFERENCES runs(id), revision INTEGER NOT NULL, supersedes TEXT REFERENCES review_opinions(id),
            text TEXT NOT NULL, stage TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(script_id,revision));
          CREATE TABLE IF NOT EXISTS review_preferences(
            script_id TEXT PRIMARY KEY REFERENCES scripts(id), stage TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS review_files(
            id TEXT PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, content BLOB NOT NULL, created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS review_image_index(
            file_id TEXT PRIMARY KEY REFERENCES review_files(id) ON DELETE CASCADE,images TEXT NOT NULL,error TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS review_reads_script ON review_reads(script_id);
          CREATE TABLE IF NOT EXISTS review_comment_keys(
            snapshot_id TEXT PRIMARY KEY REFERENCES review_source_snapshots(id) ON DELETE CASCADE, fingerprint TEXT NOT NULL);
        ''')
        missing_keys = c.execute('''SELECT s.id,s.source_key,json_extract(s.payload,'$.comments') AS comments
            FROM review_source_snapshots s LEFT JOIN review_comment_keys k ON k.snapshot_id=s.id WHERE k.snapshot_id IS NULL''')
        for entry in missing_keys:
            c.execute('INSERT INTO review_comment_keys VALUES (?,?)',(entry['id'],comment_fingerprint(entry['source_key'],json.loads(entry['comments']))))
        # Earlier releases recorded the restored version number in this system-generated note.
        c.execute("""INSERT OR IGNORE INTO review_restores(version_id,restored_from_id)
            SELECT v.id,base.id FROM versions v JOIN versions base ON base.script_id=v.script_id
            AND base.number<v.number AND v.note='恢复 V'||base.number||'，保留全部历史'
            WHERE v.source='restore' AND NOT EXISTS (SELECT 1 FROM review_restores r WHERE r.version_id=v.id)""")
        from document_images import index_document_images
        missing = c.execute("""SELECT f.id,f.name FROM review_files f
            LEFT JOIN review_image_index i ON i.file_id=f.id WHERE i.file_id IS NULL
            AND (lower(f.name) LIKE '%.docx' OR lower(f.name) LIKE '%.xlsx' OR lower(f.name) LIKE '%.zip')""").fetchall()
        for file_id, name in missing:
            blob = c.execute('SELECT content FROM review_files WHERE id=?', (file_id,)).fetchone()[0]
            index_document_images(c, file_id, name, blob)
        for table in ('review_source_snapshots', 'review_reads', 'review_adoptions', 'review_opinions', 'review_files'):
            for action in ('UPDATE', 'DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, '审稿历史不可修改'); END")
        HandoffMixin.init_handoff(c)

    def save_review_file(self, name, blob):
        with self.db(True) as c:
            return self._save_review_file(c, name, blob)

    @staticmethod
    def _save_review_file(c, name, blob):
        digest = hashlib.sha256(blob).hexdigest()
        existing = c.execute('SELECT id FROM review_files WHERE sha256=?', (digest,)).fetchone()
        if existing:
            return existing['id']
        file_id = uid()
        c.execute('INSERT INTO review_files VALUES (?,?,?,?,?)', (file_id, name, digest, blob, now()))
        if name.lower().endswith(('.docx', '.xlsx', '.zip')):
            from document_images import index_document_images
            index_document_images(c, file_id, name, blob)
        return file_id

    def materialize_preview(self, c, package):
        source = package.get('source')
        if not isinstance(source, dict) or not source.get('preview_token'):
            return package
        preview = self.previews.get(source['preview_token'])
        source = dict(preview['result']['source'])
        if preview['attachment']:
            field, name, blob = preview['attachment']
            source[field] = self._save_review_file(c, name, blob)
        return dict(package, source=source)

    def _capture_review_read(self, c, script, package, comments=None, comments_error='', identity='user', read_id=None):
        if identity not in ('user', 'app'):
            raise ValidationError('读取身份无效')
        # These readers observe body/table/media-in-original, not local cover/title/tags.
        # Never let a local edit change an unchanged remote observation's fingerprint.
        package = normalise_package({k:v for k,v in package.items() if k in ('body','sheets','source')}, script['title'])
        key = source_key(package)
        previous = c.execute('''SELECT s.* FROM review_reads r JOIN review_source_snapshots s ON s.id=r.snapshot_id
            WHERE r.script_id=? AND s.source_key=? ORDER BY r.rowid DESC LIMIT 1''', (script['id'], key)).fetchone()
        prior = json.loads(previous['payload']) if previous else None
        # A permission failure is not evidence that prior comments were removed.
        if comments is None and comments_error and prior:
            comments = prior['comments']
        if comments is not None and (not isinstance(comments, list) or any(not isinstance(x, dict) for x in comments)):
            raise ValidationError('评论记录格式不正确')
        comments = comments or []
        if len(packed(comments)) > 2_000_000:
            raise ValidationError('评论内容过多，请缩小读取范围')
        # Distinct observed layouts must retain their own immutable snapshots.
        fingerprint = hashlib.sha256(packed(dict(package=content_value(package, include_layout=True), comments=comments)).encode()).hexdigest()
        existing = c.execute('SELECT id FROM review_source_snapshots WHERE script_id=? AND source_key=? AND fingerprint=?', (script['id'], key, fingerprint)).fetchone()
        snapshot_id = existing['id'] if existing else uid()
        if not existing:
            c.execute('INSERT INTO review_source_snapshots VALUES (?,?,?,?,?,?)',
                      (snapshot_id, script['id'], key, fingerprint, packed(dict(package=package, comments=comments)), now()))
            c.execute('INSERT INTO review_comment_keys VALUES (?,?)',(snapshot_id,comment_fingerprint(key,comments)))
        item = dict(id=read_id or uid(), script_id=script['id'], snapshot_id=snapshot_id,
                    previous_snapshot_id=previous['id'] if previous else None, base_version_id=script['current_version_id'],
                    identity=identity, source=packed(package.get('source', {})), comments_error=str(comments_error)[:2000], error='', created_at=now())
        c.execute('INSERT INTO review_reads VALUES (:id,:script_id,:snapshot_id,:previous_snapshot_id,:base_version_id,:identity,:source,:comments_error,:error,:created_at)', item)
        return self._review_read(c, item['id'])

    def capture_review_read(self, script_id, package, base_version_id, comments=None, comments_error='', identity='user', adopt=False):
        token = (package.get('source') or {}).get('preview_token')
        with self.db(True) as c:
            self.ensure_script_writable(c, script_id)
            script = self.one(c, 'scripts', script_id)
            if token and adopt:
                saved = self._previous_adoption(c, script_id, token, base_version_id)
                if saved:
                    return saved
            if script['current_version_id'] != base_version_id:
                raise Conflict('稿件已更新，请刷新后重新读取')
            package = self.materialize_preview(c, package)
            read = self._capture_review_read(c, script, package, comments, comments_error, identity, read_id=token)
            result = self._adopt_read(c, script, read, base_version_id) if adopt else read
        self.previews.discard(token)
        return result

    def record_review_read_failure(self, script_id, base_version_id, source, identity, error):
        with self.db(True) as c:
            self.ensure_script_writable(c, script_id)
            script = self.one(c, 'scripts', script_id)
            version = self.one(c, 'versions', base_version_id)
            if version['script_id'] != script_id:
                raise ValidationError('版本不属于当前稿件')
            c.execute('INSERT INTO review_reads VALUES (?,?,?,?,?,?,?,?,?,?)',
                      (uid(), script['id'], None, None, base_version_id, identity, packed(source), '', str(error)[:2000], now()))

    def _review_read(self, c, read_id):
        item = self.one(c, 'review_reads', read_id)
        item['source'] = json.loads(item['source'])
        adoption = c.execute('SELECT version_id FROM review_adoptions WHERE read_id=?', (read_id,)).fetchone()
        item['version_id'] = adoption['version_id'] if adoption else None
        if item['snapshot_id']:
            item['comment_key'] = c.execute('SELECT fingerprint FROM review_comment_keys WHERE snapshot_id=?',(item['snapshot_id'],)).fetchone()[0]
            payload = json.loads(self.one(c, 'review_source_snapshots', item['snapshot_id'])['payload'])
            item.update(payload)
            before = json.loads(self.one(c, 'review_source_snapshots', item['previous_snapshot_id'])['payload']) if item['previous_snapshot_id'] else None
            item['changes'] = package_changes(before['package'], payload['package']) if before else []
            item['comments_changed'] = before is not None and item['comment_key'] != c.execute('SELECT fingerprint FROM review_comment_keys WHERE snapshot_id=?',(item['previous_snapshot_id'],)).fetchone()[0]
            item['unchanged'] = before is not None and not item['changes'] and not item['comments_changed']
        return item

    def adopt_review_read(self, script_id, read_id, base_version_id):
        is_preview = isinstance(read_id, str) and read_id.startswith('preview:')
        with self.db(True) as c:
            self.ensure_script_writable(c, script_id)
            script = self.one(c, 'scripts', script_id)
            if is_preview and not c.execute('SELECT 1 FROM review_reads WHERE id=?',(read_id,)).fetchone():
                staged = self.previews.get(read_id)
                if staged['script_id'] != script_id or staged['base_version_id'] != base_version_id:
                    raise Conflict('预览对应的稿件或版本已变化，请重新读取')
                if script['current_version_id'] != base_version_id:
                    raise Conflict('稿件已更新，请刷新后重新读取')
                data = staged['result']
                package = self.materialize_preview(c, dict(body=data['content'], sheets=data.get('sheets',[]), source=dict(preview_token=read_id)))
                read = self._capture_review_read(c,script,package,data.get('comments'),data.get('comments_error',''),staged['identity'],read_id)
            else:
                read = self._review_read(c, read_id)
            result = self._adopt_read(c, script, read, base_version_id)
        if is_preview:
            self.previews.discard(read_id)
        return result

    def apply_source_refresh(self, script_id, read_id, base_version_id, previous_id):
        """Keep local edits when only comments changed on the remote manuscript."""
        with self.db(True) as c:
            self.ensure_script_writable(c, script_id)
            script = self.one(c, 'scripts', script_id)
            read = self._review_read(c, read_id)
            latest = self.current_source_read(c, script)
            if (script['current_version_id'] != base_version_id or read['base_version_id'] != base_version_id
                    or read['script_id'] != script_id or (latest['id'] if latest else None) != previous_id):
                raise Conflict('读取期间稿件或来源已更新，请重新从飞书更新。')
            current = self.package_for(c, self.one(c, 'versions', base_version_id), script)
            remote = adoption_package(current, read['package'], script['title'])
            if previous_id and content_value(current) != content_value(remote):
                before = self._review_read(c, previous_id)['package']
                baseline = adoption_package(current, before, script['title'])
                if content_value(current) != content_value(baseline):
                    if content_value(remote) != content_value(baseline):
                        return dict(read=read, changed=False, needs_adoption=True,
                                    local_changes=package_changes(current, remote))
                    c.execute('INSERT INTO review_adoptions VALUES (?,?,?)', (read_id, base_version_id, now()))
                    self.event(c, script['project_id'], script_id, '从飞书更新', '飞书正文未变，保留本地修改并更新评论读取记录')
                    return dict(read=self._review_read(c, read_id), read_id=read_id, version_id=base_version_id,
                                changed=False, needs_adoption=False)
            adopted = self._adopt_read(c, script, read, base_version_id)
            return dict(adopted, read=self._review_read(c, read_id), needs_adoption=False)

    @staticmethod
    def _previous_adoption(c, script_id, read_id, base_version_id):
        row = c.execute('SELECT a.version_id FROM review_adoptions a JOIN review_reads r ON r.id=a.read_id WHERE a.read_id=? AND r.script_id=? AND r.base_version_id=?', (read_id, script_id, base_version_id)).fetchone()
        return dict(version_id=row['version_id'], changed=False, read_id=read_id) if row else None

    def _adopt_read(self, c, script, read, base_version_id):
        if read['script_id'] != script['id'] or not read['snapshot_id']:
            raise ValidationError('读取记录不属于本稿件或读取未成功')
        if read['version_id'] and read['base_version_id'] == base_version_id:
            return dict(version_id=read['version_id'], changed=False, read_id=read['id'])
        if script['current_version_id'] != base_version_id or read['base_version_id'] != base_version_id:
            raise Conflict('读取后本地稿件发生变化，请重新读取以免覆盖修改')
        previous = self.package_for(c, self.one(c, 'versions', base_version_id), script)
        adopted_package = adoption_package(previous, read['package'], script['title'])
        content_changed = content_value(previous) != content_value(adopted_package)
        layout_only = not content_changed and previous.get('sheets', []) != adopted_package.get('sheets', [])
        version_id = base_version_id
        note = '内容未变，仅保留本次读取记录'
        if content_changed or layout_only:
            note = '仅更新表格排版' if layout_only else '正文已更新'
            version_note = note if layout_only else '接入读取快照：'+read['source'].get('name', '稿件')
            version_id = self._append(c, script, adopted_package['body'], version_note, 'source', None, adopted_package)['id']
        c.execute('INSERT INTO review_adoptions VALUES (?,?,?)', (read['id'], version_id, now()))
        self.event(c, script['project_id'], script['id'], '接入读取记录', note)
        return dict(version_id=version_id, changed=content_changed or layout_only, layout_only=layout_only, read_id=read['id'])

    def review_workflow(self, script_id):
        with self.db() as c:
            script = self.one(c, 'scripts', script_id)
            read_ids = [r['id'] for r in c.execute('SELECT id FROM review_reads WHERE script_id=? ORDER BY rowid DESC', (script_id,))]
            # List uses summaries; full immutable snapshots are loaded on demand.
            reads = []
            for read_id in read_ids:
                item = self._review_read(c, read_id)
                item['change_count'] = len(item.get('changes', []))
                item['comment_count'] = len(item.get('comments', []))
                for key in ('package', 'comments', 'changes'):
                    item.pop(key, None)
                reads.append(item)
            annotation_counts = dict(c.execute("""SELECT a.run_id,count(*) FROM feishu_annotations a
                JOIN runs r ON r.id=a.run_id WHERE r.script_id=? AND a.state='written' GROUP BY a.run_id""",(script_id,)))
            writeback_modes = {}
            for run_id, mode in c.execute("""SELECT run_id,'revision' FROM feishu_revision_writes
                WHERE script_id=:script AND pending IS NULL AND run_id IS NOT NULL
                  AND (draft_text!='' OR scope LIKE 'comments:%' OR scope LIKE 'manual:%')
                UNION SELECT run_id,'suggestion' FROM feishu_suggestion_sections
                WHERE script_id=:script AND pending IS NULL AND run_id IS NOT NULL AND body_id IS NOT NULL
                UNION SELECT w.run_id,w.mode FROM feishu_sheet_writes w JOIN runs r ON r.id=w.run_id
                WHERE r.script_id=:script AND w.completed=1""",
                {'script':script_id}):
                writeback_modes.setdefault(run_id, []).append(mode)
            writebacks = rows(c.execute('''SELECT h.id,h.scope,h.run_id,h.created_at,h.after_revision,
                COALESCE(v.number,json_extract(r.snapshot,'$.version.number')) AS version_number,
                json_array_length(h.changes_json,'$.paragraphs') AS change_count
                FROM feishu_revision_history h LEFT JOIN versions v ON v.id=h.version_id
                LEFT JOIN runs r ON r.id=h.run_id WHERE h.script_id=? ORDER BY h.rowid DESC''',(script_id,)))
            writebacks.extend(rows(c.execute('''SELECT w.scope,w.run_id,
                json_extract(r.snapshot,'$.version.number') AS version_number FROM feishu_revision_writes w
                LEFT JOIN runs r ON r.id=w.run_id WHERE w.script_id=? AND w.run_id IS NOT NULL
                AND NOT EXISTS(SELECT 1 FROM feishu_revision_history h WHERE h.document_id=w.document_id
                    AND h.scope=w.scope AND h.run_id=w.run_id) ORDER BY w.run_order DESC''',(script_id,))))
            return dict(reads=reads, annotation_counts=annotation_counts, writeback_modes=writeback_modes, writebacks=writebacks, opinions=rows(c.execute('SELECT * FROM review_opinions WHERE script_id=? ORDER BY revision DESC', (script_id,))), stage=self._review_stage(c, script_id), stages=STAGES, context=self.review_context(c, script),
                        feedback_items=self.feedback_items(c,script_id), queue=self.review_queue(c,script),
                        sent=rows(c.execute('''SELECT s.*,EXISTS(SELECT 1 FROM feishu_annotations a WHERE a.opinion_id=s.opinion_id) AS via_feishu
                            FROM review_sent s WHERE s.script_id=? ORDER BY s.rowid DESC''',(script_id,))),
                        decisions=rows(c.execute('SELECT * FROM review_item_decisions WHERE script_id=? ORDER BY rowid DESC',(script_id,))))

    def review_read(self, script_id, read_id):
        with self.db() as c:
            item = self._review_read(c, read_id)
            if item['script_id'] != script_id:
                raise ValidationError('读取记录不属于当前稿件')
            return item

    def review_writeback(self, script_id, receipt_id):
        with self.db() as c:
            row = c.execute('''SELECT changes_json FROM feishu_revision_history WHERE script_id=? AND id=?''',
                            (script_id,receipt_id)).fetchone()
            if not row:
                raise ValidationError('没有找到这次写回的记录。')
            from feishu_revision_diff import _diff
            changes = json.loads(row['changes_json'])
            return dict(block_count=changes['block_count'], paragraphs=[
                dict(parts=[dict(kind=kind,text=text) for kind,text in _diff(item['before'],item['after'])])
                for item in changes['paragraphs']])

    @staticmethod
    def _review_stage(c, script_id):
        pref = c.execute('SELECT stage FROM review_preferences WHERE script_id=?', (script_id,)).fetchone()
        return pref['stage'] if pref else 'script'

    def set_review_stage(self, script_id, stage, base_version_id):
        if stage not in STAGES:
            raise ValidationError('请选择有效审稿阶段')
        with self.db(True) as c:
            self.ensure_script_writable(c, script_id)
            script = self.one(c, 'scripts', script_id)
            if script['current_version_id'] != base_version_id:
                raise Conflict('稿件已更新，请刷新后再设置')
            c.execute('INSERT INTO review_preferences VALUES (?,?) ON CONFLICT(script_id) DO UPDATE SET stage=excluded.stage', (script_id, stage))
            return dict(stage=stage, queue=self.review_queue(c, script))

    def confirm_review_opinion(self, script_id, version_id, run_id, text, supersedes=None, items=None, base_decision_id=None, creator_reply=False):
        with self.db(True) as c:
            self.ensure_script_writable(c, script_id)
            script = self.one(c, 'scripts', script_id)
            run = self.one(c, 'runs', run_id)
            if run['script_id'] != script_id:
                raise ValidationError('审核对话不属于当前稿件')
            snapshot = json.loads(run['snapshot'])
            if script['current_version_id'] != version_id or snapshot['version']['id'] != version_id:
                raise Conflict('这份回答对应旧版本，请先针对当前稿件复核再确认')
            stage = self._review_stage(c, script_id)
            if not review_applies(snapshot, script, stage, self.review_source_reads(c, script), current_review_inputs(c,script_id)):
                raise Conflict('拍摄基准、项目或达人要求、审稿阶段、内容形式或来源批注已变化，请按当前要求重新审稿后再确认')
            if run['status'] != 'completed' or not c.execute("SELECT 1 FROM run_steps WHERE run_id=? AND stage IN ('审核报告','审核对话')", (run_id,)).fetchone():
                raise ValidationError('审核尚未完成，不能确认留档')
            if is_dialogue_only_answer(c, run_id, snapshot, run['mode']):
                raise ValidationError('稿件问答和改稿草案仅保存在对话中，请先审稿后再确认反馈。')
            previous = c.execute('SELECT * FROM review_opinions WHERE script_id=? ORDER BY revision DESC LIMIT 1', (script_id,)).fetchone()
            if creator_reply and previous and previous['run_id']==run_id:
                answer=c.execute("SELECT content FROM run_steps WHERE run_id=? AND stage='审核对话' ORDER BY rowid DESC LIMIT 1",(run_id,)).fetchone()
                if answer and previous['text']==answer['content']:
                    return dict(previous)
            if (previous['id'] if previous else None) != supersedes:
                raise Conflict('确认意见已有新记录，请刷新后再确认；原记录仍保留')
            carry_previous=previous is not None and opinion_scope_matches(c,previous['run_id'],snapshot)
            if creator_reply:
                text,items=self.creator_reply_items(c,script,run,previous,snapshot,carry_previous)
            if items is None and previous and c.execute('SELECT 1 FROM review_opinion_items WHERE opinion_id=?',(previous['id'],)).fetchone():
                raise Conflict('请使用反馈条目确认，保留之前的要求与落实记录')
            if items is not None:
                decision=c.execute('SELECT id FROM review_item_decisions WHERE script_id=? ORDER BY rowid DESC LIMIT 1',(script_id,)).fetchone()
                if (decision['id'] if decision else None)!=base_decision_id:
                    raise Conflict('反馈落实状态已在其他窗口更新，请重新打开确认窗口核对后再留档')
                items=self.clean_feedback_items(c,script,items,carry_previous)
                if not creator_reply:
                    text=feedback_text(items)
            text=required(text,'确认意见',100000 if items is not None else 30000)
            item = dict(id=uid(), script_id=script_id, version_id=version_id, run_id=run_id, revision=previous['revision']+1 if previous else 1,
                        supersedes=supersedes, text=text, stage=stage, created_at=now())
            c.execute('INSERT INTO review_opinions VALUES (:id,:script_id,:version_id,:run_id,:revision,:supersedes,:text,:stage,:created_at)', item)
            if items is not None:
                c.execute('INSERT INTO review_opinion_items VALUES (?,?)',(item['id'],packed(items)))
            self.event(c, script['project_id'], script_id, '确认审稿意见并本地留档', f"意见第 {item['revision']} 版；未修改正文、未确认客户定稿")
            return item

    @staticmethod
    def current_source_read(c, script):
        return c.execute('''WITH RECURSIVE lineage(id,depth) AS (
            SELECT ?,0 UNION ALL
            SELECT parent.id,l.depth+1 FROM lineage l JOIN versions v ON v.id=l.id
            LEFT JOIN review_restores restored ON restored.version_id=v.id
            JOIN versions parent ON parent.id=CASE WHEN v.source='restore' THEN restored.restored_from_id ELSE v.parent_id END
            AND parent.script_id=v.script_id AND parent.number<v.number
            WHERE v.source IN ('restore','manual','ai'))
            SELECT r.id,k.fingerprint,r.comments_error,r.source,r.identity FROM lineage l JOIN review_adoptions a ON a.version_id=l.id
            JOIN review_reads r ON r.id=a.read_id JOIN review_comment_keys k ON k.snapshot_id=r.snapshot_id
            ORDER BY l.depth,a.rowid DESC LIMIT 1''', (script['current_version_id'],)).fetchone()

    def review_source_reads(self, c, script):
        source = self.current_source_read(c, script)
        if not source:
            return {None}
        return {r['id'] for r in c.execute('''SELECT r.id FROM review_reads r JOIN review_comment_keys k ON k.snapshot_id=r.snapshot_id
            WHERE r.script_id=? AND k.fingerprint=? AND r.comments_error=?''',(script['id'],source['fingerprint'],source['comments_error']))}

    def review_context(self, c, script):
        opinion = c.execute('SELECT * FROM review_opinions WHERE script_id=? ORDER BY revision DESC LIMIT 1', (script['id'],)).fetchone()
        read = self.current_source_read(c, script)
        source = self._review_read(c, read['id']) if read else None
        changes = []
        if opinion:
            before = self.package_for(c, self.one(c, 'versions', opinion['version_id']), script)
            after = self.package_for(c, self.one(c, 'versions', script['current_version_id']), script)
            changes = package_changes(before, after)
        stage = self._review_stage(c, script['id'])
        stored_form = c.execute("SELECT json_extract(snapshot,'$.content_form') FROM runs WHERE id=?",(opinion['run_id'],)).fetchone()[0] if opinion else None
        confirmed_form = json.loads(stored_form) if stored_form else None
        return dict(stage=stage, stage_label=STAGES[stage], confirmed_opinion=dict(opinion) if opinion else None, feedback_items=self.feedback_items(c,script['id']),
                    confirmed_content_form=confirmed_form,
                    content_form_changed_since_confirmation=bool(opinion and (confirmed_form or {}).get('id')!=script.get('content_form_id')),
                    changes_since_confirmation=changes, source_read_id=source['id'] if source else None,
                    source_observed_at=source['created_at'] if source else None,
                    source_comments=comment_context(source),
                    source_comments_warning=source.get('comments_error', '') if source else '', source_comments_are_confirmed=False,
                    notice='仅对比实际读取到的快照；未观察到的中间修改、修改人和修改时间不能推断。确认的是审稿意见，不代表已修改正文或客户已批准。')
