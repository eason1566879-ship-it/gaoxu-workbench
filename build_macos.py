"""Create and verify an offline macOS installer on a native macOS builder."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request

from build_release import ROOT, application_files
from feishu_cli import VERSION as FEISHU_VERSION


BUNDLE = '稿序.app'
BUNDLE_ID = 'com.gaoxu.creatorworkbench'
MACOS_MIN = '15.0'
PYTHON_RELEASE = '20261201'
PYTHON_VERSION = '3.12.16'
PYTHON_HASHES = {
    'arm64': '36a3944fac60849b70a557f7b3ae6bbe71ffd8776a903b836e9517067de83f65',
    'x86_64': '67787e702e1deee0e5b718668371b122ae3df669298890c47a5a1b03874b1607',
}
FEISHU_HASHES = {
    'arm64': 'f24f4106d1b0b1a4ee9a24ec0953dee6e518476bbe3d9758f78a732477525b21',
    'x86_64': '31f900409082728761346a94b7b81038c78b302883b69c36b849b23d843d7de1',
}
FEISHU_LICENSE_HASH = 'c969fc7e3af68e6bf40b0d8dd9c3dcc377eb685a2139535b203b39fdcad739ee'

LAUNCHER = """#!/bin/sh
set -eu
resources="$(cd "$(dirname "$0")" && pwd -P)"
python="$resources/runtime/bin/python3"
export SSL_CERT_FILE="${SSL_CERT_FILE:-$resources/runtime/lib/python3.12/site-packages/certifi/cacert.pem}"
if [ "$#" -gt 0 ]; then
    exec "$python" -E -s -B "$resources/launch_workbench.py" "$@"
fi
if message=$("$python" -E -s -B "$resources/launch_workbench.py" 2>&1); then
    exit 0
fi
/usr/bin/osascript - "$message" <<'APPLESCRIPT'
on run argv
    display alert "稿序启动未完成" message (item 1 of argv)
end run
APPLESCRIPT
exit 1
"""

LAUNCHER_MAIN = r"""
#include <mach-o/dyld.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    char executable[PATH_MAX], script[PATH_MAX];
    uint32_t size = sizeof executable;
    if (_NSGetExecutablePath(executable, &size) != 0) return 1;
    char *filename = strrchr(executable, '/');
    if (!filename) return 1;
    *filename = '\0';
    int length = snprintf(script, sizeof script, "%s/../Resources/launch-macos.sh", executable);
    if (length < 0 || (size_t)length >= sizeof script) return 1;
    char **args = calloc((size_t)argc + 2, sizeof *args);
    if (!args) return 1;
    args[0] = "/bin/sh";
    args[1] = script;
    for (int i = 1; i < argc; i++) args[i + 1] = argv[i];
    execv(args[0], args);
    return 1;
}
"""

SMOKE = """
import http.client
import json
from pathlib import Path
import ssl
import sys
import tempfile
import threading

import agents
from PIL import Image, ImageDraw, ImageFont
import pypdfium2
from tesserocr import PyTessBaseAPI

resources = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(resources))
from server import make_server

with PyTessBaseAPI(path=str(resources / '.runtime/brief-ocr'), lang='chi_sim+eng') as engine:
    image = Image.new('RGB', (800, 160), 'white')
    ImageDraw.Draw(image).text((25, 25), 'WorkBench', fill='black', font=ImageFont.load_default(size=55))
    engine.SetImage(image)
    assert 'workbench' in engine.GetUTF8Text().lower()
with tempfile.TemporaryDirectory(prefix='gaoxu-smoke-') as folder:
    fixture = Path(folder) / 'workspace'
    server = make_server(0, fixture, seed=False)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    http = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
    try:
        for path in ('/', '/static/app.js', '/api/state'):
            http.request('GET', path)
            reply = http.getresponse()
            assert reply.status == 200, (path, reply.status)
            body = reply.read()
        assert json.loads(body)['scripts'] == []
        assert (fixture / 'workbench.sqlite3').is_file()
    finally:
        http.close()
        server.shutdown()
        thread.join()
        server.server_close()
        server.agent.pool.shutdown(wait=True)
print('Bundled Python, SQLite, workbench HTTP and PDF OCR verified.')
"""


def download(url, destination, digest):
    request = urllib.request.Request(url, headers={'User-Agent': 'Gaoxu-Workbench-release-builder'})
    with urllib.request.urlopen(request, timeout=90) as response, destination.open('wb') as output:
        shutil.copyfileobj(response, output)
    with destination.open('rb') as source:
        if hashlib.file_digest(source, 'sha256').hexdigest() != digest:
            raise RuntimeError(f'下载文件校验失败：{destination.name}')


def copy_application(resources):
    for name, original, digest in application_files():
        content = original.read_bytes()
        if digest and hashlib.sha256(content).digest() != digest:
            raise RuntimeError(f'发布文件校验失败：{name}')
        destination = resources / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def bundle_runtime(resources, work, arch):
    target = 'aarch64' if arch == 'arm64' else arch
    name = f'cpython-{PYTHON_VERSION}+{PYTHON_RELEASE}-{target}-apple-darwin-install_only_stripped.tar.gz'
    archive = work / name
    url = f'https://github.com/astral-sh/python-build-standalone/releases/download/{PYTHON_RELEASE}/'
    download(url + urllib.parse.quote(name), archive, PYTHON_HASHES[arch])
    with tarfile.open(archive) as source:
        source.extractall(work, filter='data')
    runtime = resources / 'runtime'
    (work / 'python').rename(runtime)
    python = runtime / 'bin/python3'
    lock = work / 'macos-lock.txt'
    requirements = (ROOT / 'requirements-lock.txt').read_text(encoding='utf-8').splitlines()
    lock.write_text('\n'.join(line for line in requirements if not line.startswith('pywin32=='))+'\n', encoding='utf-8')
    install = [str(python), '-E', '-s', '-m', 'pip', '--disable-pip-version-check', 'install',
               '--only-binary=:all:', '--no-compile', '-r', str(lock)]
    environment = os.environ.copy()
    if arch == 'x86_64':
        # The locked cryptography release has no Intel Mac wheel. Build it
        # against static OpenSSL so installed apps remain independent of brew.
        openssl = subprocess.check_output(['brew', '--prefix', 'openssl@3'], text=True).strip()
        if not (Path(openssl) / 'lib/libcrypto.a').is_file():
            raise RuntimeError('Intel 构建需要 Homebrew 的 openssl@3 静态库。')
        environment.update(OPENSSL_DIR=openssl, OPENSSL_STATIC='1', MACOSX_DEPLOYMENT_TARGET=MACOS_MIN)
        install += ['--no-binary=cryptography']
    subprocess.run(install, env=environment, check=True)
    subprocess.run([str(python), '-E', '-s', '-m', 'pip', 'check'], check=True)


def bundle_feishu(resources, work, arch):
    target = 'arm64' if arch == 'arm64' else 'amd64'
    name = f'lark-cli-{FEISHU_VERSION}-darwin-{target}.tar.gz'
    archive = work / name
    release = f'https://github.com/larksuite/cli/releases/download/v{FEISHU_VERSION}/'
    download(release + name, archive, FEISHU_HASHES[arch])
    package = resources / '.runtime/feishu-cli/node_modules/@larksuite/cli'
    binary = package / 'bin/lark-cli'
    binary.parent.mkdir(parents=True)
    with tarfile.open(archive) as source:
        entry = source.getmember('lark-cli')
        if not entry.isfile():
            raise RuntimeError('飞书连接器归档缺少可执行文件。')
        with source.extractfile(entry) as input_file, binary.open('wb') as output:
            shutil.copyfileobj(input_file, output)
    binary.chmod(0o755)
    download(f'https://raw.githubusercontent.com/larksuite/cli/v{FEISHU_VERSION}/LICENSE',
             package / 'LICENSE', FEISHU_LICENSE_HASH)


def smoke_test(app):
    resources = app / 'Contents/Resources'
    subprocess.run([str(app / 'Contents/MacOS/Gaoxu'), '--help'], check=True, timeout=15)
    connector = resources / '.runtime/feishu-cli/node_modules/@larksuite/cli/bin/lark-cli'
    subprocess.run([str(connector), '--version'], check=True, timeout=30)
    python = resources / 'runtime/bin/python3'
    subprocess.run([str(python), '-E', '-s', '-B', '-c', SMOKE, str(resources)], check=True, timeout=60)


def build(version, output):
    arch = platform.machine()
    if sys.platform != 'darwin' or arch not in PYTHON_HASHES or int(platform.mac_ver()[0].split('.')[0]) < 15:
        raise RuntimeError('请在 macOS 15 或更新版本上使用目标架构的原生 Python 构建。')
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){2}', version):
        raise ValueError('版本号应为三段整数。')
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    package = output / f'Gaoxu-Workbench-{version}-macOS-{arch}.pkg'
    with tempfile.TemporaryDirectory(prefix='gaoxu-package-') as folder:
        work = Path(folder)
        app = work / BUNDLE
        resources = app / 'Contents/Resources'
        copy_application(resources)
        bundle_runtime(resources, work, arch)
        bundle_feishu(resources, work, arch)
        executable = app / 'Contents/MacOS/Gaoxu'
        executable.parent.mkdir()
        (resources / 'launch-macos.sh').write_text(LAUNCHER, encoding='utf-8', newline='\n')
        subprocess.run(['/usr/bin/clang', '-arch', arch, f'-mmacosx-version-min={MACOS_MIN}',
                        '-x', 'c', '-O2', '-o', str(executable), '-'],
                       input=LAUNCHER_MAIN, text=True, check=True)
        with (app / 'Contents/Info.plist').open('wb') as plist:
            plistlib.dump(dict(CFBundleExecutable=executable.name, CFBundleIdentifier=BUNDLE_ID,
                CFBundleName='稿序', CFBundleDisplayName='稿序', CFBundlePackageType='APPL',
                CFBundleShortVersionString=version, CFBundleVersion=version, LSMinimumSystemVersion=MACOS_MIN,
                LSArchitecturePriority=[arch], LSUIElement=True), plist)
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(app)], check=True)
        subprocess.run(['/usr/bin/codesign', '--verify', '--strict', str(app)], check=True)
        smoke_test(app)
        built = work / package.name
        subprocess.run(['/usr/bin/productbuild', '--component', str(app), '/Applications', str(built)], check=True)
        shutil.copyfile(built, package)
    return package


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', default='3.0.1')
    parser.add_argument('--output', type=Path, default=ROOT/'dist')
    parser.add_argument('--verify-app', type=Path, help='Smoke-test an installed app bundle.')
    args = parser.parse_args()
    if args.verify_app:
        smoke_test(args.verify_app.resolve())
    else:
        print(build(args.version, args.output))
