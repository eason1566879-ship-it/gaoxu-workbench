import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import urllib.error

import launch_workbench as launcher
from domain import ValidationError
from feishu_cli import CLIRuntime


@unittest.skipUnless(os.name == 'nt', 'Windows batch entry points')
class LauncherEntrypointTests(unittest.TestCase):
    def test_all_user_entrypoints_open_current_workspace_and_forward_arguments(self):
        # Execute the real batch files in an isolated directory. The two Python
        # entry points only record dispatch, so this never starts a real server.
        entrypoints = ('Start-Current-Workbench.cmd', 'Start-Workbench.cmd', '启动工作台.cmd')
        with tempfile.TemporaryDirectory(prefix='workbench launch ') as folder:
            root = Path(folder)
            for name in entrypoints:
                (root / name).write_bytes((launcher.ROOT / name).read_bytes())
            recorder = (
                "import json, pathlib, sys\n"
                "pathlib.Path('dispatch.json').write_text(json.dumps({'entry': pathlib.Path(__file__).name, 'args': sys.argv[1:]}), encoding='utf-8')\n"
            )
            for name in ('launch_workbench.py', 'server.py'):
                (root / name).write_text(recorder, encoding='utf-8')
            for entrypoint in entrypoints:
                with self.subTest(entrypoint=entrypoint):
                    recorded = root / 'dispatch.json'
                    recorded.unlink(missing_ok=True)
                    result = subprocess.run(
                        [os.environ.get('COMSPEC', 'cmd.exe'), '/d', '/c', 'call', str(root / entrypoint), '--no-open'],
                        cwd=root, input=b'', stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                    )
                    self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace'))
                    self.assertTrue(recorded.is_file(), result.stdout.decode(errors='replace'))
                    self.assertEqual(json.loads(recorded.read_text(encoding='utf-8')),
                                     {'entry': 'launch_workbench.py', 'args': ['--no-open']})


class LauncherTests(unittest.TestCase):
    def test_build_id_tracks_source_changes_even_if_program_directory_is_reused(self):
        from runtime_recovery import application_build
        for name in ('server.py', 'requirements-lock.txt'):
            (self.root / name).write_text('original', encoding='utf-8')
        initial = application_build(self.root)
        (self.root / 'server.py').write_text('updated', encoding='utf-8')
        self.assertNotEqual(initial, application_build(self.root))

    def test_launch_selects_project_sdk_environment(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(launcher,'ROOT',Path(directory)):
            interpreter=Path(directory)/'.venv'/'Scripts'/'python.exe'
            interpreter.parent.mkdir(parents=True);interpreter.touch()
            self.assertTrue(hasattr(launcher,'runtime_python'))
            self.assertEqual(launcher.runtime_python(),interpreter)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data = self.root / 'data'
        self.data.mkdir()
        from core import Store
        from runtime_recovery import public_runtime
        Store(self.data / 'workbench.sqlite3', seed=False)
        self.state = {
            'data_path': str(self.data), 'token': 'local-test-token',
            'runtime': dict(public_runtime(), pid=1234),
            'feishu': {'cli': {'error_code': ''}},
        }
        self.requests = []
        self.events = []
        self.running = False
        self.patches = [
            patch.object(launcher, 'ROOT', self.root),
            patch.object(launcher, 'DATA', self.data),
            patch.object(launcher, 'LOG', self.root / 'logs/startup.log'),
            patch.object(launcher.OPENER, 'open', side_effect=self.open),
            patch.object(launcher, 'occupied', return_value=False),
            patch.object(launcher.subprocess, 'Popen', side_effect=self.start),
            patch.object(launcher.time, 'sleep'),
            patch('feishu_cli.CLIRuntime._check_storage', side_effect=self.probe),
            patch('feishu_cli.ROOT', self.root),
        ]
        self.mocks = [p.start() for p in self.patches]
        self.binary = CLIRuntime(self.data).binary
        self.binary.parent.mkdir(parents=True)
        self.binary.touch()
        self.addCleanup(self.tmp.cleanup)
        for p in self.patches:
            self.addCleanup(p.stop)

    def open(self, request, timeout=None):
        if isinstance(request, str):
            state = dict(self.state)
            if self.running:
                state['feishu'] = {'cli': {'error_code': ''}}
            return io.BytesIO(json.dumps(state).encode())
        self.requests.append(request)
        self.events.append('recover')
        return io.BytesIO(b'{"ok": true}')

    def probe(self):
        self.events.append('probe')

    def start(self, *args, **kwargs):
        self.events.append('start')
        self.running = True
        return Mock(pid=5678, poll=Mock(return_value=None))

    def storage_failure(self):
        self.state['feishu']['cli']['error_code'] = 'credential_store_unavailable'

    def test_healthy_existing_workspace_is_reused_without_credential_probe(self):
        launcher.launch(open_browser=False)
        self.assertEqual(self.events, [])
        self.assertEqual(self.requests, [])

    @unittest.skipUnless(os.name == 'nt', 'Windows virtual environment redirector')
    def test_source_launch_uses_installed_python_with_the_projects_sdk_environment(self):
        venv = self.root / '.venv'
        redirector = venv / 'Scripts' / 'python.exe'
        redirector.parent.mkdir(parents=True)
        redirector.touch()
        installed = self.root / 'Installed Python' / 'python.exe'
        installed.parent.mkdir()
        installed.touch()
        (venv / 'pyvenv.cfg').write_text(f'home = {installed.parent}\n', encoding='utf-8')
        with patch.object(launcher, 'read_state', side_effect=[None, self.state]):
            launcher.launch(open_browser=False)
        command, options = self.mocks[5].call_args
        self.assertEqual(Path(command[0][0]), installed)
        self.assertEqual(Path(options['env']['__PYVENV_LAUNCHER__']), redirector)

    def test_same_workspace_older_build_is_not_opened_or_killed(self):
        self.mocks[4].return_value = True
        for build in (None, 'previous-build'):
            with self.subTest(build=build), patch.object(launcher.webbrowser, 'open') as browser:
                if build is None:
                    self.state['runtime'].pop('build_id', None)
                else:
                    self.state['runtime']['build_id'] = build
                with self.assertRaisesRegex(RuntimeError, '版本'):
                    launcher.launch()
                self.assertFalse(launcher.ready())
                browser.assert_not_called()
                self.mocks[5].assert_not_called()
                self.assertEqual(self.requests, [])

    def test_storage_failure_probes_then_requests_scoped_recovery_before_start(self):
        self.storage_failure()
        self.mocks[4].side_effect = [True, False, False]
        launcher.launch(open_browser=False)
        self.assertEqual(self.events, ['probe', 'recover', 'start'])
        request = self.requests[0]
        self.assertEqual(request.full_url, launcher.URL + '/api/runtime/recover')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.get_header('X-workbench-token'), self.state['token'])
        self.assertEqual(json.loads(request.data), {'data_path': str(self.data), 'pid': 1234})
        self.assertGreaterEqual(self.mocks[4].call_count, 3)

    def test_local_probe_failure_leaves_existing_service_untouched(self):
        self.storage_failure()
        self.mocks[7].side_effect = ValidationError('credential store denied')
        with self.assertRaisesRegex(RuntimeError, '桌面'):
            launcher.launch(open_browser=False)
        self.assertEqual(self.requests, [])
        self.mocks[5].assert_not_called()

    def test_other_workspace_is_not_stopped_even_with_same_error(self):
        self.storage_failure()
        self.state['data_path'] = str(self.root / 'other-data')
        self.mocks[4].return_value = True
        with self.assertRaisesRegex(RuntimeError, '端口'):
            launcher.launch(open_browser=False)
        self.assertEqual(self.requests, [])
        self.mocks[7].assert_not_called()
        self.mocks[5].assert_not_called()

    def test_missing_runtime_identity_is_not_recovered(self):
        self.storage_failure()
        self.state.pop('runtime')
        with self.assertRaises(RuntimeError):
            launcher.launch(open_browser=False)
        self.assertEqual(self.requests, [])
        self.mocks[5].assert_not_called()

    def test_recovery_rejection_does_not_start_replacement(self):
        self.storage_failure()
        original_open = self.open
        def rejected(request, timeout=None):
            if not isinstance(request, str):
                raise urllib.error.HTTPError(request.full_url, 409, 'Conflict', {}, None)
            return original_open(request, timeout)
        self.mocks[3].side_effect = rejected
        with self.assertRaises(RuntimeError):
            launcher.launch(open_browser=False)
        self.mocks[5].assert_not_called()

    def test_missing_connector_binary_keeps_existing_service_running(self):
        self.storage_failure()
        self.binary.unlink()
        with self.assertRaisesRegex(RuntimeError, '连接器'):
            launcher.launch(open_browser=False)
        self.assertEqual(self.requests, [])
        self.mocks[7].assert_not_called()
        self.mocks[5].assert_not_called()

    def test_recovery_opens_connection_settings(self):
        self.storage_failure()
        with patch.object(launcher.webbrowser, 'open', return_value=True) as browser:
            launcher.launch()
        browser.assert_called_once_with(launcher.URL + '/#settings')


if __name__ == '__main__':
    unittest.main()
