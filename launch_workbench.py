"""Desktop launcher for the existing workspace; no dependence on an agent session."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from runtime_recovery import BUILD_ID

ROOT = Path(__file__).resolve().parent
PROFILE = (Path.home() / 'Library/Application Support' if sys.platform == 'darwin'
           else Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.local/share')) / 'Gaoxu/CreatorWorkbench'
DATA = PROFILE / 'workspace'
URL = 'http://127.0.0.1:8859'
LOG = PROFILE / 'logs/workbench-startup.log'
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def runtime_python():
    bundled = ROOT / ('runtime/bin/python3' if sys.platform == 'darwin' else 'runtime/python.exe')
    if bundled.is_file():
        return bundled
    local = ROOT / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if local.is_file():
        return local
    python = Path(sys.executable)
    return python.with_name('python.exe') if python.name.lower() == 'pythonw.exe' else python


def server_runtime():
    python = runtime_python()
    if os.name == 'nt' and python == ROOT / '.venv/Scripts/python.exe':
        # Use CPython's Windows venv handoff directly, keeping the installed
        # interpreter's workspace access and the project's site-packages.
        config = ROOT / '.venv/pyvenv.cfg'
        if config.is_file():
            for line in config.read_text(encoding='utf-8').splitlines():
                key, _, value = line.partition('=')
                if key.strip().lower() == 'home':
                    home = Path(value.strip())
                    installed = home / 'python.exe'
                    if home.is_absolute() and installed.is_file():
                        return installed, dict(os.environ, __PYVENV_LAUNCHER__=str(python))
                    break
    return python, None


def read_state():
    try:
        with OPENER.open(URL + '/api/runtime', timeout=2) as response:
            state = json.load(response)
        return state if isinstance(state, dict) else None
    except (OSError, ValueError):
        return None


def current_workspace(state):
    data_path = state.get('data_path') if isinstance(state, dict) else None
    if not isinstance(data_path, str) or not data_path:
        return False
    try:
        return Path(data_path).resolve() == DATA.resolve()
    except (OSError, ValueError):
        return False


def credential_failure(state):
    feishu = state.get('feishu') if isinstance(state, dict) else None
    cli = feishu.get('cli') if isinstance(feishu, dict) else None
    return os.name == 'nt' and isinstance(cli, dict) and cli.get('error_code') == 'credential_store_unavailable'


def current_build(state):
    runtime = state.get('runtime') or {}
    return isinstance(runtime, dict) and runtime.get('app') == 'creator-workbench' and runtime.get('build_id') == BUILD_ID


def ready():
    state = read_state()
    return current_workspace(state) and current_build(state) and not credential_failure(state)


def occupied():
    try:
        with socket.create_connection(('127.0.0.1', urllib.parse.urlsplit(URL).port), timeout=1):
            return True
    except OSError:
        return False


def recover(state):
    """Ask only this workspace to exit after verifying this launcher can replace it."""
    runtime = state.get('runtime') or {}
    token = state.get('token')
    if (not isinstance(runtime, dict) or runtime.get('app') != 'creator-workbench'
            or runtime.get('recovery_supported') is not True
            or type(runtime.get('pid')) is not int or runtime['pid'] <= 0
            or not isinstance(token, str) or not token):
        raise RuntimeError('当前后台版本不支持安全恢复，已保留运行中的工作台。')
    if not (DATA / 'workbench.sqlite3').is_file():
        raise RuntimeError('找不到原稿件数据库，已保留运行中的工作台。')
    from feishu_cli import CLIRuntime
    from domain import ValidationError
    cli = CLIRuntime(DATA)
    if not cli.binary.is_file():
        raise RuntimeError('飞书连接器文件缺失，无法验证恢复环境，已保留原工作台。')
    try:
        cli._check_storage()
    except (ValidationError, OSError):
        raise RuntimeError('当前启动环境仍无法访问飞书凭证库，已保留原工作台。请从 Windows 桌面双击启动器，勿从受限终端启动。') from None
    request = urllib.request.Request(
        URL + '/api/runtime/recover',
        data=json.dumps({'data_path': str(DATA), 'pid': runtime['pid']}).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'X-Workbench-Token': token},
        method='POST',
    )
    try:
        with OPENER.open(request, timeout=5) as response:
            response.read()
    except (OSError, ValueError):
        raise RuntimeError('工作台暂时无法安全重启，可能有审稿或授权正在进行。原服务未被强制停止，请稍后重试。') from None
    deadline = time.monotonic() + 60
    while occupied():
        if time.monotonic() > deadline:
            raise RuntimeError('原工作台尚未完成退出，未强制停止或启动第二个服务，请稍后重试。')
        time.sleep(0.3)
    print('已安全退出凭证环境异常的后台，正在重新启动。')


def choose_migration_source(candidates):
    print('发现两份有业务记录的旧库。请选择本次迁移的来源；可在设置中核对迁移结果。')
    for number, item in enumerate(candidates, start=1):
        print(f"{number}. {item['path']}\n   {item['projects']} 个项目（含 {item['sample_projects']} 个示例），{item['scripts']} 份稿件，"
              f"{item['global_skills']} 条自建通用 Skill，{item['global_memories']} 条通用经验，修改于 {item['modified']}")
        if item['project_names']:
            print('   项目：'+'、'.join(item['project_names']))
        if item['skill_names']:
            print('   通用 Skill：'+'、'.join(item['skill_names']))
    try:
        while True:
            selected = input('输入 1 或 2 选择旧库，按回车取消：').strip()
            if not selected:
                return None
            if selected in ('1', '2'):
                return int(selected)-1
    except EOFError:
        return None


def launch(open_browser=True, migrate_from=None):
    from workspace_setup import prepare_workspace
    LOG.parent.mkdir(parents=True, exist_ok=True)
    did_recover = False
    show_workspace = False
    # Serialize double-clicks so only one service starts.
    with (LOG.parent / 'launcher.lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0, 2)
            if lock.tell() == 0:
                lock.write(b'0'); lock.flush()
            deadline = time.monotonic() + 65
            while True:
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise RuntimeError('另一个启动器仍在运行，请稍后重试。')
                    time.sleep(0.3)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        state = read_state()
        if migrate_from is not None and DATA.exists():
            raise RuntimeError('当前用户已有工作区。请备份现有资料；启动器不会覆盖或合并已有数据。')
        reuse = current_workspace(state)
        if reuse and not current_build(state):
            raise RuntimeError('同一工作区仍由其他版本的后台使用。请在原工作台设置中安全退出后台，再启动新版。较早的旧版可在保存工作后重启电脑。')
        if reuse and credential_failure(state):
            recover(state)
            did_recover = True
            reuse = False
        if reuse:
            print('工作台已运行，正在打开。')
        else:
            if occupied():
                raise RuntimeError('工作台端口被旧版或其他服务占用。请先完成正在执行的任务并关闭旧版后台，再启动新版。')
            migration = prepare_workspace(DATA, migrate_from or ROOT, migrate_from is not None, choose_migration_source)
            show_workspace = bool(migration) or (DATA / 'workspace-restore' / 'pending.json').is_file()
            if migration:
                print(f"已迁移 {migration['projects']} 个项目、{migration['scripts']} 份稿件、"
                      f"{migration['global_skills']} 条自建通用 Skill、{migration['global_memories']} 条通用经验。来源 {migration['path']}")
            python, environment = server_runtime()
            python_options = ['-E', '-s', '-B'] if sys.platform == 'darwin' else []
            flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == 'nt' else 0
            with LOG.open('ab', buffering=0) as output:
                process = subprocess.Popen(
                    [str(python), *python_options, '-u', str(ROOT / 'server.py'), '--port', str(urllib.parse.urlsplit(URL).port), '--data-dir', str(DATA), '--empty'],
                    cwd=ROOT, env=environment, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                    creationflags=flags, close_fds=True,
                    start_new_session=os.name != 'nt',
                )
            deadline = time.monotonic() + 60
            while not ready():
                if process.poll() is not None:
                    raise RuntimeError(f'工作台启动失败，错误日志：{LOG}')
                if time.monotonic() > deadline:
                    raise RuntimeError(f'工作台启动超过一分钟，请查看日志：{LOG}')
                time.sleep(0.4)
            print(f'工作台已启动：{URL}（后台进程 {process.pid}）')
        if open_browser:
            page_url = URL + ('/#settings' if did_recover or show_workspace else '/#overview')
            if not webbrowser.open(page_url):
                print(f'请在浏览器打开：{page_url}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--no-open', action='store_true')
    parser.add_argument('--migrate-from', type=Path, help='旧版程序目录；仅适用于首次创建工作区')
    args = parser.parse_args()
    try:
        launch(not args.no_open, args.migrate_from)
    except Exception as error:
        print(f'启动未完成：{error}', file=sys.stderr)
        sys.exit(1)
