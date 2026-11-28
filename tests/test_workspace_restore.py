import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import shutil
import urllib.error
import urllib.request

from core import Store
from server import make_server


class WorkspaceRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.directory = root / 'current'
        self.database = self.directory / 'workbench.sqlite3'
        Store(self.database,seed=False).create_project('Original')
        other = Store(root/'other'/'db.sqlite3',seed=False)
        other.create_project('Recovered')
        exported = root/'export.sqlite3'
        other.backup(exported)
        self.upload = exported.read_bytes()
        self.start()
        self.addCleanup(self.close)

    def start(self):
        self.app = make_server(0,self.directory,seed=False)
        self.thread = threading.Thread(target=self.app.serve_forever)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.app.server_port}'

    def close(self):
        self.app.shutdown()
        self.thread.join(5)
        self.app.server_close()
        self.app.agent.pool.shutdown(wait=True)

    def request(self, action, data=None, token=True):
        headers = {'X-Workbench-Token':self.app.token if token else ''}
        if isinstance(data,dict):
            headers['Content-Type']='application/json'
            data=json.dumps(data).encode()
        elif data:
            headers['Content-Type']='application/octet-stream'
        request=urllib.request.Request(self.url+'/api/workspace/'+action,data=data,headers=headers)
        try:
            with urllib.request.urlopen(request,timeout=6) as response:
                return response.status,json.load(response)
        except urllib.error.HTTPError as error:
            return error.code,json.load(error)

    def commit_and_restart(self,key):
        status,result=self.request('restore',{'preview_id':key})
        self.assertEqual((status,result),(200,{'stopping':True}))
        self.thread.join(4)
        self.assertFalse(self.thread.is_alive())
        self.close()
        self.start()

    def test_preview_restore_and_rollback_through_http(self):
        self.assertEqual(self.request('preview',self.upload,token=False)[0],403)
        status,preview=self.request('preview',self.upload)
        self.assertEqual((status,preview['backup']['projects']),(200,1))
        self.assertEqual(self.app.store.state()['projects'][0]['name'],'Original')
        self.app.store.create_project('Saved after preview')
        self.assertEqual(self.request('restore',{'preview_id':preview['preview_id']})[0],409)
        self.commit_and_restart(self.request('preview',self.upload)[1]['preview_id'])
        self.assertEqual(self.app.store.state()['projects'][0]['name'],'Recovered')
        self.assertTrue(self.request('status')[1]['can_rollback'])
        self.commit_and_restart(self.request('preview-rollback',{})[1]['preview_id'])
        self.assertEqual({p['name'] for p in self.app.store.state()['projects']},{'Original','Saved after preview'})

    def test_damaged_backup_and_interrupted_restore_keep_current_data(self):
        self.assertEqual(self.request('preview',b'invalid')[0],400)
        _,preview=self.request('preview',self.upload)
        # Simulate damage between stopping the service and the next startup.
        self.app.workspace_restore.schedule(preview['preview_id'])
        staged=self.directory/'workspace-restore'/preview['preview_id']/'candidate.sqlite3'
        staged.write_bytes(b'incomplete')
        self.close()
        self.start()
        self.assertEqual(self.app.store.state()['projects'][0]['name'],'Original')
        self.assertTrue(self.request('status')[1]['failure'])

    def test_preview_identifies_equal_counts_and_only_owner_cancels(self):
        first=self.request('preview',self.upload)[1]
        second=self.request('preview',self.upload)[1]
        self.assertEqual(second['current']['project_names'],['Original'])
        self.assertEqual(second['backup']['project_names'],['Recovered'])
        self.assertEqual(self.request('discard-preview',{'preview_id':first['preview_id']})[0],200)
        self.assertEqual(len(list(self.directory.glob('workbench-preview-*/candidate.sqlite3'))),1)
        self.assertEqual(self.app.workspace_restore.preview[0],second['preview_id'])
        self.assertEqual(self.request('discard-preview',{'preview_id':second['preview_id']})[0],200)
        self.assertFalse(list(self.directory.glob('workbench-preview-*')))
        self.assertEqual(self.request('restore',{'preview_id':second['preview_id']})[0],409)

    def test_preview_distinguishes_same_manuscript_after_feedback_edit(self):
        store = self.app.store
        project = store.state()['projects'][0]
        author = store.create_creator(project['id'], '作者')
        script = store.create_script(project['id'], author['id'], '相同稿名', '正文')
        rnd = store.new_round(script['id'], 'script')
        item = store.add_feedback(rnd['id'], dict(text='按原版交付'))
        file = self.directory.parent/'prior.sqlite3'
        store.backup(file)
        store.edit_feedback(item['id'], item['revision_id'], dict(text='暂停交付，价格待更正'))
        status, view = self.request('preview', file.read_bytes())
        self.assertEqual(status, 200)
        self.assertTrue(view['backup']['backup_created_at'])
        self.assertEqual(view['current']['recent_feedback'][0]['text'], '暂停交付，价格待更正')
        self.assertEqual(view['backup']['recent_feedback'][0]['text'], '按原版交付')
        self.assertEqual(view['backup']['feedback_revision_count'], 1)
        self.assertEqual(view['current']['feedback_revision_count'], 2)

    def test_sweep_only_recovers_abandoned_generated_preview(self):
        from contextlib import closing
        import subprocess
        import sys
        from workspace_restore import WorkspaceRestore
        view = self.request('preview', self.upload)[1]
        abandoned = Path(tempfile.mkdtemp(prefix='workbench-preview-', dir=self.directory))
        with closing(WorkspaceRestore._hold_preview(abandoned,create=True)):
            (abandoned/'candidate.sqlite3').write_bytes(self.upload)
        temp = Path(tempfile.mkdtemp(prefix='workbench-preview-', dir=self.directory))
        (temp/'candidate.sqlite3').write_bytes(self.upload)
        untouched = self.directory/'workbench-preview-personal'
        untouched.mkdir()
        (untouched/'candidate.sqlite3').write_bytes(self.upload)
        unrelated = Path(tempfile.mkdtemp(prefix='workbench-preview-', dir=self.directory))
        (unrelated/'notes.txt').write_text('keep')
        other_process = 'from pathlib import Path; from workspace_restore import WorkspaceRestore; import sys; WorkspaceRestore(Path(sys.argv[1])).close()'
        subprocess.run([sys.executable,'-B','-c',other_process,str(self.database)],check=True,timeout=15)
        self.assertFalse(abandoned.exists())
        another = WorkspaceRestore(self.database)
        self.assertTrue(temp.exists())
        self.assertIn(temp.name,{item['name'] for item in another.status()['legacy_previews']})
        another.discard_legacy(temp.name)
        another.close()
        self.assertFalse(temp.exists())
        self.assertTrue((untouched/'candidate.sqlite3').is_file())
        self.assertTrue((unrelated/'notes.txt').is_file())
        self.assertEqual(self.app.workspace_restore.preview[0],view['preview_id'])
        self.app.workspace_restore.schedule(view['preview_id'])

    def test_safe_stop_and_restore_wait_for_complete_backup_stream(self):
        preview=self.request('preview',self.upload)[1]
        started,release=threading.Event(),threading.Event()
        original_copy=shutil.copyfileobj
        def delayed_copy(source,destination,length):
            started.set()
            if release.wait(6): original_copy(source,destination,length)
        with patch('server.shutil.copyfileobj',side_effect=delayed_copy):
            with urllib.request.urlopen(self.url+'/api/export',timeout=10) as response:
                try:
                    self.assertTrue(started.wait(3))
                    for action,data in [('stop',{}),('restore',{'preview_id':preview['preview_id']})]:
                        status,message=self.request(action,data)
                        self.assertEqual(status,409)
                        self.assertIn('备份正在下载',message['error'])
                finally:
                    release.set()
                exported=response.read()
                self.assertEqual(len(exported),int(response.headers['Content-Length']))
        target=self.directory.parent/'downloaded.sqlite3'
        target.write_bytes(exported)
        self.assertEqual(Store(target,seed=False).state()['projects'][0]['name'],'Original')

    def test_safe_stop_refuses_active_requests_then_exits(self):
        with self.app.recovery_lock:
            self.app.active_posts=1
        self.assertEqual(self.request('stop',{})[0],409)
        with self.app.recovery_lock:
            self.app.active_posts=0
        self.assertEqual(self.request('stop',{},token=False)[0],403)
        self.assertEqual(self.request('stop',{})[0],200)
        self.thread.join(4)
        self.assertFalse(self.thread.is_alive())

    def test_stop_refuses_queued_review(self):
        store=self.app.store
        project=store.state()['projects'][0]
        creator=store.create_creator(project['id'],'作者')
        script=store.create_script(project['id'],creator['id'],'待审稿','正文')
        store.create_run(script['id'],'review','fixture')
        status,result=self.request('stop',{})
        self.assertEqual(status,400)
        self.assertIn('任务',result['error'])
        self.assertTrue(self.thread.is_alive())
