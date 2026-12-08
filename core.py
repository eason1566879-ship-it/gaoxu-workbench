"""Durable, project-scoped records for the personal creator workbench."""
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import contextmanager, closing
from pathlib import Path
from domain import ValidationError,Conflict,ProjectConflict,ScriptCreationConflict,merge_edited_fields,uid,now,required,rows,SAMPLE_SKILLS
from content import normalise_package,package_text
from content_store import ContentMixin,MediaUploads
from review_memory import MemoryMixin
from delivery import DeliveryMixin, document_link
from learning_memory import LearningMixin
from learning_history import PRIVATE_REPLY_NOTICE
from review_workflow import ReviewWorkflowMixin, attach_sheet_writeback_status
from review_handoff import DIALOGUE_CONTEXT_FIELDS, REVIEW_INPUT_MATCH, current_review_inputs, is_dialogue_only_answer, opinion_scope, opinion_scope_matches
from review_verdicts import (REVIEW_PARSE_ERROR, attach_review_citations, dialogue_answer_request, dialogue_reading,
                             dialogue_rewrite, recover_dialogue_answer)
from content_forms import ContentFormsMixin
from style_references import StyleReferencesMixin
from script_lifecycle import ScriptLifecycleMixin
from intake_previews import IntakePreviews


# Exact error saved by older builds that sometimes rejected ordinary prose.
REVIEW_FORMAT_ERROR = '审稿返回结构不正确，不能直接采用分级。'
_DEFAULT_HISTORY = object()

# Public milestones. A stage can also store raw model output, selected evidence
# or a tool result. The conversation timeline only needs its label and timestamp.
REVIEW_ACTIVITY = {
    '读取项目 Brief': '读取了项目 Brief',
    '读取项目 Brief PDF': '读取了项目 Brief',
    '实际音轨转写': '转写了稿件音轨',
    '项目案例检索': '检索了项目案例',
    '审稿经验检索': '检索了审稿经验',
    '风格参考': '已匹配 {} 份认可样稿',
    '认可样稿未匹配': '未匹配到适用的认可样稿',
    '审核覆盖范围': '核对了本轮材料范围',
    'Skill 匹配': '匹配了审核规则',
    '已选 Skill': '加载了本稿选择的 Skill',
    '工具读取稿件资料': '查阅稿件资料 {} 次（旧记录未区分资料类型）',
    '工具查阅认可样稿': '查阅了认可样稿',
    '工具检索历史讨论': '检索了本稿的历史对话原文',
    '按需查阅：稿件': '按需查阅了稿件原文',
    '按需查阅：项目 Brief': '按需查阅了项目 Brief',
    '按需查阅：卡审案例': '按需查阅了卡审案例',
    '按需查阅：已确认经验': '按需查阅了已确认经验',
    '按需查阅：人工反馈': '按需查阅了人工反馈',
    '项目规则核对': '核对了项目规则',
    '审稿分级核验': '核验了审稿意见',
    '审稿精简检查': '检查了精简后的回复',
    '审核报告': '保存了审稿报告',
    '审核对话': '保存了对话回复',
    'AI 改稿': '生成了改稿草案',
    '改稿复核': '完成了改稿复核',
    '逐项反馈复核': '复核了客户意见',
}


class Store(ContentMixin,MemoryMixin,DeliveryMixin,LearningMixin,ReviewWorkflowMixin,ContentFormsMixin,StyleReferencesMixin,ScriptLifecycleMixin):
    def __init__(self, path, seed=True):
        self.path = Path(path)
        self.previews = IntakePreviews()
        self.media_uploads = MediaUploads()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            c.execute('PRAGMA journal_mode=WAL')
            c.executescript('''
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, brief TEXT NOT NULL,
                    sample INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS project_submissions (
                    request_id TEXT PRIMARY KEY, project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
                    fingerprint TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS project_visibility (
                    project_id TEXT PRIMARY KEY REFERENCES projects(id), status TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS project_brief_files (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                    name TEXT NOT NULL, content BLOB NOT NULL, extracted TEXT);
                CREATE TABLE IF NOT EXISTS creators (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                    name TEXT NOT NULL, platform TEXT NOT NULL, notes TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS scripts (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                    creator_id TEXT NOT NULL REFERENCES creators(id), title TEXT NOT NULL,
                    status TEXT NOT NULL, current_version_id TEXT REFERENCES versions(id),
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS versions (
                    id TEXT PRIMARY KEY, script_id TEXT NOT NULL REFERENCES scripts(id),
                    number INTEGER NOT NULL, content TEXT NOT NULL, note TEXT NOT NULL,
                    source TEXT NOT NULL, parent_id TEXT REFERENCES versions(id), run_id TEXT,
                    created_at TEXT NOT NULL, UNIQUE(script_id,number));
                CREATE TABLE IF NOT EXISTS script_creation_requests (
                    request_id TEXT PRIMARY KEY, script_id TEXT NOT NULL REFERENCES scripts(id), fingerprint TEXT);
                CREATE TABLE IF NOT EXISTS skills (
                    id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id), name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1, current_version_id TEXT, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS skill_versions (
                    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL REFERENCES skills(id),
                    number INTEGER NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(skill_id,number));
                CREATE TABLE IF NOT EXISTS skill_lifecycle (
                    skill_id TEXT PRIMARY KEY REFERENCES skills(id), deleted_at TEXT,
                    revision INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS skill_preferences (
                    skill_id TEXT PRIMARY KEY REFERENCES skills(id),
                    is_favorite INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS script_skill_choices (
                    script_id TEXT PRIMARY KEY REFERENCES scripts(id) ON DELETE CASCADE,
                    skill_ids TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, script_id TEXT NOT NULL REFERENCES scripts(id),
                    project_id TEXT NOT NULL REFERENCES projects(id), mode TEXT NOT NULL,
                    status TEXT NOT NULL, stage TEXT NOT NULL, snapshot TEXT NOT NULL,
                    model TEXT NOT NULL, error TEXT, output_version_id TEXT,
                    created_at TEXT NOT NULL, finished_at TEXT);
                CREATE TABLE IF NOT EXISTS run_steps (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
                    stage TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY, project_id TEXT, script_id TEXT,
                    action TEXT NOT NULL, detail TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS scripts_project ON scripts(project_id);
                CREATE INDEX IF NOT EXISTS events_script ON events(script_id);
                CREATE INDEX IF NOT EXISTS runs_script ON runs(script_id);
                CREATE TABLE IF NOT EXISTS review_submissions (
                    request_id TEXT PRIMARY KEY, run_id TEXT NOT NULL UNIQUE REFERENCES runs(id) ON DELETE CASCADE,
                    fingerprint TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS feishu_annotations (
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, item_id TEXT NOT NULL,
                    document_id TEXT NOT NULL, block_id TEXT NOT NULL, quote TEXT NOT NULL,
                    note TEXT NOT NULL, created_at TEXT NOT NULL, anchor TEXT NOT NULL,
                    expected_text_hash TEXT NOT NULL, state TEXT NOT NULL, opinion_id TEXT REFERENCES review_opinions(id),
                    PRIMARY KEY(run_id,item_id));
                CREATE TABLE IF NOT EXISTS feishu_annotation_insertions (
                    run_id TEXT NOT NULL, item_id TEXT NOT NULL, operation_id TEXT NOT NULL,
                    parent_id TEXT NOT NULL, left_id TEXT NOT NULL, right_id TEXT, position INTEGER NOT NULL,
                    base_revision INTEGER NOT NULL, new_block_id TEXT, PRIMARY KEY(run_id,item_id),
                    FOREIGN KEY(run_id,item_id) REFERENCES feishu_annotations(run_id,item_id) ON DELETE CASCADE);
                CREATE INDEX IF NOT EXISTS run_steps_run_stage ON run_steps(run_id,stage);
                CREATE TABLE IF NOT EXISTS feishu_sheet_writes (
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    mode TEXT NOT NULL, workbook TEXT NOT NULL, source_tab TEXT NOT NULL,
                    title TEXT NOT NULL, output_tab TEXT, plan TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(run_id,mode));
                CREATE TABLE IF NOT EXISTS feishu_suggestion_sections (
                    document_id TEXT NOT NULL, scope TEXT NOT NULL,
                    script_id TEXT NOT NULL REFERENCES scripts(id) ON DELETE CASCADE,
                    heading_id TEXT, body_id TEXT, heading TEXT, body_hash TEXT, body_text TEXT,
                    run_id TEXT, run_order INTEGER, pending TEXT, PRIMARY KEY(document_id,scope));
                CREATE TABLE IF NOT EXISTS feishu_revision_writes (
                    document_id TEXT NOT NULL, scope TEXT NOT NULL,
                    script_id TEXT NOT NULL REFERENCES scripts(id) ON DELETE CASCADE,
                    run_id TEXT, run_order INTEGER, draft_text TEXT, blocks_json TEXT NOT NULL DEFAULT '{}',
                    pending TEXT, PRIMARY KEY(document_id,scope));
                CREATE TABLE IF NOT EXISTS feishu_revision_history (
                    id TEXT PRIMARY KEY, document_id TEXT NOT NULL, scope TEXT NOT NULL,
                    script_id TEXT NOT NULL REFERENCES scripts(id) ON DELETE CASCADE,
                    run_id TEXT NOT NULL, version_id TEXT, before_revision INTEGER NOT NULL,
                    after_revision INTEGER, created_at TEXT, changes_json TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS feishu_revision_history_script ON feishu_revision_history(script_id);
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_run ON runs(script_id)
                    WHERE status IN ('queued','running');
            ''')
            if 'fingerprint' not in {row['name'] for row in c.execute('PRAGMA table_info(script_creation_requests)')}:
                c.execute('ALTER TABLE script_creation_requests ADD COLUMN fingerprint TEXT')
            project_columns = {row['name'] for row in c.execute('PRAGMA table_info(projects)')}
            if 'auto_run' in project_columns:
                c.execute('ALTER TABLE projects DROP COLUMN auto_run')
            if 'brief_file_id' not in project_columns:
                c.execute('ALTER TABLE projects ADD COLUMN brief_file_id TEXT REFERENCES project_brief_files(id)')
            self.init_content_forms(c)
            self.init_script_lifecycle(c)
            self.init_style_references(c)
            self.init_content(c)
            self.init_memory(c)
            self.init_delivery(c)
            self.init_learning(c)
            self.init_review_workflow(c)
            for action in ('UPDATE','DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_learned_memory_versions_{action} BEFORE {action} ON learned_memory_versions BEGIN SELECT RAISE(ABORT, '历史记录不可修改'); END")
            for table in ('versions', 'skill_versions', 'events', 'run_steps','version_packages','assets','case_versions'):
                for action in ('UPDATE', 'DELETE'):
                    c.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_{table}_{action} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, '历史记录不可修改'); END")
        if seed:
            with self.db() as c:
                empty = not c.execute('SELECT 1 FROM projects LIMIT 1').fetchone()
            if empty:
                self.seed()

    @contextmanager
    def db(self, write=False):
        c = sqlite3.connect(self.path, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        try:
            if write:
                c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    @staticmethod
    def one(c, table, item_id):
        row = c.execute(f'SELECT * FROM {table} WHERE id=?', (item_id,)).fetchone()
        if row is None:
            raise ValidationError('这条记录不存在，请刷新后重试')
        if table in ('projects','scripts') and c.execute('SELECT 1 FROM project_visibility WHERE project_id=?',
                (item_id if table=='projects' else row['project_id'],)).fetchone():
            raise Conflict('项目已归档或移入回收站，可在项目空间恢复。')
        return dict(row)

    @staticmethod
    def event(c, project_id, script_id, action, detail, actor='我'):
        c.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?)',
                  (uid(), project_id, script_id, action, detail, actor, now()))

    def create_project(self, name, brief='', *, sample=False, request_id=None, brief_file=None):
        name = required(name, '项目名称', 100)
        brief = str(brief)
        item = dict(id=uid(), name=name, brief=brief, sample=int(sample), created_at=now())
        with self.db(True) as c:
            if request_id is not None:
                request_id = required(request_id, '新建项目请求编号', 100)
                intent = [name, brief, item['sample']]
                if brief_file:
                    intent.extend((brief_file.name, brief_file.digest))
                fingerprint = hashlib.sha256(json.dumps(intent, ensure_ascii=False).encode()).hexdigest()
                receipt = c.execute('SELECT project_id, fingerprint FROM project_submissions WHERE request_id=?', (request_id,)).fetchone()
                if receipt:
                    project = self.one(c, 'projects', receipt['project_id'])
                    if receipt['fingerprint'] != fingerprint:
                        # Older receipts included the retired switch between brief and sample.
                        previous = ([name, brief, switch, *intent[2:]] for switch in (0, 1))
                        if all(hashlib.sha256(json.dumps(old, ensure_ascii=False).encode()).hexdigest() != receipt['fingerprint'] for old in previous):
                            raise Conflict(f'上一次保存已建立「{project["name"]}」。可从项目空间打开修改；要创建另一个项目，请重新打开新建窗口。')
                    return project
            c.execute('INSERT INTO projects(id,name,brief,sample,created_at) VALUES (:id,:name,:brief,:sample,:created_at)', item)
            if brief_file:
                from project_brief import set_brief_file
                set_brief_file(c, item, brief_file, None)
            if request_id is not None:
                c.execute('INSERT INTO project_submissions(request_id,project_id,fingerprint) VALUES (?,?,?)', (request_id,item['id'],fingerprint))
            self.event(c, item['id'], None, '创建项目', name)
        return item

    def update_project(self, item_id, name, brief, base=None, *, brief_file=None, remove_brief_file=False):
        values = dict(name=required(name, '项目名称', 100), brief=str(brief))
        with self.db(True) as c:
            project = self.one(c, 'projects', item_id)
            values = merge_edited_fields(project, values, base, ProjectConflict)
            if brief_file or remove_brief_file:
                from project_brief import set_brief_file
                set_brief_file(c, project, brief_file, (base or {}).get('brief_file_id'))
            c.execute('UPDATE projects SET name=?,brief=? WHERE id=?',
                      (values['name'], values['brief'], item_id))
            self.event(c, item_id, None, '更新项目', '更新项目名称或 Brief')

    def create_creator(self, project_id, name, platform='', notes=''):
        with self.db(True) as c:
            self.one(c, 'projects', project_id)
            return self._insert_creator(c, project_id, name, platform, notes)

    def _insert_creator(self, c, project_id, name, platform, notes):
        item = dict(id=uid(), project_id=project_id, name=required(name, '达人名称', 100),
                    platform=str(platform)[:100], notes=str(notes)[:20000], created_at=now())
        c.execute('INSERT INTO creators VALUES (:id,:project_id,:name,:platform,:notes,:created_at)', item)
        self.event(c, project_id, None, '添加达人', item['name'])
        return item

    def update_creator(self, item_id, name, platform, notes, base=None):
        values = dict(name=required(name, '达人名称', 100), platform=str(platform)[:100], notes=str(notes)[:20000])
        with self.db(True) as c:
            old = self.one(c, 'creators', item_id)
            values = merge_edited_fields(old, values, base)
            c.execute('UPDATE creators SET name=?,platform=?,notes=? WHERE id=?',
                      (values['name'], values['platform'], values['notes'], item_id))
            self.event(c, old['project_id'], None, '更新达人', values['name'])

    def create_script(self, project_id, creator_id, title, content, package=None, intake=None, content_form_id=None,
                      new_creator_name=None, request_id=None, *, new_content_form=None):
        title = required(title, '脚本标题', 200)
        content = required(content, '脚本正文')
        if new_content_form is not None and (not isinstance(new_content_form, dict) or content_form_id):
            raise ValidationError('请选择已有内容形式，或填写新形式')
        item = dict(id=uid(), project_id=project_id, creator_id=creator_id, title=title,
                    status='draft', current_version_id=None, created_at=now(), updated_at=now(), content_form_id=None)
        source = package.get('source') if isinstance(package, dict) else None
        preview_token = source.get('preview_token') if isinstance(source, dict) else None
        if request_id is not None:
            request_id = required(request_id, '建稿请求编号', 100)
            # A paste has a fresh client timestamp on each submit. It is not an edit.
            request_package = package
            if isinstance(source, dict) and source.get('kind') == 'paste':
                request_package = dict(package, source={k:v for k,v in source.items() if k != 'imported_at'})
            intent = [project_id, creator_id, new_creator_name, content_form_id, title, content, request_package, intake or {}]
            if new_content_form is not None:
                intent.append(new_content_form)
            fingerprint = hashlib.sha256(json.dumps(intent, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        with self.db(True) as c:
            if request_id:
                previous = c.execute('SELECT script_id,fingerprint FROM script_creation_requests WHERE request_id=?', (request_id,)).fetchone()
                if previous:
                    saved = self.one(c, 'scripts', previous['script_id'])
                    if previous['fingerprint'] != fingerprint:
                        raise ScriptCreationConflict(saved)
                    return saved
            self.one(c, 'projects', project_id)
            if new_creator_name:
                creator = self._insert_creator(c, project_id, new_creator_name, '其他', '')
                item['creator_id'] = creator['id']
            else:
                creator = self.one(c, 'creators', creator_id)
            if creator['project_id'] != project_id:
                raise ValidationError('达人不属于当前项目')
            if new_content_form is not None:
                form = self._insert_content_form(c, project_id, new_content_form.get('name'), new_content_form.get('brief', ''), reuse=True)
            else:
                form = self.checked_content_form(c, project_id, content_form_id)
            item['content_form_id'] = form['id'] if form else None
            c.execute('INSERT INTO scripts (id,project_id,creator_id,title,status,current_version_id,created_at,updated_at,content_form_id) VALUES (:id,:project_id,:creator_id,:title,:status,:current_version_id,:created_at,:updated_at,:content_form_id)', item)
            if package is not None:
                package = self.materialize_preview(c, package)
                package=normalise_package(package,title,content)
                self.validate_assets(c,item['id'],package)
            v = self._append(c, item, package['body'] if package else content, '达人提交原稿', 'original', None,package)
            item['current_version_id'] = v['id']
            if package and package.get('source'):
                intake=intake or {}
                read=self._capture_review_read(c,item,package,intake.get('comments'),intake.get('comments_error',''),intake.get('identity','user'))
                c.execute('INSERT INTO review_adoptions VALUES (?,?,?)',(read['id'],v['id'],now()))
            if request_id:
                c.execute('INSERT INTO script_creation_requests(request_id,script_id,fingerprint) VALUES (?,?,?)', (request_id, item['id'], fingerprint))
        self.previews.discard(preview_token)
        return item

    def _append(self, c, script, content, note, source, run_id, package=None):
        self.ensure_script_writable(c,script['id'])
        if package is None:
            if script['current_version_id']:
                previous=self.one(c,'versions',script['current_version_id'])
                package=self.package_for(c,previous,script)
            else:package=normalise_package({},script['title'],content)
            package=dict(package,body=content)
            package.pop('sheets',None)
        n = c.execute('SELECT COALESCE(MAX(number),0)+1 FROM versions WHERE script_id=?', (script['id'],)).fetchone()[0]
        item = dict(id=uid(), script_id=script['id'], number=n, content=content, note=note,
                    source=source, parent_id=script['current_version_id'], run_id=run_id, created_at=now())
        c.execute('INSERT INTO versions VALUES (:id,:script_id,:number,:content,:note,:source,:parent_id,:run_id,:created_at)', item)
        c.execute('INSERT INTO version_packages VALUES (?,?)',(item['id'],json.dumps(package,ensure_ascii=False)))
        c.execute('INSERT INTO version_content_forms VALUES (?,?)', (item['id'], json.dumps(self.content_form_for(c, script), ensure_ascii=False)))
        item['package']=package
        c.execute('UPDATE scripts SET current_version_id=?,updated_at=?,status=? WHERE id=?',
                  (item['id'], now(), 'reviewed' if source == 'ai' else 'draft', script['id']))
        self.event(c, script['project_id'], script['id'], f'保存版本 V{n}', note, 'Agent' if source == 'ai' else '我')
        return item

    def save_version(self, script_id, content, note, base_version_id, source='manual', run_id=None):
        content = required(content, '脚本正文')
        note = required(note, '修改说明', 2000)
        with self.db(True) as c:
            script = self.one(c, 'scripts', script_id)
            if script['current_version_id'] != base_version_id:
                raise Conflict('脚本已有新版本。你的内容仍保留在编辑框中，请先复制备份，再刷新查看最新稿。')
            return self._append(c, script, content, note, source, run_id)

    def restore(self, script_id, version_id, base_version_id):
        with self.db(True) as c:
            script = self.one(c, 'scripts', script_id)
            version = self.one(c, 'versions', version_id)
            if version['script_id'] != script_id:
                raise ValidationError('版本不属于当前脚本')
            if script['current_version_id'] != base_version_id:
                raise Conflict('脚本已有新版本，请刷新后重试')
            restored = self._append(c, script, version['content'], f"恢复 V{version['number']}，保留全部历史", 'restore', None,self.package_for(c,version,script))
            c.execute('INSERT INTO review_restores VALUES (?,?)', (restored['id'], version_id))
            return restored

    def set_status(self, script_id, status, base_version_id):
        if status not in ('draft', 'reviewed', 'approved'):
            raise ValidationError('不支持的脚本状态')
        with self.db(True) as c:
            script = self.one(c, 'scripts', script_id)
            self.ensure_script_writable(c,script_id)
            if script['current_version_id'] != base_version_id:
                raise Conflict('脚本已更新，请确认最新版本后再操作')
            if status == 'approved':
                self._change_archive_state(c, script, self.script_lifecycle(c, script_id), 'finish')
            else:
                c.execute('UPDATE scripts SET status=?,updated_at=? WHERE id=?', (status, now(), script_id))
            self.event(c, script['project_id'], script_id, '变更状态', {'draft':'待 AI 审稿','reviewed':'待你处理','approved':'已定稿'}[status])

    def save_skill(self, skill_id, name, content, project_id=None, enabled=True, base_version_id=None, base_revision=None):
        name = required(name, 'Skill 名称', 100)
        content = required(content, 'Skill 内容', 30000)
        with self.db(True) as c:
            if project_id:
                self.one(c, 'projects', project_id)
            if skill_id:
                old = self.one(c, 'skills', skill_id)
                lifecycle=self._skill_lifecycle(c,skill_id)
                if lifecycle['deleted_at']:raise Conflict('这个 Skill 已删除，请先在已删除列表中恢复')
                if base_version_id is not None or base_revision is not None:
                    self._check_skill_revision(old,lifecycle,base_version_id,base_revision)
                if old['project_id'] != project_id:
                    raise ValidationError('Skill 创建后不能更换项目，请新建一份')
                c.execute('UPDATE skills SET name=?,enabled=? WHERE id=?', (name, int(bool(enabled)), skill_id))
            else:
                skill_id = uid()
                c.execute('INSERT INTO skills VALUES (?,?,?,?,?,?)', (skill_id, project_id, name, int(bool(enabled)), None, now()))
            n = c.execute('SELECT COALESCE(MAX(number),0)+1 FROM skill_versions WHERE skill_id=?', (skill_id,)).fetchone()[0]
            version_id = uid()
            c.execute('INSERT INTO skill_versions VALUES (?,?,?,?,?)', (version_id, skill_id, n, content, now()))
            c.execute('UPDATE skills SET current_version_id=? WHERE id=?', (version_id, skill_id))
            self.event(c, project_id, None, '保存 Skill', f'{name} · V{n}')
            return dict(id=skill_id, version_id=version_id, number=n)

    @staticmethod
    def _skill_lifecycle(c,skill_id):
        row=c.execute('SELECT * FROM skill_lifecycle WHERE skill_id=?',(skill_id,)).fetchone()
        return dict(row) if row else dict(deleted_at=None,revision=0)

    @staticmethod
    def _check_skill_revision(skill,lifecycle,base_version_id,base_revision):
        if base_version_id!=skill['current_version_id'] or str(base_revision)!=str(lifecycle['revision']):
            raise Conflict('这个 Skill 已在其他窗口更新，请刷新后再操作')

    @staticmethod
    def _skills(c,deleted=False):
        query='''SELECT s.*,v.content,v.number,p.name project_name,l.deleted_at,
            COALESCE(l.revision,0) management_revision,COALESCE(f.is_favorite,0) is_favorite
            FROM skills s JOIN skill_versions v ON v.id=s.current_version_id
            LEFT JOIN projects p ON p.id=s.project_id
            LEFT JOIN skill_lifecycle l ON l.skill_id=s.id
            LEFT JOIN skill_preferences f ON f.skill_id=s.id'''
        if deleted is not None:query+=' WHERE (l.deleted_at IS NOT NULL)=?'
        return rows(c.execute(query+' ORDER BY s.created_at,s.rowid',() if deleted is None else (int(deleted),)))

    def skills(self,deleted=False):
        with self.db() as c:
            return self._skills(c,deleted)

    def set_skill_favorite(self,skill_id,favorite):
        if not isinstance(favorite,bool):raise ValidationError('收藏状态应为是或否')
        with self.db(True) as c:
            self.one(c,'skills',skill_id)
            if self._skill_lifecycle(c,skill_id)['deleted_at']:raise ValidationError('已删除的 Skill 请先恢复')
            c.execute('INSERT INTO skill_preferences VALUES (?,?) ON CONFLICT(skill_id) DO UPDATE SET is_favorite=excluded.is_favorite',(skill_id,int(favorite)))
            return next(s for s in self._skills(c) if s['id']==skill_id)

    def set_skill_state(self,skill_id,action,base_version_id,base_revision):
        if action not in ('enable','disable','delete','restore'):raise ValidationError('不支持的 Skill 操作')
        with self.db(True) as c:
            skill=self.one(c,'skills',skill_id);lifecycle=self._skill_lifecycle(c,skill_id)
            self._check_skill_revision(skill,lifecycle,base_version_id,base_revision)
            if lifecycle['deleted_at'] and action!='restore':raise ValidationError('这个 Skill 已删除，请先恢复')
            if not lifecycle['deleted_at'] and action=='restore':raise ValidationError('这个 Skill 未被删除')
            deleted_at=now() if action=='delete' else None
            # Restoring never silently reactivates a rule in future reviews.
            enabled=action=='enable'
            c.execute('UPDATE skills SET enabled=? WHERE id=?',(int(enabled),skill_id))
            c.execute('INSERT INTO skill_lifecycle VALUES (?,?,?) ON CONFLICT(skill_id) DO UPDATE SET deleted_at=excluded.deleted_at,revision=excluded.revision',(skill_id,deleted_at,lifecycle['revision']+1))
            self.event(c,skill['project_id'],None,{'enable':'启用 Skill','disable':'停用 Skill','delete':'删除 Skill','restore':'恢复 Skill'}[action],skill['name'])
            return next(s for s in self._skills(c,action=='delete') if s['id']==skill_id)

    @staticmethod
    def _saved_skill_ids(c, script_id):
        saved = c.execute('SELECT skill_ids FROM script_skill_choices WHERE script_id=?', (script_id,)).fetchone()
        if saved:
            return json.loads(saved[0])
        return None

    @staticmethod
    def _previous_manual_skills(c, script_id):
        previous = c.execute("""SELECT json_extract(snapshot,'$.skills') FROM runs
            WHERE script_id=? AND json_extract(snapshot,'$.dialogue')=1
            AND json_extract(snapshot,'$.skill_selection_mode')='manual'
            AND coalesce(json_extract(snapshot,'$.context_erased'),0)=0 ORDER BY rowid DESC LIMIT 1""",
            (script_id,)).fetchone()
        return [s['id'] for s in json.loads(previous[0] or '[]')] if previous else []

    @staticmethod
    def _validate_skill_ids(skill_ids, available):
        allowed = {s['id'] for s in available}
        if not isinstance(skill_ids, list) or any(not isinstance(x, str) or x not in allowed for x in skill_ids):
            raise ValidationError('所选 Skill 不属于该项目、已停用或已删除')
        ids = list(dict.fromkeys(skill_ids))
        if len(ids) > 12:
            raise ValidationError('每份稿件最多选择 12 个 Skill')
        return ids

    def save_script_skill_ids(self, script_id, skill_ids):
        with self.db(True) as c:
            script = self.one(c, 'scripts', script_id)
            available = [s for s in self._skills(c) if s['enabled'] and s['project_id'] in (None, script['project_id'])]
            ids = self._validate_skill_ids(skill_ids, available)
            c.execute('INSERT OR REPLACE INTO script_skill_choices(script_id,skill_ids) VALUES(?,?)',
                      (script_id, json.dumps(ids)))
            return dict(skill_ids=ids)

    def _snapshot(self, c, script_id, skill_ids=None, *, use_project_memory=True, defer_references=False):
        script = self.one(c, 'scripts', script_id)
        project = self.one(c, 'projects', script['project_id'])
        creator = self.one(c, 'creators', script['creator_id'])
        version = self.one(c, 'versions', script['current_version_id'])
        available = [s for s in self._skills(c) if s['enabled'] and s['project_id'] in (None,project['id'])]
        if skill_ids is None:
            skill_ids = self._saved_skill_ids(c, script_id)
            if skill_ids is None:
                skill_ids = self._previous_manual_skills(c, script_id)
        else:
            skill_ids = self._validate_skill_ids(skill_ids, available)
        available = [s for s in available if s['id'] in skill_ids]
        package=self.package_for(c,version,script)
        version['package']=package
        media=self.media_for(c,package,script_id)
        snap=dict(script=script, project=project, content_form=self.content_form_for(c,script), creator=creator, version=version, skills=available,media=media,
                  skill_selection_mode='manual', approved_script=self.approved_script(c,script_id),review_workflow=self.review_context(c,script))
        if not defer_references:
            self._turn_references(c,snap,'full',use_project_memory)
        return snap

    def _turn_references(self,c,snap,scope,enabled):
        script=snap['script']
        pid=script['project_id']
        query=snap.get('instruction','')
        if scope=='full':
            query=(package_text(snap['version']['package'])+'\n'+query).strip()
        cases=[]
        if enabled and scope in ('full','cases','lookup'):
            cases=[case for case in self._cases(c,pid) if case['enabled'] and case['confirmed'] and case.get('content_form_id') in (None,script.get('content_form_id'))]
        matches=self.rank_cases(cases,query) if cases and scope!='lookup' else []
        if scope=='cases':
            from review_context import case_lookup
            matches=case_lookup(cases,query,matches)
        snap.update(case_catalog=cases,
                    style_references=self.select_style_references(c,script) if enabled and scope=='full' else [],
                    memory_catalog=self._memories(c,script) if enabled and scope in ('full','lookup') else [],
                    memory_retractions=self.memory_retractions(c,script) if enabled else [],
                    retrieval=dict(method='项目与内容形式隔离 + 触发短语 + 中文片段相关检索',cases=matches,
                                   query=query[:1000],notice='相关分数不是卡审概率，案例不构成平台通过保证'))

    def snapshot(self, script_id, skill_ids=None):
        with self.db() as c:
            return self._snapshot(c, script_id, skill_ids)

    @staticmethod
    def _confirmed_suggestion(c, script_id, snapshot, previous_id):
        from annotation_drafts import suggestion_followup_request
        if not previous_id or previous_id == snapshot['history_window']['after'] or snapshot.get('full_review'):
            return None
        record = c.execute("""WITH copies AS (
              SELECT document_id,scope,NULL AS heading,draft_text AS body_text,run_id,script_id,'revision' AS origin
              FROM feishu_revision_writes WHERE script_id=:sid AND run_id=:rid AND pending IS NULL AND draft_text!=''
                AND (scope='document' OR scope LIKE 'article:%')
              UNION ALL
              SELECT document_id,scope,heading,body_text,run_id,script_id,'suggestion' AS origin
              FROM feishu_suggestion_sections WHERE script_id=:sid AND run_id=:rid AND pending IS NULL
                AND heading_id IS NOT NULL AND body_id IS NOT NULL AND body_text!='' AND heading!='')
            SELECT s.document_id,s.scope,s.heading,s.body_text,s.origin,r.snapshot
            FROM runs r JOIN copies s ON s.run_id=r.id AND s.script_id=r.script_id
            WHERE r.id=:rid AND r.script_id=:sid AND r.status='completed' AND r.mode='review'
              AND coalesce(json_extract(r.snapshot,'$.context_erased'),0)=0
              AND coalesce(json_extract(r.snapshot,'$.legacy_private_reply'),0)=0 ORDER BY s.origin LIMIT 1""",
            dict(rid=previous_id, sid=script_id)).fetchone()
        if not record:
            return None
        scope = record['scope']
        if scope != 'document' and not (scope.startswith('article:') and scope[8:].isascii() and scope[8:].isdigit()):
            return None
        article = None if scope == 'document' else int(scope[8:])
        if not suggestion_followup_request(snapshot['instruction'], article):
            return None
        previous = json.loads(record['snapshot'])
        if (opinion_scope(previous) != opinion_scope(snapshot) or
                previous['script'].get('content_form_id') != snapshot['script'].get('content_form_id')):
            return None

        def source_link(snap):
            source = snap['version']['package'].get('source') or {}
            read_id = (snap.get('review_workflow') or {}).get('source_read_id')
            if read_id:
                read = c.execute('SELECT source FROM review_reads WHERE id=? AND script_id=?',(read_id,script_id)).fetchone()
                if not read:
                    return None
                source = json.loads(read['source'])
            if source.get('kind') != 'feishu' or source.get('sheet_id'):
                return None
            try:
                url,kind,token = document_link(source.get('url'))
            except (ValueError, ValidationError):
                return None
            return (url.rstrip('/'),kind,token) if kind in ('wiki','docx') else None

        current = source_link(snapshot)
        if not current:
            return None
        if current[1] == 'docx':
            if current[2] != record['document_id']:
                return None
        elif current != source_link(previous):
            return None
        if record['origin'] == 'revision':
            heading = '最终稿' if article is None else f'第{article}篇最终稿'
            return dict(article=article,heading=heading,text=record['body_text'],origin='revision',document_id=record['document_id'])
        return dict(article=article,heading=record['heading'],text=record['body_text'])

    def create_run(self, script_id, mode, model, skill_ids=None, instruction='', feedback_round_id=None, dialogue=False, base_version_id=None, request_id=None, full_review=False,
                   *, model_override=None, use_history=_DEFAULT_HISTORY, use_project_memory=True, chat_image_ids=None, vision_enabled=False,
                   feishu_comment_selection=None):
        if mode not in ('review', 'pipeline'):
            raise ValidationError('未知执行方式')
        if use_history is _DEFAULT_HISTORY:
            use_history = dialogue
        if not isinstance(use_history,bool) or not isinstance(use_project_memory,bool):
            raise ValidationError('沿用对话和项目记忆选项须为是或否')
        if feishu_comment_selection is not None:
            selection = feishu_comment_selection
            if (not dialogue or full_review or feedback_round_id or not isinstance(selection, dict)
                    or not isinstance(selection.get('read_id'), str) or not 0 < len(selection['read_id']) <= 100
                    or not isinstance(selection.get('ids'), list) or not 1 <= len(selection['ids']) <= 30
                    or any(not isinstance(key, str) or not 0 < len(key) <= 200 for key in selection['ids'])
                    or len(set(selection['ids'])) != len(selection['ids'])):
                raise ValidationError('请从当前稿件选择飞书评论，每轮最多 30 条。单独审稿前请清除评论范围。')
            use_history = False
        if chat_image_ids is None:
            chat_image_ids = []
        if (not isinstance(chat_image_ids, list) or len(chat_image_ids) > 24
                or any(not isinstance(i, str) or not 0 < len(i) <= 100 for i in chat_image_ids)
                or len(set(chat_image_ids)) != len(chat_image_ids)):
            raise ValidationError('请重新选择对话附图，每次最多 24 张')
        with self.db(True) as c:
            if request_id is not None:
                request_id = required(request_id, '审稿请求编号', 100)
                payload = [script_id, mode, dialogue, base_version_id, instruction, skill_ids, feedback_round_id]
                if full_review:
                    payload.append('full_review')
                if model_override is not None or not (use_history and use_project_memory):
                    payload.append(dict(model_override=model_override, use_history=use_history, use_project_memory=use_project_memory))
                if chat_image_ids:
                    payload.append(dict(chat_image_ids=chat_image_ids))
                if feishu_comment_selection is not None:
                    payload.append(dict(feishu_comment_selection=feishu_comment_selection))
                fingerprint = hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()
                previous = c.execute('SELECT run_id, fingerprint FROM review_submissions WHERE request_id=?', (request_id,)).fetchone()
                if previous:
                    if fingerprint != previous['fingerprint']:
                        raise Conflict('这次提交对应另一笔审稿要求，请核对稿件和输入后重新发送。')
                    item = self._decode_run(self.one(c, 'runs', previous['run_id']))
                    self._load_history(c, item)
                    return dict(self.scope_run_memories(item), replayed=True)
            self.ensure_script_writable(c,script_id)
            active = c.execute("SELECT 1 FROM runs WHERE script_id=? AND status IN ('queued','running')", (script_id,)).fetchone()
            if active:
                raise Conflict('该脚本已有正在执行的任务')
            snap = self._snapshot(c, script_id, skill_ids, defer_references=True)
            from script_intake import excel_context_boundary
            excel_start = excel_context_boundary(c,script_id,snap['version']['number'])
            snap['excel_scope_start'] = excel_start
            snap['feedback_round'] = self.feedback_snapshot(c, script_id, feedback_round_id)
            if snap['feedback_round']:snap['approved_script']=snap['feedback_round'].get('approved_script')
            context = snap['review_workflow']
            if context.get('confirmed_opinion') and not opinion_scope_matches(c,context['confirmed_opinion']['run_id'],snap):
                context.update(confirmed_opinion=None,feedback_items=[],changes_since_confirmation=[],confirmed_content_form=None,
                               content_form_changed_since_confirmation=False,
                               notice='反馈轮次、拍摄基准或工作表送审范围已变化，此轮仅参考相同范围的历史审稿。')
            snap['agent_runtime'] = 'openai-agents'
            if base_version_id is not None and snap['version']['id']!=base_version_id:raise Conflict('稿件已有新版本，请刷新后再审核；补充要求仍保留在输入框中')
            if feishu_comment_selection is not None:
                from feishu_comment_locations import limit_to_selected_comments
                read_id = context.get('source_read_id')
                if read_id != feishu_comment_selection['read_id']:
                    raise Conflict('飞书评论已更新，请重新选择本轮评论。')
                limit_to_selected_comments(context, feishu_comment_selection, self._review_read(c, read_id),
                                           snap['version']['package']['body'])
            if chat_image_ids:
                if not dialogue or not vision_enabled:
                    raise ValidationError('请为当前对话选择支持识图的模型，并开启图片输入后再发送。')
                manuscript_images = sum(m['kind'] in ('cover','image','video_frame') for m in snap['media'])
                if manuscript_images + len(chat_image_ids) > 24:
                    raise ValidationError(f'稿件已有 {manuscript_images} 张图片或视频采样帧，加上对话附图后每轮最多 24 张。')
                self.media_uploads.insert_assets(c, script_id, chat_image_ids)
                snap['chat_images'] = []
                for image_id in chat_image_ids:
                    image = c.execute("SELECT id,name FROM assets WHERE id=? AND script_id=? AND kind='chat_image'",
                                      (image_id, script_id)).fetchone()
                    if image is None:
                        raise ValidationError('对话附图已失效或不属于当前稿件，请重新粘贴图片。')
                    snap['chat_images'].append(dict(image))
                if isinstance(instruction, str) and not instruction.strip():
                    instruction = '请描述本轮附图展示了什么。'
            snap['instruction'] = str(instruction)[:10000]
            if full_review:
                snap['full_review'] = True
            snap.update(use_history=use_history,use_project_memory=use_project_memory)
            if model_override is not None:
                snap['model_override']=model_override
            if dialogue:
                if mode!='review':raise ValidationError('审稿对话只支持审核模式')
                snap['instruction']=required(instruction,'审核要求',10000)
                snap['dialogue']=True
            if use_history:
                confirmed=snap['review_workflow'].get('confirmed_opinion')
                latest=c.execute('SELECT id FROM runs WHERE script_id=? ORDER BY rowid DESC LIMIT 1',(script_id,)).fetchone()
                snap['history_window'] = dict(after=confirmed['run_id'] if confirmed else None, through=latest['id'] if latest else None,
                                              include_recovered_drafts=True, include_recovered_readings=True, include_recovered_chat=True)
                if dialogue:
                    followup=self._confirmed_suggestion(c,script_id,snap,snap['history_window']['through'])
                    if followup:snap['suggestion_followup']=followup
                    from annotation_drafts import final_draft_request, final_article_from_history
                    if not full_review and final_draft_request(instruction):
                        # Reuse the same history permissions and version window as the conversation.
                        context_snapshot = dict(snap)
                        self._load_history(c, dict(script_id=script_id,snapshot=context_snapshot))
                        package_body, same_article = self._final_sources(c, snap)
                        article = final_article_from_history(instruction, package_body, context_snapshot['conversation'],
                                                             snap['version']['id'], same_article)
                        if article is not None:
                            snap['final_draft_article'] = article
            if mode=='pipeline' and not feedback_round_id and c.execute('SELECT 1 FROM feedback_rounds WHERE script_id=?',(script_id,)).fetchone():raise ValidationError('请选择已收齐的反馈轮次后生成改稿新版')
            from script_intake import check_legacy_excel
            check_legacy_excel(c,snap['version']['package'])
            if snap.get('approved_script'):
                check_legacy_excel(c,snap['approved_script'].get('package') or {},subject='客户批准的拍摄基准',current=snap['version']['package'])
            if snap['feedback_round']:
                check_legacy_excel(c,snap['feedback_round'].get('source_package') or {},subject='所选反馈轮次的来源稿',current=snap['version']['package'])
            from review_context import turn_scope, reference_revision
            if dialogue:
                snap['reference_revision']=reference_revision(c,snap)
            scope=turn_scope(c,snap)
            snap['reference_scope']=scope
            self._turn_references(c,snap,scope,use_project_memory)
            item = dict(id=uid(), script_id=script_id, project_id=snap['project']['id'], mode=mode,
                        status='queued', stage='等待执行', snapshot=json.dumps(snap, ensure_ascii=False),
                        model=model, error=None, output_version_id=None, created_at=now(), finished_at=None)
            c.execute('INSERT INTO runs VALUES (:id,:script_id,:project_id,:mode,:status,:stage,:snapshot,:model,:error,:output_version_id,:created_at,:finished_at)', item)
            if request_id is not None:
                c.execute('INSERT INTO review_submissions(request_id,run_id,fingerprint) VALUES (?,?,?)', (request_id,item['id'],fingerprint))
            self.event(c, item['project_id'], script_id, '启动 Agent', '自动审核与改稿' if mode == 'pipeline' else '仅审核', 'Agent')
            item = self._decode_run(item)
            self._load_history(c, item)
        if chat_image_ids:
            self.media_uploads.discard(script_id, chat_image_ids)
        return item

    @staticmethod
    def _final_sources(c, snap):
        from functools import lru_cache
        from annotation_drafts import article_bounds, same_numbered_article
        from feishu_suggestions import original_text
        current = snap['version']['package']
        source = current.get('source') or {}
        sections = []
        if source.get('kind') == 'feishu' and source.get('url'):
            _, kind, token = document_link(source['url'])
            if kind == 'docx':
                sections = [dict(row) for row in c.execute("""SELECT heading,body_text,heading_id,body_id
                    FROM feishu_suggestion_sections WHERE script_id=? AND document_id=? AND pending IS NULL
                    AND heading_id IS NOT NULL AND body_id IS NOT NULL""", (snap['script']['id'], token))]
        body = original_text(current.get('body') or snap['version']['content'], sections, {})

        @lru_cache(maxsize=None)
        def matches(version_id, article):
            row = c.execute("""SELECT v.content,p.payload FROM versions v LEFT JOIN version_packages p ON p.version_id=v.id
                               WHERE v.id=? AND v.script_id=?""", (version_id, snap['script']['id'])).fetchone()
            if not row:
                return False
            previous = json.loads(row['payload']) if row['payload'] else {}
            origin = previous.get('source') or {}
            if any(origin.get(key) != source.get(key) for key in ('kind', 'url', 'sheet_id', 'range', 'xlsx_scope_key')):
                return False
            previous_body = original_text(previous.get('body') or row['content'], sections, {})
            if article is not None and not same_numbered_article(previous_body, body, article):
                return False
            previous_bounds, new_bounds = article_bounds(previous_body, article), article_bounds(body, article)
            if not previous_bounds or not new_bounds:
                # A user-edited suggestion can make a verbatim rebase unsafe even
                # though the article's number and distinguishing text still match.
                return 'updated' if article is not None else False
            old = previous_body[slice(*previous_bounds)].strip()
            new = body[slice(*new_bounds)].strip()
            return 'unchanged' if old == new else 'updated'
        return body, matches

    def final_revision_history(self, snap):
        from annotation_drafts import final_revision_dialogue
        if not snap.get('use_history') or snap.get('context_erased') or snap.get('legacy_private_reply'):
            return []
        version = snap['version']
        with self.db() as c:
            body, same_article = self._final_sources(c, snap)
            return final_revision_dialogue(snap['instruction'], body,
                                           snap.get('conversation', []), version['id'], snap.get('final_draft_article'),
                                           same_article)

    @staticmethod
    def _load_history(c, item):
        snap = item['snapshot']
        if snap.get('context_erased') or snap.get('legacy_private_reply') or snap.get('use_history') is False:
            snap.pop('suggestion_followup', None)
        window = snap.pop('history_window', None)
        if snap.get('use_history') is False:
            snap['conversation']=[]
            return
        if window is None:
            if snap.get('context_erased') and 'conversation' in snap:snap['conversation']=[]
            return
        history = snap['conversation'] = []
        if snap.get('context_erased') or not window['through']:
            return
        scope = ((snap.get('version') or {}).get('package',{}).get('source') or {}).get('xlsx_scope_key')
        include_drafts = bool(window.get('include_recovered_drafts'))
        include_readings = bool(window.get('include_recovered_readings'))
        include_chat = bool(window.get('include_recovered_chat'))
        records = c.execute(f"""
            SELECT r.id, json_extract(r.snapshot,'$.version.id') AS version_id,
                   json_extract(r.snapshot,'$.version.number') AS version_number,
                   json_extract(r.snapshot,'$.instruction') AS instruction, s.content,s.stage,r.mode,
                   CASE WHEN s.stage='审稿结构化草稿' THEN json_object({DIALOGUE_CONTEXT_FIELDS}) END AS dialogue_context
            FROM runs r JOIN run_steps s ON s.run_id=r.id
            WHERE r.script_id=? AND ((r.status='completed' AND s.stage IN ('审核报告','审核对话'))
              OR (r.status='failed' AND ((? AND r.error=?) OR (? AND r.error=?)) AND s.stage='审稿结构化草稿'))
              AND coalesce(json_extract(r.snapshot,'$.legacy_private_reply'),0)=0
              AND coalesce(json_extract(r.snapshot,'$.context_erased'),0)=0
              AND json_extract(r.snapshot,'$.script.content_form_id') IS ?
              AND (? IS NULL OR json_extract(r.snapshot,'$.version.package.source.xlsx_scope_key')=?)
              AND json_extract(r.snapshot,'$.feedback_round.id') IS ?
              AND json_extract(r.snapshot,'$.approved_script.id') IS ?
              AND json_extract(r.snapshot,'$.excel_scope_start') IS ?
              AND (? IS NULL OR r.rowid>(SELECT rowid FROM runs WHERE id=?))
              AND r.rowid<=(SELECT rowid FROM runs WHERE id=?)
            ORDER BY r.rowid,s.created_at,s.rowid
        """, (item['script_id'],include_drafts or include_readings or include_chat,REVIEW_FORMAT_ERROR,
              include_chat,REVIEW_PARSE_ERROR,snap['script'].get('content_form_id'),
              scope,scope,*opinion_scope(snap),window['after'],window['after'],window['through']))
        previous_id = None
        for row in records:
            content = row['content']
            if row['stage'] == '审稿结构化草稿':
                context = json.loads(row['dialogue_context'])
                rewrite = dialogue_rewrite(context, row['mode'])
                enabled = include_drafts if rewrite else include_readings if dialogue_reading(context, row['mode']) else include_chat
                if not enabled:
                    continue
                content = recover_dialogue_answer(content, context, row['mode'])
                if not content:
                    continue
            if row['id'] != previous_id:
                history.append(dict(version_id=row['version_id'],version_number=row['version_number'],
                                    user=row['instruction'] or '审核这篇稿件',assistant=content))
                previous_id = row['id']
            else:
                history[-1]['assistant'] += '\n' + content
        if history and include_chat and Store._is_creator_feedback(c, previous_id):
            history[-1]['creator_feedback'] = True

    @staticmethod
    def _is_creator_feedback(c, run_id):
        return bool(c.execute("""SELECT 1 FROM run_steps WHERE run_id=? AND stage='审稿结构化结果'
                                 AND CASE WHEN json_valid(content) THEN json_type(content,'$.creator_feedback')='array' END LIMIT 1""",
                              (run_id,)).fetchone())

    @staticmethod
    def _decode_run(item):
        item['snapshot'] = json.loads(item['snapshot']) if isinstance(item['snapshot'], str) else item['snapshot']
        return item

    @staticmethod
    def _show_dialogue_result(c, run, packages=None):
        snap = run['snapshot']
        if run['status'] == 'completed':
            if not run.get('older_messages') and not snap.get('context_erased') and not snap.get('legacy_private_reply') and Store._is_creator_feedback(c, run['id']):
                run['creator_feedback'] = True
                return
            if not is_dialogue_only_answer(c, run['id'], snap, run['mode']):
                return
        elif (run['status'] == 'failed' and run['error'] in (REVIEW_FORMAT_ERROR, REVIEW_PARSE_ERROR) and not run.get('older_messages')
              and dialogue_answer_request(snap, run['mode'])):
            row = c.execute("""SELECT content FROM run_steps WHERE run_id=? AND stage='审稿结构化草稿'
                               ORDER BY rowid DESC LIMIT 1""", (run['id'],)).fetchone()
            answer = recover_dialogue_answer(row[0], snap, run['mode']) if row else None
            if not answer:
                return
            run['recovered_answer'] = answer
        else:
            return
        rewrite = dialogue_rewrite(snap, run['mode'])
        if not rewrite and run['status'] == 'completed':
            version = snap['version']
            package = version.get('package') or (packages or {}).get(version['id']) or {}
            source = package.get('source') or {}
            if source.get('kind') == 'feishu' and not source.get('sheet_id') and not snap.get('context_erased'):
                from annotation_drafts import whole_draft
                reply = next((step['content'] for step in reversed(run['steps']) if step['stage'] == '审核对话'), '')
                previous = snap.get('suggestion_followup')
                rewrite = bool(whole_draft(snap.get('instruction') or '', reply, package.get('body') or '',
                                          previous, context_article=snap.get('final_draft_article')))
        run['dialogue_draft' if rewrite else 'dialogue_answer'] = True

    def run(self, run_id):
        with self.db() as c:
            item = self._decode_run(self.one(c, 'runs', run_id))
            self._load_history(c, item)
            item['steps'] = rows(c.execute('SELECT * FROM run_steps WHERE run_id=? ORDER BY created_at,rowid', (run_id,)))
            self.attach_run_activity(c, [item])
            self._show_dialogue_result(c, item)
            attach_review_citations(item, item['steps'])
            return self.scope_run_memories(item)

    @staticmethod
    def attach_run_activity(c, runs):
        by_id = {run['id']: run for run in runs}
        ids = list(by_id)
        stage_marks = ','.join('?' for _ in REVIEW_ACTIVITY)
        for run in runs:
            run['activity'] = []
        for start in range(0, len(ids), 400):
            batch = ids[start:start + 400]
            id_marks = ','.join('?' for _ in batch)
            legacy_reads = {}
            for step in c.execute(f'''SELECT run_id,stage,created_at,
                    CASE WHEN stage='风格参考' AND json_valid(content) THEN json_array_length(content) END AS sample_count FROM run_steps
                    WHERE run_id IN ({id_marks}) AND stage IN ({stage_marks}) ORDER BY created_at,rowid''',
                    (*batch, *REVIEW_ACTIVITY)):
                run_id = step['run_id']
                activity = by_id[run_id]['activity']
                label = REVIEW_ACTIVITY[step['stage']]
                if step['stage']=='风格参考':
                    if not step['sample_count']:
                        # A purged historical sample is not a zero-match search.
                        continue
                    label = label.format(step['sample_count'])
                if step['stage']=='工具读取稿件资料':
                    count = legacy_reads.get(run_id, 0) + 1
                    legacy_reads[run_id] = count
                    label = label.format(count)
                    if count > 1:
                        activity[-1].update(label=label, at=step['created_at'])
                        continue
                else:
                    legacy_reads.pop(run_id, None)
                activity.append(dict(label=label, at=step['created_at']))

    def stage(self, run_id, stage):
        with self.db(True) as c:
            c.execute("UPDATE runs SET status='running',stage=? WHERE id=? AND status IN ('queued','running')", (stage, run_id))

    def add_step(self, run_id, stage, content):
        with self.db(True) as c:
            c.execute("""INSERT INTO run_steps SELECT ?,?,?,?,? WHERE NOT EXISTS
                      (SELECT 1 FROM runs WHERE id=? AND status='cancelled')""",
                      (uid(), run_id, stage, content, now(), run_id))

    def stop_dialogue(self, script_id, run_id):
        with self.db(True) as c:
            run = self.one(c, 'runs', run_id)
            if run['script_id'] != script_id or not json.loads(run['snapshot']).get('dialogue'):
                raise ValidationError('只能停止当前稿件的审稿对话。')
            status = run['status']
            if status in ('queued', 'running'):
                status = 'cancelled'
                c.execute("UPDATE runs SET status='cancelled',stage='已停止',finished_at=? WHERE id=?", (now(), run_id))
                c.execute("""UPDATE learning_jobs SET status='cancelled',finished_at=?
                             WHERE source_kind='run' AND source_id=? AND status IN ('queued','running')""",
                          (now(), run_id))
                self.event(c, run['project_id'], script_id, '已停止审稿对话', '本轮未纳入后续对话。', '用户')
            return dict(id=run_id, status=status)

    def finish_run(self, run_id, error=None, output_version_id=None):
        with self.db(True) as c:
            item = self.one(c, 'runs', run_id)
            if item['status'] == 'cancelled':
                return
            c.execute('UPDATE runs SET status=?,stage=?,error=?,output_version_id=?,finished_at=? WHERE id=?',
                      ('failed' if error else 'completed', '执行失败' if error else '执行完成', error, output_version_id, now(), run_id))
            if not error and item['mode'] == 'review':
                snap = json.loads(item['snapshot'])
                if not is_dialogue_only_answer(c, run_id, snap, item['mode']):
                    c.execute("UPDATE scripts SET status='reviewed',updated_at=? WHERE id=? AND current_version_id=? AND status!='approved'",
                              (now(), item['script_id'], snap['version']['id']))
            self.event(c, item['project_id'], item['script_id'], 'Agent 失败' if error else 'Agent 完成', error or '审核结果已保存，等待你查看和处理', 'Agent')

    def recover_runs(self):
        with self.db() as c:
            unfinished = rows(c.execute("SELECT id FROM runs WHERE status IN ('queued','running')"))
        for item in unfinished:
            self.finish_run(item['id'], '上次运行因工作台关闭而中断。已保留输入和执行记录，可重新运行。')

    def _run_summaries(self, c, script_id, all_messages, packages):
        runs = rows(c.execute(f"""
            SELECT id,script_id,project_id,mode,status,stage,model,error,output_version_id,created_at,finished_at,
              json_object('version',json_object('id',json_extract(snapshot,'$.version.id'),'number',json_extract(snapshot,'$.version.number')),
                  'chat_images',json_extract(snapshot,'$.chat_images'),
                  'selected_feishu_comment_count',CASE WHEN json_extract(snapshot,'$.review_workflow.selected_feishu_comments') THEN json_array_length(snapshot,'$.review_workflow.source_comments') END,
                  'requirements_current',({REVIEW_INPUT_MATCH}),
                  {DIALOGUE_CONTEXT_FIELDS},
                  'script',json_object('content_form_id',json_extract(snapshot,'$.script.content_form_id')),
                  'review_workflow',json_object('stage',json_extract(snapshot,'$.review_workflow.stage'),
                      'source_read_id',json_extract(snapshot,'$.review_workflow.source_read_id'))) AS snapshot
            FROM runs WHERE script_id=? ORDER BY created_at DESC,rowid DESC
        """, (*current_review_inputs(c, script_id),script_id)))
        by_id = {r['id']:self._decode_run(r) for r in runs}
        for run in runs:
            run.update(steps=[],summary_only=True)
        for i,run in enumerate(runs):
            run['older_messages'] = i >= 20 and not all_messages
        self.attach_run_activity(c, [run for run in runs if not run['older_messages']])
        citation_steps = defaultdict(list)
        for row in c.execute("""
            WITH recent AS (SELECT id FROM runs WHERE script_id=? ORDER BY created_at DESC,rowid DESC LIMIT 20)
            SELECT s.run_id,s.stage,s.created_at,
               CASE WHEN s.stage='审稿经验检索' THEN CASE WHEN json_valid(s.content)
                   THEN json_object('count',json_array_length(s.content,'$.memories'),
                       'method',json_extract(s.content,'$.method'),'notice',json_extract(s.content,'$.notice')) ELSE '{}' END
                   WHEN s.stage IN ('审核报告','审核对话','AI 改稿','改稿复核') AND json_extract(r.snapshot,'$.legacy_private_reply')=1 THEN ?
                   ELSE s.content END AS content
            FROM run_steps s JOIN runs r ON r.id=s.run_id WHERE r.script_id=?
              AND (s.stage IN ('审核报告','审核对话','AI 改稿','改稿复核','AI 执行信息','AI 分级执行信息','AI 精简执行信息','审稿经验检索')
                   OR (r.status='completed' AND s.stage IN ('审稿结构化结果','项目规则核对')
                       AND COALESCE(json_extract(r.snapshot,'$.context_erased'),0)=0
                       AND COALESCE(json_extract(r.snapshot,'$.legacy_private_reply'),0)=0))
              AND (? OR r.id IN (SELECT id FROM recent) OR s.stage IN ('AI 执行信息','审稿经验检索'))
            ORDER BY s.created_at,s.rowid
        """, (script_id,PRIVATE_REPLY_NOTICE,script_id,all_messages)):
            if row['stage'] in ('审稿结构化结果','项目规则核对'):
                citation_steps[row['run_id']].append(dict(row))
            else:
                by_id[row['run_id']]['steps'].append(dict(row))
        for run in runs:
            self._show_dialogue_result(c, run, packages)
            if run['id'] in citation_steps:
                attach_review_citations(run, run['steps']+citation_steps[run['id']])
        return runs

    def script(self, script_id, compact=False, all_messages=False):
        with self.db() as c:
            script = self.one(c, 'scripts', script_id)
            script.update(self.script_lifecycle(c,script_id))
            script['creator'] = self.one(c, 'creators', script['creator_id'])
            script['project'] = self.one(c, 'projects', script['project_id'])
            script['content_form'] = self.content_form_for(c,script)
            script['content_form_name'] = script['content_form']['name'] if script['content_form'] else None
            script['style_references'] = self.select_style_references(c,script)
            script['versions'] = rows(c.execute('SELECT * FROM versions WHERE script_id=? ORDER BY number', (script_id,)))
            for v in script['versions']:v['package']=self.package_for(c,v,script)
            script['media']=[self.asset_summary(a) for a in c.execute(
                f"SELECT {self.asset_columns} FROM assets WHERE script_id=? AND kind!='chat_image' ORDER BY created_at,rowid", (script_id,))]
            script['current_media']=self.media_for(c,script['versions'][-1]['package'],script_id)
            script['matching_cases']=self._search_cases(c,script['project_id'],package_text(script['versions'][-1]['package']),content_form_id=script.get('content_form_id'))
            script['events'] = rows(c.execute('SELECT * FROM events WHERE script_id=? ORDER BY created_at DESC,rowid DESC', (script_id,)))
            if compact:
                closed = bool(script.get('archived_at')) or script['status'] == 'approved'
                script['runs'] = self._run_summaries(c, script_id, all_messages or closed,
                                                    {v['id']: v['package'] for v in script['versions']})
                # Older workspaces retained explicit choices only in submitted reviews.
                script['manual_skill_ids'] = self._saved_skill_ids(c, script_id)
                script['last_manual_skill_ids'] = (script['manual_skill_ids'] if script['manual_skill_ids'] is not None
                                                   else self._previous_manual_skills(c, script_id))
            else:
                run_ids = [r['id'] for r in c.execute('SELECT id FROM runs WHERE script_id=? ORDER BY created_at DESC,rowid DESC', (script_id,))]
        if not compact:
            script['runs'] = [self.run(x) for x in run_ids]
        script['delivery'] = self.delivery(script_id)
        script['learning'] = self.learning_state(script_id)
        script['review_workflow'] = self.review_workflow(script_id)
        attach_sheet_writeback_status(script)
        return script

    def set_project_visibility(self, project_id, previous, status):
        if status not in ('active','archived','deleted'):
            raise ValidationError('项目操作无效')
        with self.db(True) as c:
            if not c.execute('SELECT 1 FROM projects WHERE id=?',(project_id,)).fetchone():
                raise ValidationError('找不到项目')
            row=c.execute('SELECT status FROM project_visibility WHERE project_id=?',(project_id,)).fetchone()
            if (row[0] if row else 'active') != previous:
                raise Conflict('项目状态已变化，请刷新后再操作')
            if c.execute("SELECT 1 FROM runs WHERE project_id=? AND status IN ('queued','running')",(project_id,)).fetchone():
                raise Conflict('项目中有运行中的任务，请等待完成后再操作')
            if status=='active':
                c.execute('DELETE FROM project_visibility WHERE project_id=?',(project_id,))
            else:
                c.execute('INSERT OR REPLACE INTO project_visibility VALUES (?,?)',(project_id,status))
            return dict(status=status)

    def state(self):
        with self.db() as c:
            projects = rows(c.execute('''SELECT p.*, f.name brief_file_name, cs.url case_sheet_url,
                cs.sheet_id case_sheet_id, cs.name case_sheet_name, cs.updated_at case_sheet_updated_at FROM projects p
                LEFT JOIN project_case_sheets cs ON cs.project_id=p.id
                LEFT JOIN project_brief_files f ON f.id=p.brief_file_id ORDER BY p.created_at'''))
            hidden=dict(c.execute('SELECT project_id,status FROM project_visibility'))
            inactive=[dict(id=p['id'],name=p['name'],status=hidden[p['id']]) for p in projects if p['id'] in hidden]
            projects=[p for p in projects if p['id'] not in hidden]
            creators = rows(c.execute('SELECT * FROM creators ORDER BY created_at'))
            scripts = rows(c.execute('''SELECT s.*,c.name creator_name,c.platform,p.name project_name,
                v.number version_number,length(v.content) word_count,f.name content_form_name
                FROM scripts s JOIN creators c ON c.id=s.creator_id JOIN projects p ON p.id=s.project_id
                JOIN versions v ON v.id=s.current_version_id LEFT JOIN content_forms f ON f.id=s.content_form_id ORDER BY s.updated_at DESC'''))
            runs = rows(c.execute('''SELECT r.id,r.script_id,r.project_id,r.mode,r.status,r.stage,r.model,r.error,
                r.created_at,r.finished_at,s.title,c.name creator_name,p.name project_name
                FROM runs r JOIN scripts s ON r.script_id=s.id JOIN creators c ON s.creator_id=c.id
                JOIN projects p ON r.project_id=p.id ORDER BY r.created_at DESC'''))
            events = rows(c.execute('SELECT * FROM events ORDER BY created_at DESC,rowid DESC LIMIT 60'))
            skills=self._skills(c,deleted=None)
            # The list only needs counts and destinations, not the feedback text or attachments.
            pending_rounds = {}
            for row in c.execute('''SELECT r.script_id,r.id,r.number,COUNT(*) pending
                    FROM feedback_rounds r JOIN feedback_items i ON i.round_id=r.id
                    JOIN feedback_revisions v ON v.id=i.current_revision_id
                    WHERE COALESCE(json_extract(v.payload,'$.status'),'pending') NOT IN ('done','ignored')
                    GROUP BY r.id ORDER BY r.number DESC'''):
                pending_rounds.setdefault(row['script_id'], []).append(
                    dict(id=row['id'], number=row['number'], pending=row['pending']))
            approvals = {}
            for row in c.execute('''SELECT d.script_id,d.phase,v.number FROM delivery_confirmations d
                    JOIN versions v ON v.id=d.version_id ORDER BY d.created_at DESC,d.rowid DESC'''):
                approvals.setdefault(row['script_id'], {}).setdefault(row['phase'], row['number'])
            scripts=[s for s in scripts if s['project_id'] not in hidden]
            for script in scripts:
                script.update(self.script_lifecycle(c,script['id']))
                script['review_queue']=self.review_queue(c,script)
                script['pending_rounds'] = pending_rounds.get(script['id'], [])
                script['customer_approval_versions'] = approvals.get(script['id'], {})
        def visible(items):
            return [item for item in items if item.get('project_id') not in hidden]
        skills=visible(skills)
        return dict(projects=projects,inactive_projects=inactive,content_forms=visible(self.content_forms()),creators=visible(creators),scripts=visible(scripts),skills=[s for s in skills if not s['deleted_at']],deleted_skills=[s for s in skills if s['deleted_at']],runs=visible(runs),events=visible(events),cases=visible(self.cases()),style_references=visible(self.style_references()))

    def backup(self, target):
        with self.db() as source, closing(sqlite3.connect(target)) as destination:
            source.backup(destination)
            with destination:
                destination.execute('CREATE TABLE IF NOT EXISTS workspace_backup_info (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL)')
                destination.execute('INSERT OR REPLACE INTO workspace_backup_info VALUES (1, ?)', (now(),))

    def seed(self):
        p = self.create_project('山野之间 · 秋日生活计划', '【示例项目，可另建真实项目】\n产品：便携冷萃茶。\n核心信息：独立包装、冷水可泡、方便携带。\n内容方向：通勤与周末露营的真实使用场景。\n避免：未经证实的功效、绝对化表述和虚构体验。', sample=True)
        a = self.create_creator(p['id'], '林间日记', '小红书', '松弛、自然的日常分享，保留第一人称口吻。')
        b = self.create_creator(p['id'], '阿夏的周末', '抖音', '画面感优先，用具体场景展开。')
        d = self.create_creator(p['id'], '慢慢生活', '小红书', '温柔克制，不用夸张情绪词。')
        s = self.create_script(p['id'], a['id'], '把秋天装进通勤包里', '【开场 · 0–5s】\n周一早上，我决定把通勤路走慢一点。\n\n【场景 · 5–20s】\n出门前往水杯里放一包冷萃茶，加上冷水，放进包里。地铁上的时间，刚好用来读几页书。\n\n【产品 · 20–35s】\n这次试的是山野之间。独立包装，带去办公室也很方便。比起匆匆买一杯，我更喜欢自己准备的这个小仪式。\n\n【结尾 · 35–45s】\n你们上班路上，会给自己留一点什么小期待？')
        self.save_version(s['id'], self.script(s['id'])['versions'][0]['content'].replace('周一早上，我决定把通勤路走慢一点。', '上班路上，也想留一点时间给自己。'), '示例改稿：开场更贴近日常语气', s['current_version_id'])
        self.create_script(p['id'], b['id'], '周末去山里，带上这三样', '【开场】\n这个周末，想去离城市远一点的地方。\n\n【正文】\n一本没读完的书，一把折叠椅，还有我的随行水杯。\n放一包冷萃茶，加水，剩下的交给路上的时间。\n在山里坐一会儿，也是一种充电。\n\n【结尾】\n你的周末出逃清单里，都有什么？')
        self.create_script(p['id'], d['id'], '给忙碌生活留一杯茶的时间', '【开场】\n忙到忘记喝水的时候，我给自己换了一种提醒。\n\n【正文】\n把茶包和水杯一起放在桌上，随手就能准备一杯。\n我喜欢独立包装，抽屉里、包里都可以放几包。\n工作间隙，起身接水，再回来继续。\n\n【结尾】\n好好照顾自己的日常，就从这样的小事开始。')
        for name, body in SAMPLE_SKILLS:
            self.save_skill(None, name, body)
