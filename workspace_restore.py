"""Preview an uploaded workspace, then restore offline on the next service start."""
from contextlib import closing
from pathlib import Path
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading

from domain import Conflict, ValidationError
from workspace_setup import check_workspace_database, database_summary, validate_workspace_file


_CANDIDATE_PARTS = {'candidate.sqlite3','candidate.sqlite3-shm','candidate.sqlite3-wal','candidate.sqlite3-journal'}
_OWNER_PARTS = {'owner.sqlite3','owner.sqlite3-shm','owner.sqlite3-wal','owner.sqlite3-journal'}
_OWNER_ID = 0x47585056


def _preview_layout(folder):
    return (folder.is_dir() and not folder.is_symlink() and not folder.is_junction()
            and all(p.name in _CANDIDATE_PARTS | _OWNER_PARTS and p.is_file() and not p.is_symlink()
                    for p in folder.iterdir()))


def _file_identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _read(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def _record(path, value):
    dest = path.with_suffix('.tmp')
    with dest.open('w', encoding='utf-8') as output:
        json.dump(value, output, ensure_ascii=False)
        output.flush()
        os.fsync(output.fileno())
    os.replace(dest, path)


def _copy_database(source, destination):
    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro', uri=True)) as original, closing(sqlite3.connect(destination)) as copy:
        original.backup(copy)


def _operation(directory, key):
    if not isinstance(key, str) or len(key)!=32 or any(x not in '0123456789abcdef' for x in key):
        raise ValidationError('恢复记录无效。')
    return directory / key


class WorkspaceRestore:
    def __init__(self, database):
        self.database = database
        self.directory = database.parent / 'workspace-restore'
        self.preview = None
        self.legacy_previews = {}
        self.lock = threading.Lock()
        self._clear_abandoned_previews()

    @staticmethod
    def _hold_preview(directory, *, create=False):
        # The database lock is released by the OS even when Windows terminates the process.
        owner = sqlite3.connect(directory/'owner.sqlite3', timeout=0, check_same_thread=False)
        try:
            owner.execute('PRAGMA locking_mode=EXCLUSIVE')
            owner.execute('BEGIN EXCLUSIVE')
            if create:
                owner.execute(f'PRAGMA application_id={_OWNER_ID}')
                owner.commit()
                owner.execute('BEGIN EXCLUSIVE')
            elif owner.execute('PRAGMA application_id').fetchone()[0] != _OWNER_ID:
                raise RuntimeError('目录缺少工作台预览标记。')
        except BaseException:
            owner.close()
            raise
        return owner

    def _clear_abandoned_previews(self):
        root = self.database.parent
        for folder in root.glob('workbench-preview-*'):
            if not re.fullmatch(r'workbench-preview-[a-z0-9_]{8}',folder.name):
                continue
            try:
                if not _preview_layout(folder):
                    continue
                candidate = folder/'candidate.sqlite3'
                if (folder/'owner.sqlite3').exists():
                    self._remove_preview(folder)
                elif candidate.is_file():
                    # A pre-marker directory could be someone's manually saved copy.
                    # Inspect without creating WAL companions; let its owner decide.
                    with closing(sqlite3.connect(candidate.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
                        check_workspace_database(db,check_contents=False)
                    self.legacy_previews[folder.name] = candidate.stat()
            except (OSError, sqlite3.Error, RuntimeError):
                # Another service owns this preview or the file is unavailable for now.
                continue

    def _remove_preview(self, folder, *, legacy=False):
        with closing(self._hold_preview(folder,create=legacy)):
            for name in _CANDIDATE_PARTS:
                (folder/name).unlink(missing_ok=True)
        for name in _OWNER_PARTS:
            (folder/name).unlink(missing_ok=True)
        folder.rmdir()

    def discard_legacy(self, name):
        with self.lock:
            original = self.legacy_previews.get(name)
            if original is None:
                raise Conflict('这份旧预览已清理或不在本次清单中。')
            folder = self.database.parent/name
            candidate = folder/'candidate.sqlite3'
            if (not _preview_layout(folder) or (folder/'owner.sqlite3').exists()
                    or not candidate.is_file() or _file_identity(candidate.stat())!=_file_identity(original)):
                raise Conflict('旧预览目录已变化，请重新启动后核对。')
            self._remove_preview(folder,legacy=True)
            del self.legacy_previews[name]

    def status(self):
        last = _read(self.directory/'last.json')
        with self.lock:
            legacy = [dict(name=name,path=str((self.database.parent/name/'candidate.sqlite3').resolve()),bytes=meta.st_size)
                      for name,meta in self.legacy_previews.items()]
        return dict(migration=_read(self.database.parent/'migration-summary.json'), last=last,
                    legacy_previews=legacy,
                    can_rollback=bool(last.get('id') and (_operation(self.directory,last['id'])/'before.sqlite3').is_file()),
                    failure=_read(self.directory/'failure.json').get('message'))

    def preview_backup(self, stream=None, length=None):
        from core import Store
        with self.lock:
            preview = tempfile.TemporaryDirectory(prefix='workbench-preview-', dir=self.database.parent)
            target = Path(preview.name)/'candidate.sqlite3'
            observer = owner = None
            try:
                owner = self._hold_preview(Path(preview.name),create=True)
                if stream is None:
                    last = _read(self.directory/'last.json')
                    if not last.get('id'):
                        raise ValidationError('尚无可回退的恢复记录。')
                    _copy_database(_operation(self.directory,last['id'])/'before.sqlite3', target)
                else:
                    if length is None or length <= 0:
                        raise ValidationError('请选择完整的 SQLite 工作区备份。')
                    if length > shutil.disk_usage(preview.name).free:
                        raise ValidationError('磁盘空间不足，无法预览这份备份。')
                    with target.open('wb') as output:
                        while length:
                            data = stream.read(min(length,1024*1024))
                            if not data:
                                raise ValidationError('备份上传中断，请重新选择文件。')
                            output.write(data)
                            length -= len(data)
                validate_workspace_file(target)
                # Exercise migrations on the isolated candidate before offering a switch.
                Store(target,seed=False).state()
                summary = database_summary(target,restore_details=True)
                if stream is None:
                    summary.pop('backup_created_at',None)
                observer = sqlite3.connect(self.database.resolve().as_uri()+'?mode=ro',uri=True,check_same_thread=False)
                revision = observer.execute('PRAGMA data_version').fetchone()[0]
                current = database_summary(self.database,restore_details=True)
                current.pop('backup_created_at',None)
            except (RuntimeError, sqlite3.Error, OSError, ValueError) as error:
                if observer: observer.close()
                if owner: owner.close()
                preview.cleanup()
                raise ValidationError('备份无法预览。请确认文件来自“备份全部工作数据”，并检查可用磁盘空间。') from error
            except BaseException:
                if observer: observer.close()
                if owner: owner.close()
                preview.cleanup()
                raise
            self._discard()
            key = secrets.token_hex(16)
            self.preview = key, preview, observer, revision, owner
            return dict(preview_id=key,current=current,backup={k:v for k,v in summary.items() if k!='path'})

    def schedule(self, key):
        with self.lock:
            if not self.preview or self.preview[0]!=key:
                raise Conflict('恢复预览已更新或过期，请重新预览。')
            _,preview,observer,revision,_=self.preview
            if observer.execute('PRAGMA data_version').fetchone()[0]!=revision:
                raise Conflict('预览后工作区又有修改，请重新预览并核对当前数据。')
            self.directory.mkdir(exist_ok=True)
            dest = _operation(self.directory,key)
            if (self.directory/'pending.json').exists():
                raise Conflict('已有待恢复的工作区，请重新启动工作台。')
            dest.mkdir(exist_ok=True)
            _copy_database(Path(preview.name)/'candidate.sqlite3', dest/'candidate.sqlite3')
            _record(self.directory/'pending.json', dict(id=key))
            # Keep the preview handle until server_close; publishing the journal is the final step.

    def apply_pending(self):
        pending = self.directory/'pending.json'
        if not pending.exists():
            return
        key = _read(pending)['id']
        operation = _operation(self.directory,key)
        incoming = operation/'candidate.sqlite3'
        original = operation/'before.sqlite3'
        previous = _read(self.directory/'last.json')
        try:
            validate_workspace_file(incoming)
            summary = database_summary(incoming)
            if not original.exists():
                temp = operation/'saving.sqlite3'
                _copy_database(self.database,temp)
                validate_workspace_file(temp)
                os.replace(temp,original)
            # SQLite's backup transaction publishes all pages together, including WAL data.
            _copy_database(incoming,self.database)
        except (RuntimeError,sqlite3.Error,OSError):
            _record(self.directory/'failure.json',dict(message='恢复未完成。原工作区仍可使用，请检查备份和磁盘空间后重新预览。'))
            pending.unlink()
            return
        _record(self.directory/'last.json',dict(id=key,projects=summary['projects'],scripts=summary['scripts'],versions=summary['versions']))
        (self.directory/'failure.json').unlink(missing_ok=True)
        pending.unlink()
        incoming.unlink(missing_ok=True)
        if previous.get('id') and previous['id']!=key:
            (_operation(self.directory,previous['id'])/'before.sqlite3').unlink(missing_ok=True)

    def _discard(self):
        if self.preview:
            _,temp,observer,_,owner=self.preview
            observer.close()
            owner.close()
            temp.cleanup()
            self.preview = None

    def discard_preview(self, key):
        with self.lock:
            if self.preview and self.preview[0]==key:
                self._discard()

    def close(self):
        with self.lock:
            self._discard()
