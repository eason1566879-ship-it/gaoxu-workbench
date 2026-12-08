"""Build the Windows x64 offline ZIP from the tested CPython and locked wheels."""
import argparse
import base64
import hashlib
from importlib import metadata
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / 'dist/Gaoxu-Workbench-Windows-x64.zip'
APP_MODULES = '''
agent annotation_drafts case_sheets content content_forms content_store core delivery delivery_routes document_images feishu_annotations feishu_suggestions
feishu_revision_diff feishu_revision_service sheet_manuscript feishu_sheet_writeback feishu_sheet_output
domain explicit_memory feedback_ai feishu feishu_api feishu_cli feishu_comment_locations feishu_comment_writeback feishu_images feishu_scripts feishu_sheet_layout feishu_native_styles sheet_layout
intake_previews launch_workbench learning_ai learning_history learning_memory macos_keychain manuscript_fields manuscript_revision media model_controls
project_brief review_context review_handoff review_hard_rules review_judgment review_memory review_output review_rule_results review_routes review_sources review_verdicts review_workflow run_control runtime_recovery script_intake
script_lifecycle script_purge sdk_runtime sdk_sessions server style_references workspace_setup workspace_restore xlsx_display
'''.split()
CPYTHON_BINARIES = '''
python.exe python312.dll python3.dll vcruntime140.dll vcruntime140_1.dll LICENSE.txt
'''.split()
EXTENSIONS = '''
_asyncio.pyd _bz2.pyd _ctypes.pyd _decimal.pyd _elementtree.pyd _hashlib.pyd _lzma.pyd
_multiprocessing.pyd _overlapped.pyd _queue.pyd _socket.pyd _sqlite3.pyd _ssl.pyd _uuid.pyd
_wmi.pyd _zoneinfo.pyd pyexpat.pyd select.pyd unicodedata.pyd winsound.pyd
libcrypto-3.dll libffi-8.dll libssl-3.dll sqlite3.dll zlib1.dll
'''.split()


def application_files():
    for name in APP_MODULES:
        yield name + '.py', ROOT / (name + '.py'), None
    for name in ('使用说明.txt', '卡审案例导入模板.csv', 'requirements-lock.txt', 'static/index.html'):
        yield name, ROOT / name, None
    index = (ROOT / 'static/index.html').read_text(encoding='utf-8')
    for name in sorted(set(re.findall(r'(?:src|href)="/(static/[\w-]+\.(?:css|js|svg))"', index))):
        yield name, ROOT / name, None
    # tesseract-ocr/tessdata_fast, revision 87416418657359cb625c412a48b6e1d6d41c29bd
    for filename, digest in {
        'chi_sim.traineddata': 'a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730',
        'eng.traineddata': '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2',
        'LICENSE': 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30',
    }.items():
        name = '.runtime/brief-ocr/' + filename
        yield name, ROOT / name, bytes.fromhex(digest)


def release_files():
    yield from application_files()
    for name in ('Start-Current-Workbench.cmd', 'Start-Workbench.cmd', '启动工作台.cmd', 'desktop-launcher.bat'):
        yield name, ROOT / name, None
    cli = '.runtime/feishu-cli/node_modules/@larksuite/cli/'
    yield cli + 'LICENSE', ROOT / cli / 'LICENSE', None
    expected = bytes.fromhex('1b9babbff017bb5d4c9974f9ad547707aed61005196134b41e1e15764b213d74')
    yield cli + 'bin/lark-cli.exe', ROOT / cli / 'bin/lark-cli.exe', expected

    python = Path(sys.base_prefix)
    for name in CPYTHON_BINARIES + ['DLLs/' + f for f in EXTENSIONS]:
        yield 'runtime/' + name, python / name, None
    lib = python / 'Lib'
    for name in sorted(sys.stdlib_module_names - {'ensurepip','idlelib','turtledemo','tkinter','test'}):
        module = lib / (name + '.py')
        if module.is_file():
            yield 'runtime/Lib/' + module.name, module, None
        folder = lib / name
        if folder.is_dir() and (folder / '__init__.py').is_file():
            for item in sorted(folder.rglob('*.py')):
                if 'test' not in item.relative_to(folder).parts and 'tests' not in item.relative_to(folder).parts:
                    yield 'runtime/Lib/' + item.relative_to(lib).as_posix(), item, None

    site = ROOT / '.venv/Lib/site-packages'
    normalize = lambda value: re.sub(r'[-_.]+', '-', value).lower()
    installed = {normalize(d.metadata['Name']): d for d in metadata.distributions(path=[str(site)])}
    for line in (ROOT / 'requirements-lock.txt').read_text().splitlines():
        name, version = line.split('==')
        dist = installed[normalize(name)]
        if dist.version != version or not dist.files:
            raise ValueError('锁定依赖未安装：' + line)
        for item in dist.files:
            if '..' in item.parts or item.is_absolute() or item.suffix == '.pyc' or item.name == 'direct_url.json':
                continue
            if not item.hash and item.name != 'RECORD':
                raise ValueError('依赖文件缺少校验：' + str(item))
            checksum = base64.urlsafe_b64decode(item.hash.value + '===') if item.hash else None
            if item.hash and item.hash.mode != 'sha256':
                raise ValueError('依赖文件校验格式不支持：' + str(item))
            yield 'runtime/Lib/site-packages/' + item.as_posix(), site / item, checksum


def build(output=OUTPUT):
    if sys.platform != 'win32' or struct.calcsize('P') != 8 or sys.version_info[:3] != (3, 12, 8):
        raise RuntimeError('构建需使用与发布环境相同的 Windows x64 CPython 3.12.8。')
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        temp = Path(folder) / 'release.zip'
        with zipfile.ZipFile(temp, 'w') as archive:
            def add(name, data):
                info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                info.create_system = 0
                archive.writestr(info, data, zipfile.ZIP_DEFLATED, compresslevel=6)
            for name, file, checksum in sorted(release_files()):
                data = file.read_bytes()
                if checksum and hashlib.sha256(data).digest() != checksum:
                    raise ValueError('发布文件校验失败：' + name)
                add(name, data)
            add('runtime/python312._pth', b'..\nLib\nDLLs\nLib/site-packages\nimport site\n')
        temp.replace(output)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--iscc', type=Path, help='Also build the Windows installer with Inno Setup 6 (ISCC.exe).')
    args = parser.parse_args()
    archive = build(args.output)
    print(archive)
    if args.iscc:
        # Compile exclusively from the allowlisted ZIP, never from a live workbench.
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(archive) as payload:
                payload.extractall(folder)
            subprocess.run([str(args.iscc.resolve()), '/Qp', '/DPayloadDir=' + folder,
                            '/O' + str(archive.parent), str(ROOT / 'windows-installer.iss')], check=True)
