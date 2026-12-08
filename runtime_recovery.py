"""Controlled handoff from a faulty local server to the desktop launcher."""
import os
import hashlib
import sys
from pathlib import Path

from domain import ValidationError


def application_build(root):
    """Identify the application code and locked dependencies, independent of installation path."""
    files = [p for p in root.glob('*.py') if p.name not in ('build_release.py', 'build_macos.py')]
    files += [p for p in (root / 'static').glob('*') if p.suffix in ('.js', '.css', '.html', '.svg')]
    files.append(root / 'requirements-lock.txt')
    fingerprint = hashlib.sha256(sys.version.encode())
    for path in sorted(files):
        fingerprint.update(path.relative_to(root).as_posix().encode() + b'\0')
        fingerprint.update(hashlib.sha256(path.read_bytes()).digest())
    return fingerprint.hexdigest()


# Capture at process start: replacing files on disk does not upgrade a running server.
BUILD_ID = application_build(Path(__file__).resolve().parent)


def public_runtime():
    return dict(app='creator-workbench', pid=os.getpid(), build_id=BUILD_ID, platform=sys.platform,
                recovery_supported=True, ai_engine='openai-agents')


def prepare_recovery(server, data):
    if data.get('pid') != os.getpid() or Path(data.get('data_path', '')).resolve() != server.store.path.parent.resolve():
        raise ValidationError('工作台实例已变化，请重新运行启动器。')
    cli = server.feishu.cli
    if cli.public().get('error_code') != 'credential_store_unavailable':
        raise ValidationError('当前工作台没有凭证存储故障，无需恢复。')
    require_idle(server)
    server.recovering = True
    return dict(recovering=True)


def require_idle(server):
    if server.feishu.cli.public().get('busy'):
        raise ValidationError('飞书连接正在进行，请完成或暂停连接后重试。')
    with server.store.db() as db:
        for table in ('runs', 'learning_jobs'):
            if db.execute(f"SELECT 1 FROM {table} WHERE status IN ('queued','running') LIMIT 1").fetchone():
                raise ValidationError('仍有审稿或经验整理任务，请等待完成后再操作。')


def finish_recovery(server):
    # Complete in-flight worker cleanup before serve_forever returns: main()
    # may also close the socket as soon as that loop exits.
    server.agent.pool.shutdown(wait=True)
    server.shutdown()
    # The launcher waits for the port to close before starting another writer.
    server.server_close()
