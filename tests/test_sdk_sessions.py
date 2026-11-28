import tempfile
import unittest
import asyncio
import importlib.util
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch
from core import Store


class SDKHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'db.sqlite3',seed=False)
        p=self.store.create_project('project','brief');c=self.store.create_creator(p['id'],'creator')
        self.script=self.store.create_script(p['id'],c['id'],'draft','body')
    def turn(self, text, script=None, fail=False):
        script=script or self.script
        run=self.store.create_run(script['id'],'review','test',instruction=text,dialogue=True)
        self.store.add_step(run['id'],'审核对话','answer:'+text)
        self.store.finish_run(run['id'], 'interrupted' if fail else None)
        return run
    def test_legacy_history_beyond_four_turns_reaches_sdk_without_failed_or_other_script(self):
        for i in range(8):self.turn('turn '+str(i))
        self.turn('failed secret',fail=True)
        other=self.store.create_script(self.script['project_id'],self.script['creator_id'],'other','body')
        self.turn('foreign secret',other)
        run=self.store.create_run(self.script['id'],'review','test',instruction='continue',dialogue=True)
        history=run['snapshot']['conversation']
        self.assertEqual(len(history),8)
        self.assertEqual(history[0]['user'],'turn 0')
        self.assertNotIn('secret',str(history))
        self.assertEqual(run['snapshot']['agent_runtime'],'openai-agents')
    def test_confirmed_boundary_keeps_only_new_discussion(self):
        old=self.turn('before confirmation')
        self.store.confirm_review_opinion(self.script['id'],self.script['current_version_id'],old['id'],'Keep this decision')
        self.turn('after confirmation')
        run=self.store.create_run(self.script['id'],'review','test',instruction='next',dialogue=True)
        self.assertEqual([h['user'] for h in run['snapshot']['conversation']],['after confirmation'])
        self.assertIn('Keep this decision',str(run['snapshot']['review_workflow']))


if __name__=='__main__':unittest.main()


class SDKSessionStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'session.sqlite3'
    def module(self):
        self.assertIsNotNone(importlib.util.find_spec('sdk_sessions'),'SDK local session integration missing')
        import sdk_sessions
        return sdk_sessions
    def binding(self, sid='a', form=None, confirmed=None, history=None):
        return dict(db_path=self.path,snapshot=dict(script=dict(id=sid,project_id='p',content_form_id=form),
            review_workflow=dict(confirmed_opinion=confirmed),conversation=history or []),context='current evidence',instruction='new turn')
    def test_permanent_delete_clears_real_sdk_schema_and_preserves_other_session(self):
        module=self.module();store=Store(self.path,seed=False)
        p=store.create_project('Project');creator=store.create_creator(p['id'],'Creator')
        scripts=[store.create_script(p['id'],creator['id'],name,'Body') for name in ('Erase','Keep')]
        sessions=[]
        async def seed():
            for script in scripts:
                run=store.create_run(script['id'],'review','test',instruction=script['title'],dialogue=True)
                session,info=await module.prepare_session(dict(db_path=self.path,snapshot=run['snapshot']),dict(model='m',base_url='local'),None)
                await session.add_items([dict(role='user',content=script['title'])]);session.close();sessions.append(info['session_id'])
                store.finish_run(run['id'])
        asyncio.run(seed())
        result=store.set_script_lifecycle(scripts[0]['id'],'delete',scripts[0]['current_version_id'],0)
        self.assertTrue(result['space_reclaimed'])
        with store.db() as c:
            for table in ('agent_sessions','agent_messages'):
                self.assertEqual(c.execute(f'SELECT COUNT(*) FROM {table} WHERE session_id=?',(sessions[0],)).fetchone()[0],0)
                self.assertEqual(c.execute(f'SELECT COUNT(*) FROM {table} WHERE session_id=?',(sessions[1],)).fetchone()[0],1)
    def test_persistent_sessions_are_scoped_and_failed_attempts_rebuilt(self):
        module=self.module()
        async def check():
            binding=self.binding(history=[dict(version_number=1,user='old request',assistant='old answer')])
            session,info=await module.prepare_session(binding,dict(model='m',base_url='local'),None)
            await session.add_items([dict(role='user',content='failed attempt')]);session.close()
            resumed,_=await module.prepare_session(binding,dict(model='m',base_url='local'),None)
            self.assertNotIn('failed attempt',str(await resumed.get_items()))
            self.assertIn('old answer',str(await resumed.get_items()));resumed.close()
            for other in [self.binding('b'),self.binding(form='other'),self.binding(confirmed={'id':'confirmation'})]:
                fresh,other_info=await module.prepare_session(other,dict(model='m',base_url='local'),None)
                self.assertNotEqual(info['session_id'],other_info['session_id'])
                self.assertEqual(await fresh.get_items(),[]);fresh.close()
        asyncio.run(check())
    def test_long_history_summary_is_cached_without_losing_recent_turns(self):
        module=self.module()
        history=[dict(version_number=1,user=f'question {i} '+('x'*2000),assistant=f'answer {i} '+('y'*2000)) for i in range(8)]
        async def check():
            summarizer=AsyncMock(return_value=('Historical summary with version labels',{}))
            with patch('sdk_runtime.run_agent',summarizer):
                first,info=await module.prepare_session(self.binding(history=history),dict(model='m',base_url='local'),None)
                items=await first.get_items();first.close()
                self.assertTrue(info['history_summarized'])
                self.assertIn('Historical summary',str(items))
                self.assertIn('question 7',str(items));self.assertNotIn('question 0',str(items))
                calls=summarizer.await_count
                second,info=await module.prepare_session(self.binding(history=history),dict(model='m',base_url='local'),None)
                self.assertEqual(summarizer.await_count,calls)
                self.assertEqual(await second.get_items(),items);second.close()
        asyncio.run(check())
    def test_image_bytes_are_not_kept_in_session_history(self):
        module=self.module()
        async def check():
            session,_=await module.prepare_session(self.binding(),dict(model='m',base_url='local'),None)
            await session.add_items([dict(role='user',content=[dict(type='input_text',text='image question'),dict(type='input_image',image_url='data:image/jpeg;base64,secret-pixels')])])
            self.assertIn('image question',str(await session.get_items()))
            self.assertNotIn('secret-pixels',str(await session.get_items()));session.close()
        asyncio.run(check())

    def test_compaction_keeps_working_draft_and_every_later_edit_verbatim(self):
        module = self.module()
        history = [dict(version_number=1, user='早先的讨论', assistant='a' * 25000),
                   dict(version_number=2, user='整篇重写', assistant='已修改的整篇正文', final_working_copy=True)]
        history += [dict(version_number=2, user=f'修改意见 {i}', assistant=f'替换文案 {i}') for i in range(8)]
        async def check():
            with patch('sdk_runtime.run_agent', AsyncMock(return_value=('旧记录摘要', {}))):
                session, info = await module.prepare_session(self.binding(history=history), dict(model='m', base_url='local'), None)
                try:
                    messages = await session.get_items()
                    self.assertTrue(info['history_summarized'])
                    self.assertIn('本版最近完整修改稿', str(messages))
                    self.assertIn('已修改的整篇正文', str(messages))
                    for i in range(8):
                        self.assertIn(f'替换文案 {i}', str(messages))
                finally:
                    session.close()
        asyncio.run(check())

    def test_history_off_omits_session_summary_and_lookup_tool_without_erasing_old_turns(self):
        module=self.module()
        binding=self.binding(history=[dict(version_number=1,user='Old question',assistant='Original answer')])
        binding['context']=json.dumps(dict(project_brief='Current requirements'))
        async def check():
            config=dict(model='first',base_url='local')
            existing,info=await module.prepare_session(binding,config,None)
            existing.close()
            binding['snapshot']['use_history']=False
            with patch('sdk_runtime.run_agent',new_callable=AsyncMock) as summarizer:
                session,empty=await module.prepare_session(binding,dict(config,model='second'),None)
                self.assertIsNone(session)
                self.assertEqual(empty['history_turns'],0)
                summarizer.assert_not_called()
            self.assertEqual(module.review_tools(binding),[])
            prior=module.ReviewSession(info['session_id'],db_path=self.path)
            self.assertIn('Original answer',str(await prior.get_items()))
            prior.close()
        asyncio.run(check())
