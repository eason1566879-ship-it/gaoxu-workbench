import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
import base64
import io
import zipfile
import sqlite3
from contextlib import closing
from unittest.mock import Mock, patch
from pathlib import Path

from server import make_server


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.http = make_server(0, Path(self.tmp.name), seed=False)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.http.server_port}'

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.http.agent.pool.shutdown(wait=True)
        self.thread.join()
        self.tmp.cleanup()

    def request(self, path, data=None, headers=None):
        if isinstance(data,dict):
            data={'expected_model_revision':self.http.settings.public()['model_revision'],**data}
        request = urllib.request.Request(self.base+path, json.dumps(data).encode() if data is not None else None,
                                         headers or {})
        with urllib.request.urlopen(request) as response:
            return json.loads(response.read())

    def test_short_attachment_stream_is_not_registered_before_complete_retry(self):
        from server import Handler
        store = self.http.store
        project = store.create_project('客户')
        author = store.create_creator(project['id'], '作者')
        manuscript = store.create_script(project['id'], author['id'], '待审稿件', '正文')
        feedback = store.new_round(manuscript['id'], 'script')
        original = '请核对片尾价格。'.encode() * 100
        handler = object.__new__(Handler)
        handler.server = self.http
        handler.path = '/api/feedback/evidence?round=' + feedback['id']
        handler.headers = {'Content-Length': str(len(original)), 'X-File-Name': 'note.txt'}
        handler.rfile = io.BytesIO(original[:40])
        handler.send = Mock()
        handler._post()
        handler.send.assert_called_once_with({'error':'内容未接收完整，本次未保存，请重新提交原内容。'},400)
        with store.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM feedback_evidence').fetchone()[0], 0)
        handler.rfile = Mock()
        handler.rfile.read.side_effect = [original[:40], original[40:]]
        handler._post()
        attachment = handler.send.call_args.args[0]['id']
        self.assertEqual(store.evidence(attachment)[1], original)
        handler.rfile = io.BytesIO(original)
        handler._post()
        self.assertTrue(handler.send.call_args.args[0]['already_saved'])
        store.add_feedback(feedback['id'], dict(text='检查片尾', evidence_id=attachment))
        with store.db() as db:
            revision = db.execute('SELECT revision FROM feedback_rounds WHERE id=?', (feedback['id'],)).fetchone()[0]
        self.assertEqual(store.seal_round(feedback['id'], revision)['status'], 'ready')

    def test_large_word_brief_round_trip_and_text_only_replacement(self):
        from project_brief import review_brief
        raw = tempfile.TemporaryFile()
        self.addCleanup(raw.close)
        with zipfile.ZipFile(raw, 'w') as archive:
            archive.writestr('word/document.xml', '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
                <w:body><w:p><w:r><w:t>客户要求</w:t></w:r></w:p>
                <w:tbl><w:tr><w:tc><w:p><w:r><w:t>使用生活场景</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>''')
            with archive.open('word/media/large.bin', 'w') as asset:
                block = bytes(1_000_000)
                for _ in range(51):
                    asset.write(block)
        size = raw.tell()
        metadata = json.dumps(dict(name='中文项目', brief='补充文字', brief_file_name='中文客户.docx',
                                   request_id='large-word')).encode()
        def body():
            yield metadata
            raw.seek(0)
            while chunk := raw.read(256 * 1024):
                yield chunk
        req = urllib.request.Request(self.base+'/api/projects', data=body(), headers={
            'Content-Type':'application/octet-stream','Content-Length':str(len(metadata) + size),
            'X-Workbench-Metadata-Length':str(len(metadata)), 'X-Workbench-Token':self.http.token})
        with urllib.request.urlopen(req) as response:
            project = json.load(response)
        project_id, doc_id = project['id'], project['brief_file_id']
        frozen = review_brief(self.http.store, project_id, doc_id)
        self.assertEqual(frozen['format'], 'docx')
        self.assertEqual([p['text'] for p in frozen['sections']], ['客户要求','使用生活场景'])
        raw.seek(0)
        with urllib.request.urlopen(f'{self.base}/api/project/brief-file?project={project_id}&id={doc_id}') as response:
            self.assertIn('wordprocessingml', response.headers['Content-Type'])
            self.assertEqual(size, int(response.headers['Content-Length']))
            while chunk := response.read(256 * 1024):
                self.assertEqual(raw.read(len(chunk)), chunk)
        self.request('/api/project/update',dict(id=project_id, name=project['name'], brief='纯文字 Brief',
                                                remove_brief_file=True, base=project),
                     {'Content-Type':'application/json','X-Workbench-Token':self.http.token})
        current = self.request('/api/state')['projects'][0]
        self.assertEqual((current['brief'],current['brief_file_id']), ('纯文字 Brief',None))
        self.assertEqual(review_brief(self.http.store, project_id, doc_id), frozen)

    def test_media_batch_failure_and_retry_only_backup_the_committed_version(self):
        from PIL import Image
        store=self.http.store
        p=store.create_project('Project')
        c=store.create_creator(p['id'],'Creator')
        s=store.create_script(p['id'],c['id'],'Test','Original')
        img=io.BytesIO()
        Image.new('RGB',(12,12),'blue').save(img,'PNG')
        headers={'X-Workbench-Token':self.http.token,'X-Asset-Kind':'image','X-File-Name':'cover.png'}
        def upload(blob):
            request=urllib.request.Request(self.base+'/api/media?script='+s['id'],blob,headers)
            with urllib.request.urlopen(request) as response:
                return json.load(response)['asset']['id']
        def backup_count():
            backup=Path(self.tmp.name)/'download.db'
            with urllib.request.urlopen(self.base+'/api/export') as response,backup.open('wb') as out:
                for block in iter(lambda:response.read(32*1024),b''):out.write(block)
                self.assertEqual(out.tell(),int(response.headers['Content-Length']))
            with closing(sqlite3.connect(backup)) as db:
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                return db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]
        pending=upload(img.getvalue())
        with self.assertRaises(urllib.error.HTTPError):upload(b'broken')
        self.assertEqual(backup_count(),0)
        self.assertEqual(len(store.script(s['id'])['versions']),1)
        token={'X-Workbench-Token':self.http.token,'Content-Type':'application/json'}
        self.request('/api/media/discard',dict(script_id=s['id'],asset_ids=[pending]),token)
        committed=upload(img.getvalue())
        self.request('/api/versions',dict(script_id=s['id'],package=dict(body='Original',asset_ids=[committed]),
            note='Retry',base_version_id=s['current_version_id']),token)
        self.assertEqual(backup_count(),1)
        self.assertEqual(store.asset(committed)[1],img.getvalue())

    def test_http_write_requires_token_and_foreign_origin_rejected(self):
        state = self.request('/api/state')
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/projects', {'name':'A'}, {'Content-Type':'application/json'})
        self.assertEqual(error.exception.code, 403)
        headers = {'Content-Type':'application/json', 'X-Workbench-Token':state['token'], 'Origin':self.base}
        project = self.request('/api/projects', {'name':'A'}, headers)
        self.assertEqual(project['name'], 'A')
        headers['Origin'] = 'https://untrusted.example'
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/projects', {'name':'B'}, headers)
        self.assertEqual(error.exception.code, 403)

    def test_database_and_secret_files_are_not_served(self):
        for path in ['/data/workbench.sqlite3','/agent.py','/static/../core.py']:
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path)
            self.assertEqual(error.exception.code, 404)

    def test_run_progress_only_returns_display_fields(self):
        p = self.http.store.create_project('Progress')
        creator = self.http.store.create_creator(p['id'], 'Editor')
        script = self.http.store.create_script(p['id'], creator['id'], 'Review', 'Private manuscript')
        run = self.http.store.create_run(script['id'], 'review', 'test')
        self.http.store.add_step(run['id'], '项目案例检索', 'private evidence')
        self.http.store.add_step(run['id'], '风格参考', '[]')  # Historical sample removed by a source purge.
        self.http.store.add_step(run['id'], '风格参考', json.dumps([dict(body='private sample')]))
        self.http.store.add_step(run['id'], '审稿结构化草稿', 'private draft')
        for _ in range(3):
            self.http.store.add_step(run['id'], '工具读取稿件资料', '')
        self.http.store.add_step(run['id'], '工具检索历史讨论', '')
        self.http.store.add_step(run['id'], '工具读取稿件资料', '')
        self.http.store.add_step(run['id'], '工具查阅认可样稿', '')
        progress = self.request('/api/run-progress?id=' + run['id'])
        self.assertEqual(len(progress), 1)
        self.assertEqual(set(progress[0]), {'id','script_id','status','stage','error','finished_at','activity'})
        self.assertEqual(progress[0]['status'], 'queued')
        activity = progress[0]['activity']
        self.assertEqual([step['label'] for step in activity], [
            '检索了项目案例', '已匹配 1 份认可样稿', '查阅稿件资料 3 次（旧记录未区分资料类型）',
            '检索了本稿的历史对话原文', '查阅稿件资料 1 次（旧记录未区分资料类型）', '查阅了认可样稿',
        ])
        self.assertEqual(set(activity[0]), {'label', 'at'})
        self.assertNotIn('private', str(activity))
        self.assertEqual(self.http.store.script(script['id'],compact=True)['runs'][0]['activity'], activity)
        self.assertEqual(self.http.store.run(run['id'])['activity'], activity)

    def test_internal_errors_have_correlated_redacted_diagnostics(self):
        with patch.object(self.http.store, 'state', side_effect=RuntimeError('private input')), patch('server.sys.stderr', new_callable=io.StringIO) as log:
            with self.assertRaises(urllib.error.HTTPError) as failure:
                self.request('/api/state?private-query=value')
            message = json.load(failure.exception)['error']
            entry = json.loads(log.getvalue())
        self.assertIn(entry['reference'], message)
        self.assertEqual(entry['error'], 'RuntimeError')
        self.assertEqual(entry['operation'], 'state')
        self.assertNotIn('private', log.getvalue() + message)

    def test_old_or_missing_model_revision_blocks_send_until_user_accepts_target(self):
        headers={'Content-Type':'application/json','X-Workbench-Token':self.http.token}
        settings=self.http.settings
        settings.save(dict(base_url='https://one.invalid/v1', model='same',clear_key=True))
        old=settings.public()['model_revision']
        settings.save(dict(base_url='https://two.invalid/v1',model='same',vision_enabled=True,clear_key=True))
        p=self.http.store.create_project('Project')
        c=self.http.store.create_creator(p['id'],'Creator')
        script=self.http.store.create_script(p['id'],c['id'],'Title','Body')
        feedback=self.http.store.new_round(script['id'],'script')
        evidence=self.http.store.add_evidence(feedback['id'],'client.txt',b'synthetic feedback','text/plain')
        payload=dict(script_id=script['id'],base_version_id=script['current_version_id'],message='保留草稿',evidence_id=evidence['id'])
        with patch.object(settings,'runtime',return_value={'model':'same'}) as runtime, patch.object(self.http.agent,'submit') as submit:
            for revision in (old,None):
                for path in ('/api/runs','/api/review/chat','/api/review/prepare','/api/feedback/organise',
                             '/api/settings','/api/settings/test','/api/models/select','/api/models/list',
                             '/api/learning/extract','/api/learning/retry'):
                    with self.subTest(path=path),self.assertRaises(urllib.error.HTTPError) as failure:
                        self.request(path,dict(payload,expected_model_revision=revision),headers)
                    self.assertEqual(failure.exception.code,409)
                    detail=json.load(failure.exception)
                    self.assertIn('https://two.invalid/v1',detail['error'])
                    self.assertTrue(detail['model_settings']['vision_enabled'])
            runtime.assert_not_called()
            submit.assert_not_called()
            run=self.request('/api/review/chat',payload,headers)
            submit.assert_called_once_with(run['id'],{'model':'same'})

    def test_stale_model_settings_do_not_prevent_local_save_or_freeze(self):
        headers={'Content-Type':'application/json','X-Workbench-Token':self.http.token}
        store=self.http.store
        project=store.create_project('Project')
        author=store.create_creator(project['id'],'Author')
        script=store.create_script(project['id'],author['id'],'Title','Body')
        with patch.object(self.http.settings,'runtime') as runtime,patch.object(self.http.agent,'submit') as start,patch.object(self.http.agent,'submit_learning') as learn:
            version=self.request('/api/versions',dict(script_id=script['id'],content='edited',note='客户要求改变开场',base_version_id=script['current_version_id'],
                                  extract_experience=True,expected_model_revision='stale'),headers)
            self.assertIn('模型连接已变更',version['learning_warning'])
            self.assertEqual(store.script(script['id'])['current_version_id'],version['id'])
            feedback=store.new_round(script['id'],'script',version['id'],first_feedback={'text':'change the title'})
            result=self.request('/api/feedback/seal',dict(id=feedback['id'],base_revision=feedback['revision'],expected_model_revision='stale'),headers)
            self.assertNotIn('warning',result)
            self.assertEqual(result['status'],'ready')
            runtime.assert_not_called();start.assert_not_called();learn.assert_not_called()

    def test_model_picker_routes_require_token_and_preserve_provider_identity(self):
        headers={'Content-Type':'application/json','X-Workbench-Token':self.http.token}
        self.http.settings.path.write_text(json.dumps(dict(base_url='https://example.com/v1',model='a',encrypted_key='protected')))
        for route in ('/api/models/select','/api/models/list'):
            with self.assertRaises(urllib.error.HTTPError) as error:self.request(route,{}, {})
            self.assertEqual(error.exception.code,403)
        with patch('model_controls.available_models',return_value=dict(base_url='https://example.com/v1',models=['a','b'],warning='')):
            self.assertEqual(self.request('/api/models/list',{},headers)['models'],['a','b'])
        selected=self.request('/api/models/select',dict(base_url='https://example.com/v1',model='b'),headers)
        self.assertEqual(selected['model'],'b');self.assertNotIn('protected',str(selected))
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/api/models/select',dict(base_url='https://different.example/v1',model='c'),headers)
        self.assertEqual(error.exception.code,409)
        self.assertEqual(self.http.settings.public()['model'],'b')

    def test_script_permanent_delete_http_guards_and_erasure(self):
        headers={'Content-Type':'application/json','X-Workbench-Token':self.http.token}
        p=self.request('/api/projects',{'name':'A'},headers)
        c=self.request('/api/creators',{'project_id':p['id'],'name':'Creator'},headers)
        s=self.request('/api/scripts',dict(project_id=p['id'],creator_id=c['id'],title='Delete me',content='Body'),headers)
        payload=dict(script_id=s['id'],action='delete',base_version_id=s['current_version_id'],base_revision=0)
        with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/scripts/lifecycle',payload)
        self.assertEqual(error.exception.code,403)
        with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/scripts/lifecycle',dict(payload,base_revision=99),headers)
        self.assertEqual(error.exception.code,409)
        self.assertEqual(self.request('/api/scripts/'+s['id'])['title'],'Delete me')
        result=self.request('/api/scripts/lifecycle',payload,headers)
        self.assertTrue(result['deleted']);self.assertTrue(result['space_reclaimed'])
        with self.assertRaises(urllib.error.HTTPError):self.request('/api/scripts/'+s['id'])
        state=self.request('/api/state');self.assertEqual(state['scripts'],[]);self.assertNotIn('deleted_scripts',state)
        self.assertEqual(len(state['projects']),1)

    def test_external_link_can_open_app_shell(self):
        headers={'Sec-Fetch-Site':'cross-site','Sec-Fetch-Mode':'navigate','Sec-Fetch-Dest':'document','Referer':'https://example.com/'}
        for path in ('/','/index.html'):
            with urllib.request.urlopen(urllib.request.Request(self.base+path,headers=headers)) as response:
                self.assertEqual(response.status,200)
                self.assertIn('text/html',response.headers['Content-Type'])

    def test_navigation_exception_does_not_expose_api_or_allow_foreign_writes(self):
        headers={'Sec-Fetch-Site':'cross-site','Sec-Fetch-Mode':'navigate','Sec-Fetch-Dest':'document'}
        cases=[('/api/state',None,headers),('/api/export',None,headers),
               ('/',None,dict(headers,**{'Sec-Fetch-Dest':'iframe'})),
               ('/',None,dict(headers,**{'Sec-Fetch-Mode':'cors'})),
               ('/',None,dict(headers,Host='untrusted.example')),
               ('/',None,dict(headers,Origin='https://untrusted.example')),
               ('/api/projects',{'name':'blocked'},dict(headers,**{'Content-Type':'application/json','X-Workbench-Token':self.http.token}))]
        for path,data,request_headers in cases:
            with self.subTest(path=path,headers=request_headers):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    self.request(path,data,request_headers)
                self.assertEqual(error.exception.code,403)

    def test_cli_routes_require_local_token_and_use_connection_facade(self):
        with patch.object(self.http.feishu,'start_cli',return_value={'state':'preparing','busy':True}) as start:
            with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/feishu/cli/start',{})
            self.assertEqual(error.exception.code,403);start.assert_not_called()
            headers={'Content-Type':'application/json','X-Workbench-Token':self.http.token}
            self.assertEqual(self.request('/api/feishu/cli/start',{},headers)['state'],'preparing')
            start.assert_called_once()
            state=self.request('/api/feishu/cli/status',{},headers)
            self.assertIn('cli',state);self.assertIn('manual',state)
            self.assertEqual(self.request('/api/feishu/cli/cancel',{},headers)['state'],'idle')

    def test_review_assets_are_served_as_executable_script_and_stylesheet(self):
        assets = [
            ('/static/feishu-connect.js', b'feishuConnectOpen'),
            ('/static/review-ui.js', b'reviewConversation'),
            ('/static/review.css', b'.review-layout'),
            ('/static/learning-ui.js', b'learningCandidatePanel'),
            ('/static/studio.css', b'.studio-shell'),
            ('/static/desk-studio.css', b'.manuscript-desk'),
            ('/static/chat-studio.css', b'.studio-chat'),
            ('/static/tools-studio.css', b'.studio-tools-page'),
        ]
        for path, marker in assets:
            with urllib.request.urlopen(self.base+path) as response:
                self.assertEqual(response.status,200)
                self.assertIn(marker,response.read())
                self.assertNotIn('application/json',response.headers['Content-Type'])

    def test_skill_delete_restore_and_edit_guards_over_http(self):
        state=self.request('/api/state');headers={'Content-Type':'application/json','X-Workbench-Token':state['token']}
        created=self.request('/api/skills',dict(name='测试规则',content='保留原话'),headers)
        skill=self.request('/api/state')['skills'][0]
        payload=dict(id=created['id'],action='delete',base_version_id=skill['current_version_id'],base_revision=skill['management_revision'])
        deleted=self.request('/api/skills/state',payload,headers)
        state=self.request('/api/state');self.assertEqual(state['skills'],[]);self.assertEqual(len(state['deleted_skills']),1)
        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.request('/api/skills',dict(id=created['id'],name='旧窗口',content='覆盖',base_version_id=skill['current_version_id'],base_revision=skill['management_revision']),headers)
        self.assertEqual(stale.exception.code,409)
        restored=self.request('/api/skills/state',dict(payload,action='restore',base_revision=deleted['management_revision']),headers)
        self.assertFalse(restored['enabled'])
        for asset in ['/static/skills-ui.js','/static/skills.css']:
            with urllib.request.urlopen(self.base+asset) as response:self.assertEqual(response.status,200)

    def test_skill_favorite_http_is_persistent_and_validates_boolean(self):
        state=self.request('/api/state');headers={'Content-Type':'application/json','X-Workbench-Token':state['token']}
        skill=self.request('/api/skills',dict(name='常用规则',content='明确规则'),headers)
        self.request('/api/skills/favorite',dict(id=skill['id'],favorite=True),headers)
        self.assertTrue(self.request('/api/state')['skills'][0]['is_favorite'])
        with self.assertRaises(urllib.error.HTTPError):self.request('/api/skills/favorite',dict(id=skill['id'],favorite='false'),headers)

    def test_learning_http_preserves_saved_edit_without_model_and_confirm_records_scope(self):
        state=self.request('/api/state');headers={'Content-Type':'application/json','X-Workbench-Token':state['token']}
        p=self.request('/api/projects',{'name':'A'},headers)
        c=self.request('/api/creators',{'project_id':p['id'],'name':'作者'},headers)
        script=self.request('/api/scripts',{'project_id':p['id'],'creator_id':c['id'],'title':'稿','content':'焦虑开场'},headers)
        version=self.request('/api/versions',{'script_id':script['id'],'content':'生活开场','note':'客户以后都避免焦虑开场','base_version_id':script['current_version_id'],'extract_experience':True},headers)
        learning=self.request('/api/learning?script='+script['id'])
        self.assertEqual(learning['jobs'][0]['status'],'failed')
        self.assertEqual(self.request('/api/scripts/'+script['id'])['current_version_id'],version['id'])
        job=learning['jobs'][0]
        self.http.store.retry_learning_job(job['id']);self.http.store.claim_learning_job(job['id'])
        self.http.store.finish_learning_job(job['id'],[dict(title='开头',content='避免焦虑开场',quote='客户以后都避免焦虑开场',scope='project')])
        candidate=self.request('/api/learning?script='+script['id'])['candidates'][0]
        m=self.request('/api/memories/confirm',{'candidate_id':candidate['id'],'scope':'project'},headers)
        self.assertEqual(m['project_id'],p['id'])
        changed=self.request('/api/memories/update',{'id':m['id'],'base_version_id':m['version_id'],'enabled':False},headers)
        self.assertFalse(changed['enabled'])
        history=self.request('/api/memories/'+m['id'])
        self.assertEqual(len(history['versions']),2)

    def test_learning_scheduler_failure_still_returns_saved_version(self):
        state=self.request('/api/state');headers={'Content-Type':'application/json','X-Workbench-Token':state['token']}
        s=self.http.store;p=s.create_project('A');c=s.create_creator(p['id'],'作者');script=s.create_script(p['id'],c['id'],'稿','原文')
        with patch.object(s,'create_learning_job',side_effect=RuntimeError('job queue unavailable')):
            result=self.request('/api/versions',dict(script_id=script['id'],content='新内容',note='人工修改',base_version_id=script['current_version_id'],extract_experience=True),headers)
        self.assertEqual(result['id'],s.script(script['id'])['current_version_id'])
        self.assertTrue(result['learning_warning'])

    def test_local_save_never_starts_model_even_when_connected(self):
        store = self.http.store
        project = store.create_project('验收')
        creator = store.create_creator(project['id'], '作者')
        script = store.create_script(project['id'], creator['id'], '稿件', '第一版')
        headers = {'Content-Type': 'application/json', 'X-Workbench-Token': self.http.token}
        version = script['current_version_id']
        with patch.object(self.http.settings, 'runtime', return_value={'model':'synthetic'}), patch.object(self.http.agent, 'submit_learning') as submit:
            for index, option in enumerate([{}, {'extract_experience':False}, {'extract_experience':True}]):
                saved = self.request('/api/versions', dict(script_id=script['id'], base_version_id=version,
                                     content=f'改稿{index}', note='调整日期', **option), headers)
                version = saved['id']
                self.assertEqual(submit.call_count, int(index == 2))
                self.assertEqual(len(store.learning_state(script['id'])['jobs']), int(index == 2))

    def test_text_and_docx_import_extract_chinese_and_export_preserves_history(self):
        state = self.request('/api/state')
        headers = {'Content-Type':'application/json', 'X-Workbench-Token':state['token']}
        text = self.request('/api/import', {'name':'稿件.md','data':base64.b64encode('达人脚本\n产品信息'.encode()).decode()}, headers)
        self.assertEqual(text['content'], '达人脚本\n产品信息')
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as z:
            z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>真实</w:t></w:r><w:r><w:t>文案</w:t></w:r></w:p></w:body></w:document>')
        doc = self.request('/api/import', {'name':'稿件.docx','data':base64.b64encode(buffer.getvalue()).decode()}, headers)
        self.assertEqual(doc['content'], '真实文案')
        p = self.request('/api/projects', {'name':'导出测试'}, headers)
        c = self.request('/api/creators', {'project_id':p['id'],'name':'达人'}, headers)
        s = self.request('/api/scripts', {'project_id':p['id'],'creator_id':c['id'],'title':'标题','content':'第一版'}, headers)
        self.request('/api/versions', {'script_id':s['id'],'content':'第二版','note':'修改','base_version_id':s['current_version_id']}, headers)
        exported = self.request('/api/export?project='+p['id'])
        self.assertEqual([v['content'] for v in exported['scripts'][0]['versions']], ['第一版','第二版'])

    def test_two_instances_cannot_share_one_port(self):
        with self.assertRaises(OSError):
            other = make_server(self.http.server_port, Path(self.tmp.name)/'other', seed=False)
            other.server_close()

    def test_invalid_export_scope_never_falls_back_to_workspace_backup(self):
        for query in ('script=', 'project=', 'script=a&project=b', 'script=a&script=b', 'unknown=a'):
            with self.subTest(query=query), self.assertRaises(urllib.error.HTTPError) as raised:
                self.request('/api/export?' + query)
            self.assertEqual(raised.exception.code, 400)

    def test_freeze_from_old_client_stays_local_until_explicit_review(self):
        from unittest.mock import patch
        state=self.request('/api/state');headers={'Content-Type':'application/json','X-Workbench-Token':state['token']}
        p=self.request('/api/projects',dict(name='Workflow',auto_run=True),headers)
        self.assertNotIn('auto_run',p)
        c=self.request('/api/creators',dict(project_id=p['id'],name='Creator'),headers)
        with patch.object(self.http.agent,'submit') as submit,patch.object(self.http.settings,'runtime',return_value=dict(model='test')) as runtime:
            s=self.request('/api/scripts',dict(project_id=p['id'],creator_id=c['id'],title='Task',content='Original'),headers)
            submit.assert_not_called()
            r=self.request('/api/feedback/rounds',dict(script_id=s['id'],phase='script',base_version_id=s['current_version_id']),headers)
            self.request('/api/feedback/items',dict(round_id=r['id'],text='Change title'),headers)
            result=self.request('/api/feedback/seal',dict(id=r['id'],base_revision=1),headers)
            self.assertEqual(result['status'],'ready')
            self.assertNotIn('run_id',result)
            submit.assert_not_called()
            runtime.assert_not_called()
            with self.http.store.db() as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM runs').fetchone()[0],0)
            run=self.request('/api/runs',dict(script_id=s['id'],mode='review',feedback_round_id=r['id']),headers)
            submit.assert_called_once()
            snap=self.request('/api/runs/'+run['id'])['snapshot']
            self.assertEqual(snap['feedback_round']['items'][0]['text'],'Change title')

    def test_frozen_feedback_actions_honor_manuscript_model_and_context(self):
        store, settings = self.http.store, self.http.settings
        settings.save(dict(base_url='https://example.invalid/v1',model='default',clear_key=True))
        settings.session_key='local-test'
        headers={'Content-Type':'application/json','X-Workbench-Token':self.http.token}
        project=store.create_project('测试项目')
        author=store.create_creator(project['id'],'测试作者')
        script=store.create_script(project['id'],author['id'],'稿件','原稿')
        feedback=store.new_round(script['id'],'script',script['current_version_id'],first_feedback={'text':'修改标题'})
        store.seal_round(feedback['id'],feedback['revision'])
        prior=store.create_run(script['id'],'review','old',feedback_round_id=feedback['id'],instruction='同轮历史',dialogue=True)
        store.add_step(prior['id'],'审核对话','同轮答复')
        store.finish_run(prior['id'])
        override=dict(base_url='https://example.invalid/v1',model='chosen',vision_enabled=False,context_window=16384)
        payload=dict(script_id=script['id'],base_version_id=script['current_version_id'],skill_ids=[],feedback_round_id=feedback['id'],
                     model_override=override,use_project_memory=False)
        with patch.object(self.http.agent,'submit') as submit, patch.object(store,'_memories',side_effect=AssertionError('memory disabled')):
            for mode,history in [('pipeline',False),('review',True)]:
                result=self.request('/api/runs',dict(payload,mode=mode,use_history=history),headers)
                self.assertEqual(submit.call_args.args[1]['model'],'chosen')
                snap=result['snapshot']
                self.assertEqual(snap['model_override'],override)
                self.assertIs(snap['use_project_memory'],False)
                self.assertEqual(snap['memory_catalog'],[])
                self.assertEqual(snap['skills'],[])
                self.assertEqual([t['user'] for t in snap['conversation']],['同轮历史'] if history else [])
                store.finish_run(result['id'])

    def test_feishu_error_is_persisted_without_claiming_sync_success(self):
        from unittest.mock import patch
        from domain import ValidationError
        state=self.request('/api/state');headers={'Content-Type':'application/json','X-Workbench-Token':state['token']}
        p=self.http.store.create_project('P');c=self.http.store.create_creator(p['id'],'C');s=self.http.store.create_script(p['id'],c['id'],'T','B')
        r=self.http.store.new_round(s['id'],'script');src=self.http.store.add_source(s['id'],'https://x.feishu.cn/sheets/ABC','client','user')
        with patch.object(self.http.feishu,'comments',side_effect=ValidationError('page failed')):
            with self.assertRaises(urllib.error.HTTPError):self.request('/api/feedback/sync',dict(source_id=src['id'],round_id=r['id']),headers)
        source=self.http.store.source(src['id']);self.assertEqual(source['status'],'error');self.assertIsNone(source['last_success'])
        self.assertEqual(self.http.store.delivery(s['id'])['rounds'][0]['items'],[])

    def test_invalid_case_import_row_does_not_abort_following_rows(self):
        state=self.request('/api/state');headers={'Content-Type':'application/json','X-Workbench-Token':state['token']}
        p=self.request('/api/projects',{'name':'导入测试'},headers)
        records=[{'title':'第一条','original':'原句','reason':'原因'},{'title':[],'original':'原句','reason':'原因'},{'title':'第三条','original':'原句','reason':'原因'}]
        result=self.request('/api/cases/import',{'project_id':p['id'],'format':'json','text':json.dumps(records)},headers)
        self.assertEqual(result['imported'],2);self.assertEqual(result['errors'][0]['row'],2)
