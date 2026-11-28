import tempfile
import unittest
import json
import threading
import urllib.request
from pathlib import Path
from unittest.mock import patch
from core import Store
from domain import Conflict


class ExplicitMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db',seed=False)
        self.project=self.store.create_project('项目');self.creator=self.store.create_creator(self.project['id'],'达人')
        self.form=self.store.create_content_form(self.project['id'],'生活分享','自然口吻')
        self.script=self.store.create_script(self.project['id'],self.creator['id'],'稿件','正文',content_form_id=self.form['id'])
    def tearDown(self):self.tmp.cleanup()
    def job(self,text):
        run=self.store.create_run(self.script['id'],'review','test',instruction=text,dialogue=True)
        self.store.finish_run(run['id']);job=self.store.create_learning_job('run',run['id']);self.store.claim_learning_job(job['id'])
        return job
    def test_explicit_project_rule_is_saved_verbatim_and_undoable(self):
        job=self.job('记住，以后这个项目都不要焦虑开场')
        self.assertTrue(self.store.save_explicit_memory(job['id']))
        state=self.store.learning_state(self.script['id']);self.assertEqual(state['candidates'],[])
        memory=state['memories'][0];self.assertEqual(memory['scope'],'project')
        self.assertEqual(memory['content'],'以后这个项目都不要焦虑开场')
        receipt=state['receipts'][0];self.assertTrue(receipt['can_undo'])
        self.store.undo_explicit_memory(receipt['id'])
        self.assertEqual(self.store.snapshot(self.script['id'],[])['memory_catalog'],[])
        self.assertEqual(self.store.learning_state(self.script['id'])['receipts'][0]['status'],'undone')
    def test_question_negation_temporary_and_quoted_commands_are_not_auto_saved(self):
        for text in ['需要记住这个规则吗？','不要记住：以后都用短句','记住，这篇先把开头缩短','他说“记住，以后都这样写”','记住，以后都这样写','记住，以后其他项目也照这个写','记住，以后不要重复问我，要不要记住？']:
            with self.subTest(text=text):self.assertFalse(self.store.save_explicit_memory(self.job(text)['id']))
        self.assertEqual(self.store.learning_state(self.script['id'])['memories'],[])
    def test_direct_rule_does_not_require_the_word_future(self):
        self.assertTrue(self.store.save_explicit_memory(self.job('请记住：保留达人原本口吻')['id']))
        memory=self.store.learning_state(self.script['id'])['memories'][0]
        self.assertEqual(memory['content'],'保留达人原本口吻');self.assertEqual(memory['scope'],'content_form')

    def test_negative_sharing_is_local_in_new_and_historical_commands(self):
        from explicit_memory import explicit_memory_request
        for rule in ['不要跨项目复用，只给这个客户保留内部色号 PINE47。','不能用于所有项目，沿用内部色号','跨项目复用需先同意，保留内部色号','所有项目以外，仅限当前客户使用']:
            with self.subTest(rule=rule):
                request=explicit_memory_request('记住，'+rule,{})
                self.assertNotEqual((request or {}).get('scope'),'personal')
        self.assertEqual(explicit_memory_request('记住，所有项目都不要用焦虑开场。',{})['scope'],'personal')
        rule='所有项目的脚本都不要用“评论区聊聊”这类引导。'
        self.assertEqual(explicit_memory_request('记住，'+rule,{})['scope'],'personal')
        self.assertEqual(explicit_memory_request('记住，'+rule,{})['content'],rule)
        self.assertIsNone(explicit_memory_request('记住，“所有项目都不要用焦虑开场。”',{}))
        text='记住，不要跨项目复用，只给这个客户保留内部色号 PINE47。'
        self.store.save_explicit_memory(self.job(text)['id'])
        state=self.store.learning_state(self.script['id']);m=state['memories'][0]
        self.assertEqual(m['scope'],'project')
        with self.store.db(True) as c:
            c.execute("UPDATE learned_memories SET scope='personal',project_id=NULL WHERE id=?",(m['id'],))
        p=self.store.create_project('其他客户');creator=self.store.create_creator(p['id'],'作者')
        other=self.store.create_script(p['id'],creator['id'],'乙稿','正文')
        self.assertEqual(self.store.snapshot(other['id'])['memory_catalog'],[])
        self.assertEqual(self.store.learning_state(self.script['id'])['memories'][0]['scope'],'project')
    def test_default_form_scope_uses_source_even_if_script_moved(self):
        job=self.job('请记住：以后开场保留生活细节')
        other=self.store.create_content_form(self.project['id'],'测评','')
        self.store.assign_content_form(self.script['id'],other['id'],self.script['current_version_id'])
        self.store.save_explicit_memory(job['id'])
        self.assertEqual(self.store.snapshot(self.script['id'],[])['memory_catalog'],[])
        with self.store.db() as c:memory=self.store._memories(c)[0]
        self.assertEqual(memory['content_form_id'],self.form['id'])
    def test_duplicate_does_not_offer_undo_of_preexisting_memory(self):
        text='记住，以后这个项目都不要焦虑开场'
        self.store.save_explicit_memory(self.job(text)['id']);self.store.save_explicit_memory(self.job(text)['id'])
        state=self.store.learning_state(self.script['id']);self.assertEqual(len(state['memories']),1)
        duplicate=next(r for r in state['receipts'] if r['status']=='existing');self.assertFalse(duplicate['can_undo'])
        with self.assertRaises(Conflict):self.store.undo_explicit_memory(duplicate['id'])
    def test_undo_does_not_clobber_later_edit(self):
        self.store.save_explicit_memory(self.job('记住，以后这个项目都不要焦虑开场')['id'])
        state=self.store.learning_state(self.script['id']);m=state['memories'][0]
        self.store.update_memory(m['id'],dict(base_version_id=m['version_id'],content='后来修改的规则'))
        with self.assertRaises(Conflict):self.store.undo_explicit_memory(state['receipts'][0]['id'])
    def test_explicit_learning_avoids_an_extra_model_call(self):
        from agent import Agent
        job=self.job('记住，以后这个项目都不要焦虑开场')
        # Agent owns claiming jobs; return this fixture to queued state.
        with self.store.db(True) as c:c.execute("UPDATE learning_jobs SET status='queued' WHERE id=?",(job['id'],))
        agent=Agent(self.store)
        try:
            with patch('agent.extract_candidates',side_effect=AssertionError('No extraction model needed')):agent.execute_learning(job['id'],{})
            self.assertEqual(self.store.learning_job(job['id'])['status'],'completed')
            self.assertEqual(len(self.store.learning_state(self.script['id'])['memories']),1)
        finally:agent.pool.shutdown()
    def test_explicit_memory_survives_model_failure_and_is_scoped(self):
        from agent import Agent
        run=self.store.create_run(self.script['id'],'review','test',instruction='记住，以后这个项目都不要焦虑开场',dialogue=True)
        agent=Agent(self.store)
        try:
            with patch('agent.Provider.complete',side_effect=RuntimeError('model unavailable')):agent.execute(run['id'],{'api_key':'test'})
            self.assertEqual(self.store.run(run['id'])['status'],'failed')
            state=self.store.learning_state(self.script['id'])
            self.assertEqual(len(state['receipts']),1);self.assertEqual(len(state['memories']),1)
            other=self.store.create_project('另一项目');creator=self.store.create_creator(other['id'],'另一达人')
            script=self.store.create_script(other['id'],creator['id'],'其他稿','正文')
            self.assertEqual(self.store.snapshot(script['id'],[])['memory_catalog'],[])
        finally:agent.pool.shutdown()
    def test_reactivate_then_undo_restores_disabled_state_and_survives_reopen(self):
        text='记住，以后这个项目都不要焦虑开场'
        self.store.save_explicit_memory(self.job(text)['id']);state=self.store.learning_state(self.script['id'])
        self.store.undo_explicit_memory(state['receipts'][0]['id'])
        self.store.save_explicit_memory(self.job(text)['id'])
        reopened=Store(self.store.path,seed=False);state=reopened.learning_state(self.script['id'])
        self.assertTrue(state['memories'][0]['enabled'])
        receipt=next(r for r in state['receipts'] if r['can_undo']);reopened.undo_explicit_memory(receipt['id'])
        self.assertFalse(reopened.learning_state(self.script['id'])['memories'][0]['enabled'])
    def test_receipt_and_undo_are_available_through_the_workbench_api(self):
        from server import make_server
        server=make_server(0,Path(self.tmp.name),seed=False)
        server.store=self.store;server.agent.store=self.store
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def request(path,data=None):
            req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}'+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json','X-Workbench-Token':server.token})
            with opener.open(req) as response:return json.load(response)
        try:
            self.store.save_explicit_memory(self.job('记住，以后这个项目都不要焦虑开场')['id'])
            state=request('/api/learning?script='+self.script['id'])
            request('/api/memories/undo',dict(receipt_id=state['receipts'][0]['id']))
            self.assertEqual(request('/api/learning?script='+self.script['id'])['receipts'][0]['status'],'undone')
        finally:server.shutdown();server.server_close();server.agent.pool.shutdown();thread.join()


if __name__=='__main__':unittest.main()
