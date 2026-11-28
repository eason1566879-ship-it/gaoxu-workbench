import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from agent import Settings
from model_controls import usage_metadata,select_model,available_models,remove_model_option
from domain import Conflict,ValidationError


class ModelControlTests(unittest.TestCase):
    def test_removing_saved_model_only_affects_the_selected_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings=Settings(Path(tmp)/'settings.json')
            config=dict(base_url='http://localhost:9088/v1', model='main')
            first=settings.save(config)['provider_id']
            other=settings.save(dict(config,create_provider=True))['providers'][-1]['id']
            for provider in (first,other):
                select_model(settings,dict(provider_id=provider,model='spare',save_only=True))
            remove_model_option(settings,dict(provider_id=other,model='spare',expected_model_revision=settings.public()['model_revision']))
            view=settings.public()
            self.assertEqual(view['provider_id'],first)
            self.assertEqual([[m['model'] for m in p['model_options']] for p in view['providers']],[['main','spare'],['main']])
            with self.assertRaises(Conflict):
                remove_model_option(settings,dict(provider_id=other,model='main',expected_model_revision=view['model_revision']))

    def test_provider_ids_bind_credentials_even_when_endpoints_and_models_match(self):
        with tempfile.TemporaryDirectory() as tmp, patch('agent.protect_secret',side_effect=ValidationError('session only')):
            settings=Settings(Path(tmp)/'settings.json')
            common=dict(base_url='https://gateway.invalid/v1',model='same')
            primary=settings.save(dict(common,api_key='first-private'))['provider_id']
            public=settings.save(dict(common,create_provider=True,api_key='second-private',provider_name='工作室'))
            alternate=next(p['id'] for p in public['providers'] if p['id']!=primary)
            self.assertEqual(public['provider_id'],primary)
            self.assertNotIn('private',json.dumps(public)+settings.path.read_text())
            self.assertEqual(settings.runtime(primary)['api_key'],'first-private')
            self.assertEqual(settings.runtime(alternate)['api_key'],'second-private')
            rev=public['model_revision']
            with self.assertRaises(ValidationError):
                settings.checked_chat_runtime(dict(expected_model_revision=rev,model_override=common))
            public=select_model(settings,dict(provider_id=alternate,model='fast',context_window=32000,save_only=True))
            self.assertEqual((public['provider_id'],public['model']),(primary,'same'))
            with self.assertRaises(Conflict):
                settings.checked_chat_runtime(dict(expected_model_revision=rev,model_override=dict(provider_id=alternate,model='fast')))
            runtime=settings.checked_chat_runtime(dict(expected_model_revision=public['model_revision'],
                                                       model_override=dict(provider_id=alternate,model='fast')))
            self.assertEqual((runtime['api_key'],runtime['context_window']),('second-private',32000))
            pub=select_model(settings,dict(provider_id=alternate,model='fast'))
            self.assertEqual((pub['provider_id'],settings.runtime()['api_key']),(alternate,'second-private'))
            pub=settings.remove(dict(expected_model_revision=pub['model_revision'],provider_id=alternate))
            self.assertEqual((pub['provider_id'],settings.runtime()['api_key']),(primary,'first-private'))
            settings.remove(dict(expected_model_revision=pub['model_revision'],provider_id=primary))
            self.assertEqual(settings.public()['providers'],[])
            self.assertFalse(settings.public()['api_key_set'])

    def test_new_provider_does_not_inherit_environment_and_legacy_profile_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ',{'WORKBENCH_API_KEY':'first-environment-key'}):
            settings=Settings(Path(tmp)/'settings.json')
            settings.path.write_text(json.dumps(dict(base_url='https://original.invalid/v1',model='one',
                                                     model_options=[dict(model='two',context_window=8192)])))
            uid=settings.public()['provider_id']
            result=settings.save(dict(base_url='https://new.invalid/v1',model='one',create_provider=True))
            other=next(p for p in result['providers'] if p['id']!=uid)
            self.assertFalse(other['api_key_set'])
            with self.assertRaises(ValidationError):settings.runtime(other['id'])
            reopened=Settings(settings.path)
            self.assertEqual(reopened.public()['provider_id'],uid)
            self.assertEqual(reopened.runtime(uid)['api_key'],'first-environment-key')
            self.assertEqual({o['model'] for o in reopened.public()['model_options']},{'one','two'})

    def test_discover_models_on_new_connection_without_saving_or_reusing_credentials(self):
        from unittest.mock import AsyncMock, MagicMock
        with tempfile.TemporaryDirectory() as tmp:
            settings=Settings(Path(tmp)/'settings.json')
            public=settings.public()
            client=MagicMock()
            client.__aenter__.return_value.models.list=AsyncMock(return_value=SimpleNamespace(data=[SimpleNamespace(id='fast')]))
            payload=dict(expected_model_revision=public['model_revision'],create_provider=True,
                         base_url='https://new.invalid/v1',api_key='draft-secret')
            with patch('sdk_runtime.client_for',return_value=client) as connect:
                result=available_models(settings,payload)
            connect.assert_called_once_with(dict(base_url=payload['base_url'],api_key='draft-secret'))
            self.assertEqual(result['models'],['fast'])
            self.assertIsNone(result['provider_id'])
            self.assertFalse(settings.path.exists())
            self.assertEqual(settings.public(),public)

    def test_saved_provider_discovery_and_global_tasks_bind_only_their_own_credentials(self):
        from unittest.mock import AsyncMock, MagicMock
        with tempfile.TemporaryDirectory() as tmp, patch('agent.protect_secret',side_effect=ValidationError('session only')):
            settings=Settings(Path(tmp)/'settings.json')
            settings.save(dict(base_url='https://a.invalid/v1',model='a',api_key='key-a'))
            public=settings.save(dict(create_provider=True,base_url='https://b.invalid/v1',model='b',api_key='key-b'))
            request=dict(provider_id=public['providers'][1]['id'],expected_model_revision=public['model_revision'])
            with self.assertRaisesRegex(Conflict,'https://b.invalid/v1'):
                settings.checked_chat_runtime(dict(expected_model_revision='stale',model_override=dict(provider_id=request['provider_id'],model='b')))
            # Independent evidence/learning operations always resolve the global default.
            self.assertEqual(settings.checked_runtime(request)['api_key'],'key-a')
            # A connection's own test/list is scoped to that connection.
            self.assertEqual(settings.checked_runtime(request,target_provider=True)['api_key'],'key-b')
            client=MagicMock()
            client.__aenter__.return_value.models.list=AsyncMock(return_value=SimpleNamespace(data=[]))
            with patch('sdk_runtime.client_for',return_value=client) as connect:
                with self.assertRaises(ValidationError):
                    available_models(settings,dict(request,base_url='https://a.invalid/v1'))
                connect.assert_not_called()
                available_models(settings,request)
            config=connect.call_args.args[0]
            self.assertEqual((config['base_url'],config['api_key']),('https://b.invalid/v1','key-b'))

    def test_missing_usage_is_unknown_and_zero_cache_is_reported_zero(self):
        self.assertIsNone(usage_metadata([SimpleNamespace(raw_usage=None)])['cache_hit_rate'])
        m=usage_metadata([SimpleNamespace(raw_usage={'prompt_tokens':100,'completion_tokens':20,'prompt_tokens_details':{'cached_tokens':0}})],1000)
        self.assertEqual(m['cache_hit_rate'],0);self.assertEqual(m['context_usage_rate'],.1)
        self.assertEqual(m['total_tokens'],120)

    def test_cache_and_context_use_different_denominators_for_tool_turns(self):
        m=usage_metadata([SimpleNamespace(raw_usage={'prompt_tokens':100,'completion_tokens':20,'prompt_cache_hit_tokens':50}),SimpleNamespace(raw_usage={'prompt_tokens':200,'completion_tokens':30,'prompt_tokens_details':{'cached_tokens':100}})],1000)
        self.assertEqual(m['cache_hit_rate'],.5);self.assertEqual(m['context_input_tokens'],200);self.assertEqual(m['input_tokens'],300)
        self.assertEqual(m['context_usage_rate'],.2)

    def test_partial_provider_cache_fields_do_not_fabricate_a_rate(self):
        rows=[SimpleNamespace(raw_usage={'prompt_tokens':100,'prompt_cache_hit_tokens':50}),SimpleNamespace(raw_usage={'prompt_tokens':200})]
        self.assertIsNone(usage_metadata(rows)['cache_hit_rate'])

    def test_switch_preserves_key_and_remembers_each_models_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Settings(Path(tmp)/'settings.json');s.path.write_text(json.dumps(dict(base_url='https://example.com/v1',model='a',encrypted_key='protected',vision_enabled=True)))
            b=select_model(s,dict(base_url='https://example.com/v1',model='b',vision_enabled=False,context_window=32000))
            self.assertEqual(b['model'],'b');self.assertNotIn('protected',json.dumps(b));self.assertEqual(s._load()['encrypted_key'],'protected')
            a=select_model(s,dict(base_url='https://example.com/v1',model='a'));self.assertTrue(a['vision_enabled']);self.assertIsNone(a['context_window'])
            b=select_model(s,dict(base_url='https://example.com/v1',model='b'));self.assertFalse(b['vision_enabled']);self.assertEqual(b['context_window'],32000)
            with self.assertRaises(Conflict):select_model(s,dict(base_url='https://wrong.example/v1',model='c'))
            with self.assertRaises(ValidationError):select_model(s,dict(base_url='https://example.com/v1',model='c',context_window=-1))
