import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.request import build_opener,ProxyHandler
from pathlib import Path
from unittest.mock import patch
from core import Store
from agent import Agent
from domain import ValidationError
from tests.review_test_helpers import review_answer


class LearningAI(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db',seed=False)
        p=self.store.create_project('测试');c=self.store.create_creator(p['id'],'作者')
        self.script=self.store.create_script(p['id'],c['id'],'脚本','每天担心变老怎么办')
        self.agent=Agent(self.store)

    def tearDown(self):self.agent.pool.shutdown(wait=True);self.tmp.cleanup()

    def test_real_model_and_exports_receive_shared_rule_without_source(self):
        from server import make_server
        store=self.store
        marker='VERDANT-SOURCE-759'
        version=store.save_version(self.script['id'],marker,'开场用短句，'+marker,self.script['current_version_id'])
        job=store.create_learning_job('version',version['id'])
        store.finish_learning_job(job['id'],[dict(title='开场',content='开场用短句',quote='开场用短句',scope='personal')])
        memory=store.confirm_candidate(store.learning_state(self.script['id'])['candidates'][0]['id'],{})
        private='记住，不要跨项目复用，只给这个客户保留内部色号 PINE47。'
        run=store.create_run(self.script['id'],'review','mock',instruction=private,dialogue=True)
        store.finish_run(run['id']);job=store.create_learning_job('run',run['id']);store.save_explicit_memory(job['id'])
        p=store.create_project('B');c=store.create_creator(p['id'],'Other');b=store.create_script(p['id'],c['id'],'稿件B','开场')
        legacy=store.create_run(b['id'],'review','test',instruction='此前审稿',dialogue=True)
        store.add_step(legacy['id'],'审稿经验检索',json.dumps(dict(memories=[memory])))
        store.add_step(legacy['id'],'审核对话','旧回答转述 '+marker);store.finish_run(legacy['id'])
        with store.db(True) as db:db.execute('DELETE FROM learning_migrations')
        store=Store(store.path,seed=False);self.agent.store=store
        requests=[]
        class Model(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                wire=json.dumps(data,ensure_ascii=False);requests.append(wire)
                if 'MEMORY_SELECT' in wire:reply=json.dumps({'ids':[memory['id']]})
                elif 'MEMORY_EXTRACT' in wire:reply='开场已核对'
                else:reply=review_answer('开场已核对')
                body=json.dumps(dict(choices=[dict(index=0,finish_reason='stop',message=dict(role='assistant',content=reply))])).encode()
                self.send_response(200);self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        model=ThreadingHTTPServer(('127.0.0.1',0),Model)
        api=make_server(0,Path(self.tmp.name)/'api',seed=False);api.store=store;api.agent.store=store
        threads=[]
        try:
            for server in (model,api):
                t=threading.Thread(target=server.serve_forever,daemon=True);t.start();threads.append(t)
            run=store.create_run(b['id'],'review','test',instruction='复核开场',dialogue=True)
            self.agent.execute(run['id'],dict(base_url=f'http://127.0.0.1:{model.server_port}/v1',model='test',api_key='local-only'))
            self.assertEqual(store.run(run['id'])['status'],'completed')
            self.assertFalse(any('MEMORY_SELECT' in r for r in requests))
            self.assertTrue(any('confirmed_memories' in r and '开场用短句' in r for r in requests))
            store.update_memory(memory['id'],dict(base_version_id=memory['version_id'],enabled=False))
            opener=build_opener(ProxyHandler({}))
            for path in ['/api/export?project='+p['id'],'/api/export?script='+b['id'],'/api/scripts/'+b['id'],'/api/memories/'+memory['id']+'?script='+b['id']]:
                with opener.open(f'http://127.0.0.1:{api.server_port}'+path) as response:requests.append(json.dumps(json.load(response),ensure_ascii=False))
            for r in requests:
                self.assertNotIn(marker,r);self.assertNotIn('PINE47',r);self.assertNotIn(self.script['id'],r)
        finally:
            for server,t in zip((model,api),threads):server.shutdown();server.server_close();t.join()
            api.agent.pool.shutdown(wait=True)

    def test_dialogue_extracts_pending_only_and_next_script_semantically_uses_confirmed(self):
        run=self.store.create_run(self.script['id'],'review','mock',instruction='这个客户以后都不要焦虑式开场',dialogue=True)
        def complete(provider,system,user,images=None):
            if 'MEMORY_EXTRACT' in system:return json.dumps({'candidates':[{'title':'开头偏好','content':'避免放大受众担忧，以日常场景开场','quote':'这个客户以后都不要焦虑式开场','scope':'project'}]},ensure_ascii=False)
            return review_answer('已理解本次反馈。')
        with patch('agent.Provider.complete',new=complete):self.agent.execute(run['id'],{'api_key':'local-test'})
        pending=self.store.learning_state(self.script['id'])['candidates']
        self.assertEqual(len(pending),1)
        self.assertEqual(self.store.snapshot(self.script['id'],[])['memory_catalog'],[])
        memory=self.store.confirm_candidate(pending[0]['id'],{})
        second=self.store.create_script(self.script['project_id'],self.script['creator_id'],'另一个稿件','你是不是总怕跟不上同龄人？')
        next_run=self.store.create_run(second['id'],'review','mock')
        contexts=[]
        def reviewer(provider,system,user,images=None):
            if 'MEMORY_SELECT' in system:return json.dumps({'ids':[memory['id']]})
            contexts.append(user);return review_answer('这里有制造焦虑的问题，参考已确认经验。')
        with patch('agent.Provider.complete',new=reviewer):self.agent.execute(next_run['id'],{'api_key':'local-test'})
        self.assertIn(memory['content'],contexts[0])
        self.assertEqual(self.store.run(next_run['id'])['status'],'completed')
        selection=[s for s in self.store.run(next_run['id'])['steps'] if s['stage']=='审稿经验检索'][0]
        self.assertEqual(json.loads(selection['content'])['memories'][0]['source']['quote'],'这个客户以后都不要焦虑式开场')

    def test_bad_extraction_does_not_fail_successful_review(self):
        run=self.store.create_run(self.script['id'],'review','mock',instruction='以后先说重点',dialogue=True)
        def complete(provider,system,user,images=None):
            return 'not json' if 'MEMORY_EXTRACT' in system else review_answer('not json')
        with patch('agent.Provider.complete',new=complete):
            self.agent.execute(run['id'],{'api_key':'test'})
        self.assertEqual(self.store.run(run['id'])['status'],'completed')
        learning=self.store.learning_state(self.script['id'])
        self.assertEqual(learning['jobs'][0]['status'],'failed')
        self.assertEqual(learning['candidates'],[])

    def test_selector_cannot_introduce_unknown_memories_and_failure_is_visible(self):
        from learning_ai import select_memories
        catalog=[dict(id='one',title='语气',content='温和自然',scope='project',enabled=True)]
        catalog.extend(dict(id=str(i),title='xyz',content='abc',scope='project',enabled=True) for i in range(8))
        class Provider:
            def complete(self,*args):return '{"ids":["one","foreign"]}'
        result=select_memories(Provider(),catalog,'温和自然','')
        self.assertEqual(result['method'],'文字匹配回退')
        self.assertEqual([x['id'] for x in result['memories']],['one'])
        self.assertTrue(result['notice'])

    def test_global_preference_always_included_even_if_the_selector_omits_it(self):
        from learning_ai import select_memories
        global_rule=dict(id='cta',title='收尾',content='结尾避免邀请评论',scope='personal')
        catalog=[global_rule]+[dict(id=str(i),title='用词',content='简洁',scope='project') for i in range(8)]
        class Provider:
            def complete(self,*args):return '{"ids":[]}'
        self.assertIn(global_rule,select_memories(Provider(),catalog,'整理终稿','')['memories'])

    def test_extractor_validates_all_candidates_before_returning(self):
        from learning_ai import extract_candidates
        class Provider:
            def complete(self,*args):return '{"candidates":[{"title":"x","content":"rule","scope":"personal","quote":"fake quote"}]}'
        with self.assertRaises(ValidationError):extract_candidates(Provider(),{'human_text':'真实改稿要求','changes':''})


if __name__=='__main__':unittest.main()
