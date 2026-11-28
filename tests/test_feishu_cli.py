import tempfile
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from domain import ValidationError
from feishu_cli import CLIRuntime, CLIReader, official_url, unwrap_response, READ_SCOPES


class CLITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.cli=CLIRuntime(Path(self.tmp.name))
    def tearDown(self):
        self.cli.cancel();self.tmp.cleanup()
    def test_only_official_https_handoff_urls(self):
        self.assertEqual(official_url('https://open.feishu.cn/page/cli?a=1&b=2'),'https://open.feishu.cn/page/cli?a=1&b=2')
        for url in ('http://open.feishu.cn/page/cli','https://open.feishu.cn.evil.test/','https://evil.test/','https://u:p@open.feishu.cn/page/cli'):
            self.assertEqual(official_url(url),'')
    def test_cli_success_envelope_becomes_raw_api_shape(self):
        self.assertEqual(unwrap_response({'ok':True,'data':{'content':'稿件'}}),{'code':0,'data':{'content':'稿件'}})
        with self.assertRaises(ValidationError):unwrap_response({'ok':False,'error':{'code':123,'message':'secret'}})
    def test_bot_verified_is_not_a_user_connection(self):
        self.cli.accept_status({'appId':'app','identity':'bot','verified':True,'identities':{'bot':{'available':True,'verified':True},'user':{'available':False}}})
        self.assertFalse(self.cli.public()['connected'])
    def test_user_requires_verified_token_and_all_read_scopes(self):
        user={'available':True,'verified':True,'scope':' '.join(READ_SCOPES),'userName':'我'}
        self.cli.accept_status({'appId':'app','identities':{'user':user}})
        self.assertTrue(self.cli.public()['connected'])
        user['scope']='docx:document:readonly'
        self.cli.accept_status({'appId':'app','identities':{'user':user}})
        self.assertFalse(self.cli.public()['connected'])
        self.assertIn('sheets:spreadsheet:readonly',self.cli.public()['missing_scopes'])
    def test_environment_isolated_from_other_agents(self):
        with patch.dict('os.environ',{'OPENCLAW_HOME':'other','LARKSUITE_CLI_CONFIG_DIR':'other'}):
            env=self.cli.environment()
        self.assertNotIn('OPENCLAW_HOME',env)
        self.assertEqual(env['LARKSUITE_CLI_CONFIG_DIR'],str(self.cli.config_dir))
    def test_reader_uses_same_cli_for_document_and_comments_only_get(self):
        calls=[]
        def read(path,identity):
            calls.append((path,identity))
            if 'raw_content' in path:return {'code':0,'data':{'content':'正文'}}
            if '/comments' in path:return {'code':0,'data':{'items':[],'has_more':False}}
            return {'code':0,'data':{'document':{'title':'稿件'}}}
        self.cli.get=read
        reader=CLIReader(self.cli)
        self.assertEqual(reader.read_script('https://example.feishu.cn/docx/abc')['content'],'正文')
        self.assertEqual(reader.comments({'identity':'user','file_type':'docx','file_token':'abc'}),[])
        self.assertTrue(all(identity=='user' for _,identity in calls))
        with self.assertRaises(ValidationError):reader._call('https://open.feishu.cn/open-apis/docx/v1/documents/abc','POST')
    def test_insert_uses_document_children_api_and_keeps_text_in_stdin(self):
        reader = CLIReader(self.cli)
        response = json.dumps(dict(ok=True, data=dict(document_revision_id=12, children=[{'block_id':'new'}])))
        with patch.object(self.cli, '_run', return_value=response) as run:
            with self.assertRaises(ValidationError):
                reader.insert_annotation_paragraphs('Doc', 10, 'retry', '../other', 3, ['新增'], 'user')
            with self.assertRaises(ValidationError):
                reader.insert_annotation_paragraphs('Doc', 10, 'retry', 'Root', 3, ['新增'], 'app')
            run.assert_not_called()
            self.assertEqual(reader.insert_annotation_paragraphs('Doc', 10, 'retry', 'Root', 3, ['新增'], 'user'), (12, ['new']))
            args = run.call_args.args[0]
            self.assertEqual(args[:3], ['api','POST','/open-apis/docx/v1/documents/Doc/blocks/Root/children'])
            self.assertEqual(json.loads(args[args.index('--params')+1]), {'document_revision_id':10,'client_token':'retry'})
            self.assertEqual(args[args.index('--data')+1], '-')
            body = json.loads(run.call_args.kwargs['input_data'])
            self.assertEqual(body['children'][0]['text']['elements'][0]['text_run']['content'], '新增')

    def test_arbitrary_api_paths_are_rejected_before_process(self):
        for path in ('/open-apis/im/v1/messages','https://evil.test/','/open-apis/docx/v1/documents/abc/../other','/open-apis/drive/v1/files/abc/permissions'):
            with self.assertRaises(ValidationError):self.cli.get(path,'user')
    def test_public_state_does_not_expose_device_codes_or_secrets(self):
        self.cli.device_code='secret-device'
        self.assertNotIn('secret-device',str(self.cli.public()))

    def test_create_authorize_verify_full_lifecycle_uses_only_read_scopes(self):
        calls=[];links=[]
        def run(args,*a,**kw):
            calls.append(args)
            if args[:2]==['config','init']:
                kw['on_line']('Open https://open.feishu.cn/page/cli?token=sample&from=cli\n')
                self.cli.config_dir.mkdir(parents=True,exist_ok=True)
                (self.cli.config_dir/'config.json').write_text('{}')
                return ''
            if '--no-wait' in args:return json.dumps({'verification_url':'https://accounts.feishu.cn/authorize','device_code':'private-code'})
            if args[:2]==['auth','status']:return json.dumps({'appId':'app','identities':{'user':{'available':True,'verified':True,'scope':' '.join(READ_SCOPES)}}})
            return '{}'
        self.cli._run=run;self.cli._ensure_installed=lambda:None
        self.cli._check_storage=lambda:None
        self.cli._publish_url=lambda url,state:links.append((url,state))
        self.cli._connect()
        self.assertEqual(links[0],('https://open.feishu.cn/page/cli?token=sample&from=cli','waiting_app'))
        self.assertEqual(links[1][1],'waiting_auth')
        self.assertEqual(self.cli.state,'connected');self.assertTrue(self.cli.connected)
        self.assertEqual(self.cli.device_code,'')
        login=next(c for c in calls if '--no-wait' in c)
        self.assertNotIn('--recommend',login)
        self.assertTrue(all(s in login[login.index('--scope')+1] for s in READ_SCOPES))

    def test_cancel_does_not_turn_late_worker_result_into_success(self):
        self.cli.cancel();self.cli._set(state='connected',connected=True,url='https://open.feishu.cn/')
        self.assertEqual(self.cli.state,'idle');self.assertFalse(self.cli.connected);self.assertEqual(self.cli.url,'')

    def test_check_without_config_does_not_create_another_app(self):
        self.cli._check_storage=lambda:None
        with patch.object(self.cli,'_run') as run:
            result=self.cli.check()
        run.assert_not_called()
        self.assertFalse(result['connected'])
        self.assertIn('尚未收到',result['message'])

    def test_check_existing_authorization_verifies_instead_of_recreating(self):
        self.cli._check_storage=lambda:None
        self.cli.config_dir.mkdir(parents=True)
        (self.cli.config_dir/'config.json').write_text('{}')
        status={'identities':{'user':{'available':True,'verified':True,'scope':' '.join(READ_SCOPES)}}}
        with patch.object(self.cli,'_run',return_value=json.dumps(status)) as run:
            result=self.cli.check()
        self.assertTrue(result['connected']);self.assertEqual(result['state'],'connected')
        self.assertEqual(run.call_args.args[0],['auth','status','--json','--verify'])

    def test_denied_credential_store_stops_before_app_creation(self):
        with patch.object(self.cli,'_ensure_installed'), patch.object(self.cli,'_check_storage',side_effect=ValidationError('Windows credential store unavailable')), patch.object(self.cli,'_run') as run:
            self.cli._connect()
        run.assert_not_called()
        self.assertEqual(self.cli.state,'error');self.assertIn('credential store',self.cli.message)

    def storage_failure(self):
        result={'error':{'type':'internal','message':'keychain Set failed: registry create/open failed: Access is denied. private-debug-value'}}
        command=[sys.executable,'-c','import sys;print('+repr(json.dumps(result))+');sys.exit(5)']
        with self.assertRaises(ValidationError) as caught:
            self.cli._run([],command=command)
        return caught.exception

    def test_registry_failure_is_typed_without_exposing_cli_output(self):
        error=self.storage_failure()
        self.assertEqual(getattr(error,'code',None),'credential_store_unavailable')
        self.assertNotIn('private-debug-value',str(error))

    @unittest.skipUnless(os.name=='nt','Windows credential-store probe')
    def test_probe_network_failure_is_not_reported_as_credential_failure(self):
        self.cli.binary=Path(self.tmp.name)/'fake-cli.exe'
        self.cli.binary.touch()
        with patch.object(CLIRuntime,'_run',side_effect=ValidationError('network failed')):
            with self.assertRaises(ValidationError) as caught:self.cli._check_storage()
        self.assertEqual(str(caught.exception),'network failed')
        self.assertNotEqual(getattr(caught.exception,'code',None),'credential_store_unavailable')
        self.assertEqual(self.cli.storage_checked_at,0)

    def test_recheck_reports_storage_code_and_clears_it_after_recovery(self):
        error=self.storage_failure()
        with patch.object(self.cli,'_check_storage',side_effect=error):result=self.cli.check()
        self.assertEqual(result.get('error_code'),'credential_store_unavailable')
        self.assertFalse(result['connected'])
        with patch.object(self.cli,'_check_storage'):result=self.cli.check()
        self.assertEqual(result.get('error_code'),'')
        self.assertEqual(result['state'],'idle')
        self.assertFalse(result['configured'])

    def test_storage_failure_during_saved_identity_check_does_not_start_login(self):
        error=self.storage_failure()
        (self.cli.config_dir/'config.json').write_text('{}')
        with patch.object(self.cli,'_ensure_installed'),patch.object(self.cli,'_check_storage'),patch.object(self.cli,'verify',side_effect=error),patch.object(self.cli,'_run') as run:
            self.cli._connect()
        run.assert_not_called()
        self.assertEqual(self.cli.public().get('error_code'),'credential_store_unavailable')

    def test_start_clears_stale_storage_failure_before_worker_runs(self):
        self.cli.error_code='credential_store_unavailable'
        with patch('feishu_cli.threading.Thread'):
            result=self.cli.start()
        self.assertEqual(result.get('error_code'),'')
        self.assertEqual(result['state'],'preparing')


if __name__=='__main__':unittest.main()
