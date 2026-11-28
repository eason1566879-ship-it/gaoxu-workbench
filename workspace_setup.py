"""Prepare the per-user workspace once, while the desktop launcher holds its lock."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
from datetime import datetime
from domain import SAMPLE_SKILLS


def check_workspace_database(conn, *, check_contents, migrating=False):
    core_columns = {
        'projects': {'id', 'name', 'brief'},
        'creators': {'id', 'project_id', 'name'},
        'scripts': {'id', 'project_id', 'creator_id', 'current_version_id', 'title'},
        'versions': {'id', 'script_id', 'number', 'content'},
    }
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    for table, required in core_columns.items():
        columns = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
        if table not in tables or not required <= columns:
            raise RuntimeError('文件缺少稿序工作区所需的表或字段，请选择完整的数据库备份。')
    if not check_contents:
        return
    integrity_check = 'PRAGMA integrity_check(1)' if migrating else 'PRAGMA quick_check(1)'
    if conn.execute(integrity_check).fetchone() != ('ok',):
        raise RuntimeError('稿件数据库完整性检查失败，请恢复可读的备份。')
    reference = conn.execute('PRAGMA foreign_key_check').fetchone()
    if reference:
        table, row, parent, _ = reference
        raise RuntimeError(f'稿件数据库引用不完整（表 {table}，行 {row}，缺少对应的 {parent} 记录）。请保留原文件，选择完整备份。')
    # A valid FK alone does not ensure the current version and creator belong to this manuscript.
    invisible = conn.execute('''SELECT count(*) FROM scripts s
        LEFT JOIN projects p ON p.id=s.project_id
        LEFT JOIN creators a ON a.id=s.creator_id AND a.project_id=s.project_id
        LEFT JOIN versions v ON v.id=s.current_version_id AND v.script_id=s.id
        WHERE p.id IS NULL OR a.id IS NULL OR v.id IS NULL''').fetchone()[0]
    if invisible:
        raise RuntimeError(f'有 {invisible} 份稿件的项目、达人或当前版本引用不完整。请保留原文件，选择完整备份。')


def validate_workspace_file(database, *, check_contents=True):
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
            check_workspace_database(conn, check_contents=check_contents)
    except sqlite3.DatabaseError as error:
        raise RuntimeError('稿件数据库无法读取，请检查文件权限并选择完整备份。') from error


def database_summary(database, *, restore_details=False):
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        conn.execute('BEGIN')
        check_workspace_database(conn, check_contents=False)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        info = {table: conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in ('projects','scripts','versions')}
        project_columns = {r[1] for r in conn.execute('PRAGMA table_info(projects)')}
        info['sample_projects'] = conn.execute('SELECT count(*) FROM projects WHERE sample=1').fetchone()[0] if 'sample' in project_columns else 0
        info['project_names'] = [r[0] for r in conn.execute('SELECT name FROM projects ORDER BY rowid DESC LIMIT 3')]
        has_update = any(r[1]=='updated_at' for r in conn.execute('PRAGMA table_info(scripts)'))
        recent = conn.execute("SELECT title,updated_at FROM scripts ORDER BY updated_at DESC,rowid DESC LIMIT 3" if has_update else "SELECT title,'' FROM scripts ORDER BY rowid DESC LIMIT 3")
        info['recent_scripts'] = [dict(title=title,updated_at=stamp) for title,stamp in recent]
        if restore_details:
            if 'workspace_backup_info' in tables:
                record = conn.execute('SELECT created_at FROM workspace_backup_info WHERE id=1').fetchone()
                if record:
                    info['backup_created_at'] = record[0]
            if {'feedback_rounds','feedback_items','feedback_revisions'} <= tables:
                info['feedback_revision_count'] = conn.execute('SELECT count(*) FROM feedback_revisions').fetchone()[0]
                recent_feedback = conn.execute('''
                    SELECT s.title, r.number, v.created_at, substr(json_extract(v.payload, '$.text'),1,120)
                    FROM feedback_revisions v JOIN feedback_items i ON i.current_revision_id=v.id
                    JOIN feedback_rounds r ON r.id=i.round_id JOIN scripts s ON s.id=r.script_id
                    ORDER BY v.created_at DESC, v.rowid DESC LIMIT 3''')
                info['recent_feedback'] = [dict(title=title,round_number=number,updated_at=stamp,text=text)
                                           for title,number,stamp,text in recent_feedback]
        info['global_memories'] = (conn.execute('SELECT count(*) FROM learned_memories WHERE project_id IS NULL').fetchone()[0]
                                   if 'learned_memories' in tables else 0)
        info['global_skills'], info['skill_names'] = 0, []
        if 'skills' in tables:
            # Seeded demo skills have no origin column in older databases. Count all
            # workspace rules except an untouched first version of each exact demo.
            demo_ids = []
            if info['sample_projects'] and 'skill_versions' in tables:
                for name,body in SAMPLE_SKILLS:
                    row = conn.execute('''SELECT s.id FROM skills s JOIN skill_versions v ON v.id=s.current_version_id
                        WHERE s.project_id IS NULL AND s.name=? AND s.enabled=1 AND v.number=1 AND v.content=?
                        ORDER BY s.rowid LIMIT 1''',(name,body)).fetchone()
                    if row: demo_ids.append(row[0])
            where = 'WHERE project_id IS NULL'
            if demo_ids:
                where += ' AND id NOT IN ('+','.join('?' for _ in demo_ids)+')'
            info['global_skills'] = conn.execute('SELECT count(*) FROM skills '+where,demo_ids).fetchone()[0]
            info['skill_names'] = [r[0] for r in conn.execute('SELECT name FROM skills '+where+' ORDER BY rowid DESC LIMIT 3',demo_ids)]
    newest = max(path.stat().st_mtime for path in (database, Path(str(database)+'-wal')) if path.exists())
    return dict(info, path=str(database.resolve()), modified=datetime.fromtimestamp(newest).isoformat(timespec='seconds'))


def prepare_workspace(target, program_dir, explicit_source=False, choose_source=None):
    database_name = 'workbench.sqlite3'
    target, program_dir = Path(target), Path(program_dir)
    if target.exists():
        if explicit_source:
            raise RuntimeError('当前用户已有工作区。请先在设置中备份；启动器不会覆盖它或合并数据库。')
        if not (target / database_name).is_file():
            raise RuntimeError('当前工作区缺少数据库，请先恢复备份。')
        # The service checks contents before opening for writes. Avoid scanning a large backup twice.
        validate_workspace_file(target / database_name, check_contents=False)
        return

    old_active = program_dir / 'validation/2026-11-04/workflow-e2e'
    old_default = program_dir / 'data'
    candidates = [p for p in (old_active, old_default) if (p / database_name).is_file()]
    chosen_summary = None
    unreadable = []
    if len(candidates) == 2:
        summaries = []
        for directory in candidates:
            path = directory / database_name
            try:
                validate_workspace_file(path)
                summaries.append(database_summary(path))
            except (RuntimeError, sqlite3.Error, OSError):
                unreadable.append(str(path.resolve()))
        occupied = [i for i, info in enumerate(summaries)
                    if info['projects'] or info['scripts'] or info['global_skills'] or info['global_memories']]
        if unreadable and not occupied:
            raise RuntimeError('旧目录含无法读取的数据库，请先核对或恢复备份：'+'；'.join(unreadable))
        if len(occupied) == 2:
            if choose_source is None:
                raise RuntimeError('发现两份有业务记录的旧库，请通过启动器选择迁移来源。')
            index = choose_source(summaries)
            if type(index) is not int or index not in (0,1):
                raise RuntimeError('已取消迁移，稍后可重新选择旧库。')
        else:
            index = occupied[0] if occupied else 0
        chosen_summary = summaries[index]
        source = Path(chosen_summary['path']).parent
    else:
        source = candidates[0] if candidates else (old_active if old_active.is_dir() else old_default)
    database = source / database_name
    if not database.is_file() and (source.exists() or explicit_source):
        raise RuntimeError('旧工作区缺少数据库，请选择完整的旧版程序目录，或恢复原数据库后重试。')

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='workspace-init-', dir=target.parent) as temp:
        stage = Path(temp) / 'workspace'
        stage.mkdir()
        if database.is_file():
            validate_workspace_file(database, check_contents=False)
            with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as original, closing(sqlite3.connect(stage / database_name)) as copy:
                original.backup(copy)
                check_workspace_database(copy, check_contents=True, migrating=True)
            chosen_summary = database_summary(stage / database_name)
            chosen_summary.update(path=str(database.resolve()))
            if unreadable:
                chosen_summary['unreadable'] = unreadable
            (stage / 'migration-summary.json').write_text(json.dumps(chosen_summary, ensure_ascii=False), encoding='utf-8')
            for name in ('settings.json', 'feishu.json', 'feishu-api.json', 'feishu-connection.json'):
                path = source / name
                if name == 'settings.json' and not path.is_file():
                    path = old_default / name
                if path.is_file():
                    if name != 'settings.json':
                        json.loads(path.read_text(encoding='utf-8'))
                    shutil.copyfile(path, stage / name)
            from agent import Settings
            Settings(stage / 'settings.json').public()
            cli = source / 'feishu-cli'
            if cli.is_dir():
                shutil.copytree(cli, stage / 'feishu-cli', ignore=shutil.ignore_patterns('logs', 'storage-check', 'connection-*.png'))
        from core import Store
        Store(stage / database_name, seed=False)
        stage.rename(target)
    return chosen_summary
