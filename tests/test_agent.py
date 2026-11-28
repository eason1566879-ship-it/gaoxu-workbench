import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from core import Store, Conflict, ValidationError
from agent import Agent, Provider, Settings
from tests.review_test_helpers import review_answer, review_opinion


class ProviderHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if data['model'] == 'fail':
            self.send_response(429)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"quota"}}')
            return
        result = '审核报告：开头清晰，产品事实待核实。'
        if 'REVIEW_ENVELOPE_JSON' in data['messages'][0]['content']:
            result = review_opinion(result)
        if '只输出完整改写后' in data['messages'][-1]['content']:
            result = 'AI 改稿后的完整脚本'
        payload = json.dumps({'choices':[{'finish_reason':'stop','message':{'content':result}}], 'usage':{'total_tokens':20}}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(payload)


class AgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), ProviderHandler)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.thread.join()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'db.sqlite3', seed=False)
        p = self.store.create_project('A', '项目 A')
        c = self.store.create_creator(p['id'], '达人', '小红书')
        self.script = self.store.create_script(p['id'], c['id'], '脚本', '原稿')
        self.cfg = dict(base_url=f'http://127.0.0.1:{self.http.server_port}/v1', model='test', api_key='test-only')

    def tearDown(self):
        self.tmp.cleanup()

    def test_real_http_pipeline_keeps_reports_and_appends_version(self):
        run = self.store.create_run(self.script['id'], 'pipeline', 'test')
        Agent(self.store).execute(run['id'], self.cfg)
        detail = self.store.run(run['id'])
        self.assertEqual(detail['status'], 'completed')
        self.assertEqual({s['stage'] for s in detail['steps']}, {
            '项目案例检索', '审稿经验检索', '认可样稿未匹配', '审核覆盖范围', '审核报告',
            'AI 执行信息', 'AI 改稿', '改稿复核', '审稿依据目录', '审稿结构化草稿', '审稿结构化结果', '审稿分级核验',
        })
        self.assertEqual(self.store.script(self.script['id'])['versions'][-1]['content'], 'AI 改稿后的完整脚本')
        self.assertEqual(self.store.script(self.script['id'])['status'], 'reviewed')

    def test_provider_error_is_preserved_without_new_version(self):
        run = self.store.create_run(self.script['id'], 'pipeline', 'fail')
        Agent(self.store).execute(run['id'], dict(self.cfg, model='fail'))
        detail = self.store.run(run['id'])
        self.assertEqual(detail['status'], 'failed')
        self.assertIn('429', detail['error'])
        self.assertEqual(len(self.store.script(self.script['id'])['versions']), 1)

    def test_sheet_pipeline_preserves_coordinates_and_rechecks_the_edited_grid(self):
        package = dict(body='', sheets=[
            dict(name='镜头', start_row=13, start_col=2, rows=[['地点','口播'],['厨房','初稿 https://example.invalid/ref']]),
            dict(name='备注', rows=[['必须保留']],layout=dict(cells={'0,0':dict(color='#ABCDEF')}))])
        version = self.store.save_package(self.script['id'],package,'表格',self.script['current_version_id'])
        run = self.store.create_run(self.script['id'],'pipeline','test')
        calls = []
        def complete(_provider, system, prompt, images=None):
            calls.append(prompt)
            if 'SHEET_EDITS_JSON' in prompt:
                self.assertIn('初稿 [原链接1]',prompt)
                return json.dumps(dict(cell_edits=[dict(sheet=1,cell='C14',before='初稿 [原链接1]',after='修订稿 [原链接1]')]))
            return review_opinion('审核完成') if 'REVIEW_ENVELOPE_JSON' in system else '审核完成'
        with patch.object(Provider,'complete',complete):
            agent = Agent(self.store)
            try: agent.execute(run['id'],dict(self.cfg,api_key=''))
            finally: agent.pool.shutdown(wait=True)
        self.assertEqual(self.store.run(run['id'])['status'],'completed')
        current=self.store.script(self.script['id'])['versions'][-1]['package']
        self.assertEqual(current['sheets'][0]['rows'][1],['厨房','修订稿 https://example.invalid/ref'])
        self.assertEqual(current['sheets'][0]['start_row'],13)
        self.assertEqual(current['sheets'][1],version['package']['sheets'][1])
        self.assertEqual(version['package']['sheets'][0]['rows'][1][1],'初稿 https://example.invalid/ref')
        self.assertIn('C14：修订稿',calls[-1])
        self.assertTrue(all('#ABCDEF' not in prompt for prompt in calls))
        self.assertEqual(current['sheets'][1]['layout']['cells']['0,0']['color'],'#ABCDEF')

    def test_sheet_links_restore_alongside_literal_markers_in_fields_and_grid(self):
        from content import apply_sheet_rewrite,normalise_package,note_for_rewrite,restore_note_fields
        cell='[原链接1] https://grid.invalid/ref [链接已省略]'
        title='[稿件链接1] https://title.invalid/ref'
        package=normalise_package(dict(publish_title=title,sheets=[dict(name='稿',rows=[[cell]])]))
        visible,links=note_for_rewrite(package)
        masked_cell=visible['sheets'][0]['rows'][0][0]
        self.assertEqual(masked_cell,'[原链接1] [原链接2] [链接已省略]')
        self.assertEqual(visible['publish_title'],'[稿件链接1] [稿件链接2]')
        def rewrite(after):
            changes=dict(publish_title='新版 '+visible['publish_title'],
                         cell_edits=[dict(sheet=1,cell='A1',before=masked_cell,after=after)])
            return apply_sheet_rewrite(package,restore_note_fields(visible,links,changes))
        new=rewrite('调整 '+masked_cell)
        self.assertEqual(new['publish_title'],'新版 '+title)
        self.assertEqual(new['sheets'][0]['rows'][0][0],'调整 '+cell)
        for bad in (masked_cell+' [原链接3]',masked_cell.replace('[链接已省略]',''),masked_cell+' [原链接2]'):
            with self.assertRaises(ValidationError):rewrite(bad)

    def test_same_endpoint_and_model_still_detect_changed_sending_capabilities(self):
        from domain import ModelConnectionConflict
        settings=Settings(Path(self.tmp.name)/'settings.json')
        data=dict(base_url='https://provider.invalid/v1',model='same',clear_key=True)
        revision=settings.save(data)['model_revision']
        for change in (dict(vision_enabled=True),dict(transcription_model='new-asr')):
            data.update(change)
            updated=settings.save(data)
            self.assertNotEqual(updated['model_revision'],revision)
            with self.assertRaises(ModelConnectionConflict):
                settings.checked_runtime(dict(expected_model_revision=revision))
            revision=updated['model_revision']

    def test_sheet_pipeline_rejects_mismatched_cell_without_flattening(self):
        self.store.save_package(self.script['id'],dict(sheets=[dict(name='稿',rows=[['原文']])]),'导入',self.script['current_version_id'])
        run = self.store.create_run(self.script['id'],'pipeline','test')
        result = json.dumps(dict(cell_edits=[dict(sheet=1,cell='A1',before='另一版本',after='新文')]))
        with patch.object(Provider,'complete',side_effect=[review_opinion('审核报告'), result]):
            agent=Agent(self.store)
            try: agent.execute(run['id'],dict(self.cfg,api_key=''))
            finally: agent.pool.shutdown(wait=True)
        self.assertEqual(self.store.run(run['id'])['status'],'failed')
        self.assertEqual(len(self.store.script(self.script['id'])['versions']),2)

    def test_xiaohongshu_title_prompt_has_scoped_editorial_default(self):
        instruction = '给2个贴合办公室日常的小红书标题'
        run = self.store.create_run(self.script['id'], 'review', 'test', instruction=instruction, dialogue=True)
        calls = []
        def complete(_provider, system, prompt, images=None):
            calls.append((system, prompt))
            return review_answer('标题建议，仅供人工选择。')
        agent = Agent(self.store)
        try:
            with patch.object(Provider, 'complete', complete):
                agent.execute(run['id'], dict(self.cfg, api_key=''))
        finally:
            agent.pool.shutdown(wait=True)
        self.assertEqual(self.store.run(run['id'])['status'], 'completed')
        self.assertEqual(len(calls), 1)
        system, prompt = calls[0]
        for rule in ('为小红书生成或改写发布标题时', '本轮用户或项目未另定长度', '20字以内（含标点）',
                     '输出前检查并压缩重复信息', '这是编辑默认，不是平台规则', '不得据此把原稿长标题判为违规'):
            self.assertIn(rule, system)
        self.assertIn(instruction, prompt)
        self.assertEqual(len(self.store.script(self.script['id'])['versions']), 1)
        self.assertEqual(self.store.script(self.script['id'])['versions'][0]['content'], '原稿')

    def test_withdrawn_memory_reaches_both_review_contexts_without_new_model_call(self):
        remembered = self.store.create_run(self.script['id'], 'review', 'test',
            instruction='记住，以后这个项目回复末尾加复验完成', dialogue=True)
        self.store.finish_run(remembered['id'])
        job = self.store.create_learning_job('run', remembered['id'])
        self.store.claim_learning_job(job['id'])
        self.store.save_explicit_memory(job['id'])
        receipt = self.store.learning_state(self.script['id'])['receipts'][0]
        self.store.undo_explicit_memory(receipt['id'])
        calls = []

        def complete(provider, system, prompt, images=None):
            # Capture the actual model boundary; SDK dialogue uses its binding,
            # while the non-dialogue review sends context in the prompt.
            context = (provider.review_binding or {}).get('context')
            calls.append(json.loads(context) if context else json.JSONDecoder().raw_decode(prompt)[0])
            return review_answer('没有发现有依据的必改项。')

        agent = Agent(self.store)
        try:
            with patch.object(Provider, 'complete', complete):
                for dialogue in (False, True):
                    run = self.store.create_run(self.script['id'], 'review', 'test',
                        skill_ids=[], instruction='只列最重要的两点', dialogue=dialogue)
                    agent.execute(run['id'], dict(self.cfg, api_key=''))
                    self.assertEqual(self.store.run(run['id'])['status'], 'completed')
        finally:
            agent.pool.shutdown(wait=True)
        self.assertEqual(len(calls), 2)
        for context in calls:
            self.assertEqual(context.get('memory_retractions'), [dict(
                memory_id=receipt['memory_id'], content='以后这个项目回复末尾加复验完成', status='undone')])
            self.assertEqual(context['confirmed_memories'], [])
            self.assertEqual(context['user_instruction'], '只列最重要的两点')
            self.assertEqual(context['note_package']['body'], '原稿')
        self.assertEqual(len(self.store.script(self.script['id'])['versions']), 1)

    def test_general_skill_templates_are_reference_data_and_project_rules_stay_authoritative(self):
        general = self.store.save_skill(None, '通用分析器', '示例：必改标题，补齐六章报告。')
        project = self.store.save_skill(None, '当前项目要求', '本项目必须保留产品完整名称。', self.script['project_id'])
        run = self.store.create_run(self.script['id'], 'review', 'test',
            skill_ids=[general['id'], project['id']], dialogue=True,
            instruction='用通用分析器的方法检查，只列两点，100字以内。')
        # A run must use the chosen revision, even if the library changes.
        self.store.save_skill(general['id'], '通用分析器', '更新后的通用模板')
        calls = []

        def complete(provider, system, prompt, images=None):
            calls.append((system, provider.review_binding))
            return review_answer('未发现有依据的必改问题。')

        agent = Agent(self.store)
        try:
            with patch.object(Provider, 'complete', complete):
                agent.execute(run['id'], dict(self.cfg, api_key=''))
        finally:
            agent.pool.shutdown(wait=True)
        self.assertEqual(self.store.run(run['id'])['status'], 'completed')
        self.assertEqual(len(calls), 1)
        system, binding = calls[0]
        materials = json.loads(binding['context'])
        self.assertNotIn('示例：必改标题，补齐六章报告。', system)
        self.assertIn('本项目必须保留产品完整名称。', system)
        self.assertEqual(materials.get('general_skills'), [dict(
            id=general['id'], name='通用分析器', number=1, content='示例：必改标题，补齐六章报告。')])
        self.assertNotIn('更新后的通用模板', binding['context'])
        self.assertIn('用通用分析器的方法检查，只列两点，100字以内。', binding['instruction'])

    def test_brief_review_contract_does_not_limit_full_pipeline_rewrite(self):
        run = self.store.create_run(self.script['id'], 'pipeline', 'test', skill_ids=[])
        report = '有依据的完整审核意见。' * 50
        rewritten = '保留完整的达人生活场景与叙述。' * 50
        calls = []

        def complete(provider, system, prompt, images=None):
            calls.append((system, prompt))
            return (review_opinion(report), rewritten, '已按当前稿核对。')[len(calls) - 1]

        agent = Agent(self.store)
        try:
            with patch.object(Provider, 'complete', complete):
                agent.execute(run['id'], dict(self.cfg, api_key=''))
        finally:
            agent.pool.shutdown(wait=True)
        result = self.store.run(run['id'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(calls), 3)
        review_system, draft_system, recheck_system = [call[0] for call in calls]
        self.assertNotEqual(review_system, draft_system)
        self.assertTrue(review_system.startswith(draft_system))
        self.assertEqual(draft_system, recheck_system)
        self.assertIn(report, next(step['content'] for step in result['steps'] if step['stage'] == '审核报告'))
        self.assertEqual(self.store.script(self.script['id'])['versions'][-1]['content'], rewritten)

    def test_explicit_reply_limit_condenses_once_without_history_or_images_and_keeps_usage(self):
        instruction = '请给最多三点、400字以内的建议。'
        run = self.store.create_run(self.script['id'], 'review', 'test', skill_ids=[],
                                    instruction=instruction, dialogue=True)
        original = '产品资料尚未提供，请向品牌核实。' * 40
        shorter = '产品资料尚未提供；请向品牌核实。'
        calls = []

        def complete(provider, system, prompt, images=None):
            calls.append((provider, system, prompt, images))
            if len(calls) == 1:
                provider.last_execution = dict(requests=1, history_turns=2, session_id='original-session')
                return review_answer(original)
            self.assertIsNone(provider.review_binding)
            self.assertIsNone(images)
            material = json.loads(prompt)
            self.assertEqual(material['original_reply'], original)
            self.assertEqual(material['user_instruction'], instruction)
            provider.last_execution = dict(requests=1, input_tokens=500, output_tokens=30)
            return shorter

        agent = Agent(self.store)
        try:
            with patch.object(Provider, 'complete', complete):
                agent.execute(run['id'], dict(self.cfg, api_key=''))
        finally:
            agent.pool.shutdown(wait=True)
        result = self.store.run(run['id'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(calls), 2)
        self.assertIsNot(calls[0][0], calls[1][0])
        steps = {step['stage']: step['content'] for step in result['steps']}
        self.assertEqual(steps['审稿原始回复'], original)
        self.assertEqual(steps['审核对话'], shorter)
        self.assertEqual(json.loads(steps['AI 执行信息'])['history_turns'], 2)
        self.assertEqual(json.loads(steps['AI 精简执行信息'])['output_tokens'], 30)
        self.assertEqual(json.loads(steps['审稿精简检查'])['status'], 'within_limit')

    def test_reply_condensing_only_runs_for_an_exceeded_explicit_whole_reply_limit(self):
        from review_output import explicit_reply_limit
        for instruction, expected in [
            ('请把反馈控制在400字以内', 400), ('回复不超过 400 字', 400),
            ('请全面审核', None), ('约400字', None), ('400字左右', None),
            ('每条20字以内', None), ('给2个20字以内的标题', None),
            ('不限字数，详细说明', None), ('不要限制在400字以内', None),
            ('不需要400字以内，展开说', None),
        ]:
            with self.subTest(instruction=instruction):
                self.assertEqual(explicit_reply_limit(instruction), expected)
        agent = Agent(self.store)
        self.addCleanup(agent.pool.shutdown, wait=True)
        for instruction in ('请全面审核', '400字左右', '最多400字'):
            with self.subTest(instruction=instruction):
                run = self.store.create_run(self.script['id'], 'review', 'test', skill_ids=[], instruction=instruction)
                with patch.object(Provider, 'complete', return_value=review_answer('完整意见。' * 20)) as complete:
                    agent.execute(run['id'], dict(self.cfg, api_key=''))
                self.assertEqual(complete.call_count, 1)
                self.assertEqual(self.store.run(run['id'])['status'], 'completed')

    def test_condensing_failure_or_remaining_excess_keeps_full_reply_and_pipeline_draft(self):
        original = '资料待品牌核实。' * 20
        still_long = '资料仍需品牌核实。' * 10
        body = '保留完整正文，不限制改稿篇幅。' * 40
        self.store.save_package(self.script['id'], dict(content_type='image', body='图文原稿'),
                                '图文', self.script['current_version_id'])
        agent = Agent(self.store)
        self.addCleanup(agent.pool.shutdown, wait=True)
        for outcome in ('failed', 'still_over_limit'):
            with self.subTest(outcome=outcome):
                run = self.store.create_run(self.script['id'], 'pipeline', 'test', skill_ids=[], instruction='审核意见不超过80字。')
                calls = []
                final = original if outcome == 'failed' else still_long

                def complete(provider, system, prompt, images=None):
                    calls.append(prompt)
                    if 'REVIEW_CONDENSE' in system:
                        if outcome == 'failed':
                            raise ValidationError('精简连接失败')
                        return json.dumps(dict(items=[dict(id='review-1', observation=still_long,
                            action='调整表达并保留原意', location='')]), ensure_ascii=False)
                    if 'NOTE_PACKAGE_JSON' in prompt:
                        self.assertIn(final, prompt)
                        return json.dumps(dict(publish_title='标题', body=body, cover_text='', tags=[], visual_notes=''))
                    if prompt.startswith('复核改稿'):
                        return '完整改稿已核对。'
                    return review_opinion(original)

                with patch.object(Provider, 'complete', complete):
                    agent.execute(run['id'], dict(self.cfg, api_key=''))
                result = self.store.run(run['id'])
                self.assertEqual(result['status'], 'completed')
                self.assertEqual(len(calls), 4)
                steps = {step['stage']: step['content'] for step in result['steps']}
                self.assertIn(original, steps['审稿原始回复'])
                self.assertIn(final, steps['审核报告'])
                self.assertEqual(json.loads(steps['审稿精简检查'])['status'], outcome)
                self.assertEqual(self.store.script(self.script['id'])['versions'][-1]['package']['body'], body)

    def test_concurrent_manual_edit_preserved_and_ai_draft_kept_in_trace(self):
        run = self.store.create_run(self.script['id'], 'pipeline', 'test')
        self.store.save_version(self.script['id'], '人工抢先修改', '人工', self.script['current_version_id'])
        Agent(self.store).execute(run['id'], self.cfg)
        self.assertEqual(self.store.run(run['id'])['status'], 'failed')
        self.assertEqual(self.store.script(self.script['id'])['versions'][-1]['content'], '人工抢先修改')
        self.assertTrue(any('AI 改稿后的完整脚本' in s['content'] for s in self.store.run(run['id'])['steps']))

    def test_duplicate_run_rejected_and_restart_marks_interrupted(self):
        run = self.store.create_run(self.script['id'], 'review', 'test')
        with self.assertRaises(Conflict):
            self.store.create_run(self.script['id'], 'review', 'test')
        self.store.recover_runs()
        self.assertEqual(self.store.run(run['id'])['status'], 'failed')

    def test_all_round_feedback_and_approved_script_reach_model(self):
        self.store.confirm_delivery(self.script['id'],'script',self.script['current_version_id'],'客户明确确认')
        r=self.store.new_round(self.script['id'],'production')
        a=self.store.add_feedback(r['id'],dict(text='务必去掉 18 秒夸张字幕',location='00:18'))
        b=self.store.add_feedback(r['id'],dict(text='标题需要保留客户指定短语',location='标题'))
        self.store.seal_round(r['id'],2)
        run=self.store.create_run(self.script['id'],'review','test',feedback_round_id=r['id'])
        prompts=[]
        def complete(_provider,system,prompt,images=None):
            prompts.append(prompt)
            if '恰好输出一次' in prompt:return json.dumps(dict(items=[dict(id=i['id'],status='unclear',reason='仍需核对实际画面') for i in (a,b)]))
            return review_answer('审核意见')
        with patch.object(Provider,'complete',complete):Agent(self.store).execute(run['id'],self.cfg)
        self.assertEqual(self.store.run(run['id'])['status'],'completed')
        self.assertTrue(all('务必去掉 18 秒夸张字幕' in p and '标题需要保留客户指定短语' in p and 'approved_script' in p for p in prompts))
        self.assertEqual(self.store.delivery(self.script['id'])['rounds'][0]['items'][0]['status'],'pending')
        self.assertTrue(any(s['stage']=='逐项反馈复核' for s in self.store.run(run['id'])['steps']))

    def test_missing_key_is_explicit_and_settings_never_expose_key(self):
        settings = Settings(Path(self.tmp.name)/'settings.json')
        with self.assertRaises(ValidationError):
            settings.runtime()
        settings.save(dict(self.cfg, api_key='super-secret-for-test'))
        self.assertNotIn('super-secret-for-test', json.dumps(settings.public()))
        self.assertNotIn('super-secret-for-test', settings.path.read_text())
        self.assertEqual(settings.runtime()['api_key'], 'super-secret-for-test')
        if settings.public()['key_storage'] == 'encrypted':
            self.assertEqual(Settings(settings.path).runtime()['api_key'], 'super-secret-for-test')
        else:
            with self.assertRaises(ValidationError):
                Settings(settings.path).runtime()

    @unittest.skipUnless(os.name=='nt' and os.getenv('WORKBENCH_TEST_DPAPI')=='1','Requires normal Windows user profile; opt in with WORKBENCH_TEST_DPAPI=1')
    def test_windows_key_is_encrypted_and_available_after_settings_reopens(self):
        settings=Settings(Path(self.tmp.name)/'persistent-settings.json')
        settings.save(dict(self.cfg,api_key='test-only-persistence-key'))
        self.assertEqual(settings.public()['key_storage'],'encrypted')
        reopened=Settings(settings.path)
        self.assertEqual(reopened.runtime()['api_key'],'test-only-persistence-key')
        self.assertNotIn('test-only-persistence-key',settings.path.read_text())
        subprocess.run([sys.executable,'-c',"import sys; from agent import Settings; assert Settings(sys.argv[1]).runtime()['api_key']=='test-only-persistence-key'",str(settings.path)],check=True,capture_output=True)

    def test_environment_key_is_not_sent_to_new_provider_and_clear_disables_it(self):
        with patch.dict('os.environ', {'WORKBENCH_API_KEY':'environment-secret'}):
            settings = Settings(Path(self.tmp.name)/'settings.json')
            settings.save(dict(base_url='https://api.openai.com/v1', model='test', api_key=''))
            with self.assertRaises(ValidationError):
                settings.save(dict(base_url='https://another.example/v1', model='test', api_key=''))
            settings.save(dict(base_url='https://another.example/v1', model='test', api_key='', clear_key=True))
            self.assertFalse(settings.public()['api_key_set'])
            with self.assertRaises(ValidationError):
                settings.runtime()


if __name__ == '__main__':
    unittest.main()
