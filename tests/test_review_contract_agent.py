import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import Agent, Provider
from core import Store


class ReviewContractAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'workspace.sqlite3', seed=False)
        project = self.store.create_project('日常图文', '保留达人口吻，不虚构项目硬要求。')
        creator = self.store.create_creator(project['id'], '作者')
        self.script = self.store.create_script(project['id'], creator['id'], '日常', '跟练日常。#安娜')
        self.agent = Agent(self.store)

    def tearDown(self):
        self.agent.pool.shutdown(wait=True)
        self.tmp.cleanup()

    def run_reply(self, reply, instruction='请审核当前稿件', mode='review'):
        run = self.store.create_run(self.script['id'], mode, 'test', [], instruction=instruction, dialogue=mode == 'review')
        with patch.object(Provider, 'complete', return_value=json.dumps(reply, ensure_ascii=False)) as model:
            self.agent.execute(run['id'], {'api_key': ''})
        return self.store.run(run['id']), model.call_count

    def test_unbacked_required_claim_cannot_reach_review_as_mandatory(self):
        reply = dict(kind='review', items=[dict(id='topic', nature='requirement',
            observation='话题与正文的关联尚不清楚', action='确认话题是否相关', location='话题',
            evidence=[dict(source_id='invented-material', quote='#安娜')],
            basis=[dict(source_id='general-template', quote='标签必须与正文一致')])])
        saved, calls = self.run_reply(reply)
        self.assertEqual(saved['status'], 'completed')
        visible = next(step['content'] for step in saved['steps'] if step['stage'] == '审核对话')
        self.assertIn('请先核实', visible)
        self.assertNotIn('【待核实】', visible)
        self.assertNotIn('【必须修改】', visible)
        self.assertNotIn('general-template', visible)
        self.assertEqual(calls, 1)
        self.assertEqual(len(self.store.script(self.script['id'])['versions']), 1)

    def test_feedback_wording_is_shown_as_plain_text_and_ready_to_copy(self):
        saved,calls=self.run_reply(dict(kind='feedback',items=[dict(text='辛苦把封面小字放大一点～',location='封面')]),'整理成一句发给达人的话')
        self.assertEqual((saved['status'],calls),('completed',1))
        self.assertTrue(saved['creator_feedback'])
        self.assertEqual(next(step['content'] for step in saved['steps'] if step['stage']=='审核对话'),'辛苦把封面小字放大一点～')
        following = self.store.create_run(self.script['id'], 'review', 'test', instruction='再短点', dialogue=True)
        self.assertTrue(following['snapshot']['conversation'][-1]['creator_feedback'])
        raw = json.dumps(dict(kind='feedback',items=[dict(text='封面小字请放大～',location='封面')]), ensure_ascii=False)
        with patch.object(Provider, 'complete', return_value=raw) as model:
            self.agent.execute(following['id'], {'api_key': ''})
        self.assertIn('上一轮是可直接发给达人的反馈', model.call_args.args[0])
        self.assertTrue(self.store.run(following['id'])['creator_feedback'])

    def test_ordinary_reply_remains_readable_without_judge_or_json(self):
        saved, calls = self.run_reply(dict(kind='answer', answer='已理解，这轮保留原来的口吻。'), '这轮保留我的口吻')
        self.assertEqual(saved['status'], 'completed')
        visible = next(step['content'] for step in saved['steps'] if step['stage'] == '审核对话')
        self.assertEqual(visible, '已理解，这轮保留原来的口吻。')
        self.assertEqual(calls, 1)

    def test_followup_uses_prior_reply_without_rereading_sources_or_learning(self):
        sid=self.script['id']
        first=self.store.create_run(sid,'review','test',instruction='帮我改写开头',dialogue=True)
        self.store.add_step(first['id'],'审核对话','下班了，去公园走一圈。')
        self.store.finish_run(first['id'])
        with patch.object(self.store,'_cases',side_effect=AssertionError('查了案例库')), \
             patch.object(self.store,'select_style_references',side_effect=AssertionError('查了样稿')):
            follow=self.store.create_run(sid,'review','test',instruction='把开头再短一点',dialogue=True)
        self.assertEqual(follow['snapshot']['reference_scope'],'reply')
        with patch.object(Provider,'complete',autospec=True,return_value='下班去公园。') as model, \
             patch.object(self.store,'create_learning_job',side_effect=AssertionError('调用了后台整理')):
            self.agent.execute(follow['id'],{'api_key':'fixture'})
        binding=model.call_args.args[0].review_binding
        self.assertEqual(len(binding['snapshot']['conversation']),1)
        self.assertIn('公园',binding['snapshot']['conversation'][0]['assistant'])
        self.assertNotIn('跟练日常',binding['context'])
        self.assertNotIn('保留达人口吻',binding['context'])
        self.assertEqual(self.store.run(follow['id'])['status'],'completed')
        self.store.save_case(None,dict(project_id=self.script['project_id'],title='新要求',original='原句',reason='需核实',confirmed=True))
        subsequent=self.store.create_run(sid,'review','test',instruction='再短一点',dialogue=True)
        self.assertEqual(subsequent['snapshot']['reference_scope'],'full')

    def test_source_lookup_reads_only_the_named_library(self):
        sid=self.script['id']
        self.store.save_case(None,dict(project_id=self.script['project_id'],title='案例样例',original='原句',reason='功效',confirmed=True))
        for question,scope,wanted,absent in [
                ('卡审案例里有哪些功效问题？','cases','案例样例','保留达人口吻'),
                ('查一下项目 Brief 里有什么要求','brief','保留达人口吻','案例样例')]:
            with self.subTest(scope=scope):
                run=self.store.create_run(sid,'review','test',instruction=question,dialogue=True)
                self.assertEqual(run['snapshot']['reference_scope'],scope)
                with patch.object(Provider,'complete',autospec=True,return_value='查阅结果') as model:
                    self.agent.execute(run['id'],{'api_key':''})
                context=model.call_args.args[0].review_binding['context']
                self.assertIn(wanted,context)
                self.assertNotIn(absent,context)
                self.assertNotIn('跟练日常',context)
                self.assertEqual(self.store.run(run['id'])['status'],'completed')

    def test_open_ended_followup_gets_a_chat_reply_and_remains_in_the_conversation(self):
        message = '对于产品的设计描述怎么没有了'
        reply = '```text\n上一版漏了包装设计。\n```\n\n【可选优化】可以把原文中的这句补回第二段。'
        sid = self.script['id']
        run = self.store.create_run(sid, 'review', 'test', instruction=message, dialogue=True)
        with patch.object(Provider, 'complete', return_value=reply) as model:
            self.agent.execute(run['id'], {'api_key': ''})
        model.assert_called_once()
        self.assertNotIn('REVIEW_ENVELOPE_JSON', model.call_args.args[0])
        result = self.store.run(run['id'])
        self.assertEqual(result['status'], 'completed', result['error'])
        self.assertTrue(result['dialogue_answer'])
        self.assertFalse(result.get('dialogue_draft'))
        self.assertEqual(self.store.script(sid)['status'], self.script['status'])
        following = self.store.create_run(sid, 'review', 'other', instruction='给我看看那一句', dialogue=True)
        self.assertEqual(following['snapshot']['conversation'][-1]['assistant'], reply)

    def test_chat_understands_mentions_of_review_and_does_not_replay_machine_fragments(self):
        from review_verdicts import recover_dialogue_answer
        snap = dict(dialogue=True, instruction='上轮的审稿意见跟这段有什么关系？')
        for answer in ('<这里补一句> 就是插入位置。', '【必须修改】是你在问的标签。',
                       '```text\n换一段说法。\n```', '{"example":[1,2]}'):
            self.assertEqual(recover_dialogue_answer(answer, snap, 'review'), answer)
        for answer in ('{"kind":"answer","answer":', '```json\n{"kind":"review","items":',
                       '{"kind":"review","items":[]}'):
            self.assertIsNone(recover_dialogue_answer(answer, snap, 'review'))

    def test_saved_prose_with_current_parse_error_is_visible_and_reusable_in_new_turns(self):
        from review_verdicts import REVIEW_PARSE_ERROR
        sid = self.script['id']
        message = '对于产品的设计描述怎么没有了'
        reply = '上一版漏了这一句。\n\n> 撕开之后直接取用。'
        broken = self.store.create_run(sid, 'review', 'test', instruction=message, dialogue=True)['id']
        self.store.add_step(broken, '审稿结构化草稿', reply)
        self.store.finish_run(broken, REVIEW_PARSE_ERROR)
        for item in (self.store.run(broken), self.store.script(sid, compact=True)['runs'][0]):
            self.assertEqual(item['recovered_answer'], reply)
            self.assertTrue(item['dialogue_answer'])
        following = self.store.create_run(sid, 'review', 'other', instruction='好，那就补回去', dialogue=True)
        self.assertEqual(following['snapshot']['conversation'][-1]['assistant'], reply)
        with self.store.db(True) as db:
            db.execute("UPDATE runs SET snapshot=json_remove(snapshot,'$.history_window.include_recovered_chat') WHERE id=?", (following['id'],))
        self.assertEqual(self.store.run(following['id'])['snapshot']['conversation'], [])

    def test_plain_markdown_draft_is_delivered_in_rewrite_chat_only(self):
        raw = '按原来的口吻改了开头。\n\n**标题**：我的通勤日常\n\n**正文**：今天早起了十分钟。'
        run = self.store.create_run(self.script['id'], 'review', 'test', [],
                                    instruction='第一篇文章，优化一下', dialogue=True)
        with patch.object(Provider, 'complete', return_value=raw) as model:
            self.agent.execute(run['id'], {'api_key': ''})
        saved = self.store.run(run['id'])
        self.assertEqual(saved['status'], 'completed', saved['error'])
        steps = {step['stage']:step['content'] for step in saved['steps']}
        self.assertEqual(steps['审核对话'], raw)
        self.assertEqual(json.loads(steps['审稿结构化结果']), dict(kind='answer', answer=raw))
        self.assertIsNone(saved['output_version_id'])
        self.assertEqual(model.call_count, 1)

    def test_style_rewrite_keeps_supported_details_separate_from_uncertain_claims(self):
        run = self.store.create_run(self.script['id'], 'review', 'test', instruction='按照小红书风格重新改一版', dialogue=True)
        with patch.object(Provider, 'complete', return_value='今天跟练结束，我沿着河堤慢慢走回家。') as model:
            self.agent.execute(run['id'], {'api_key': ''})
        model.assert_called_once()
        system = model.call_args.args[0]
        self.assertIn('产品设计、使用方式、使用场景', system)
        self.assertIn('保留可核实的设计事实', system)
        self.assertIn('用户明确要求删减时按其范围处理', system)
        self.assertTrue(self.store.run(run['id'])['dialogue_draft'])

    def test_rewrite_uses_current_project_case_feedback_in_the_model_request(self):
        pid=self.script['project_id']
        data=dict(project_id=pid,title='跑步场景',original='保证提速',reason='过度承诺',revised='描述当天的配速',trigger_terms=['跑步'],confirmed=True)
        saved=self.store.save_case(None,data)
        self.store.save_case(None,dict(data,enabled=False))
        other=self.store.create_project('另一个项目')
        self.store.save_case(None,dict(data,project_id=other['id']))
        run=self.store.create_run(self.script['id'],'review','test',instruction='帮我按跑步场景重新改一版',dialogue=True)
        with patch.object(Provider,'complete',return_value='今天的跟练结束了。') as model:
            self.agent.execute(run['id'],{'api_key':''})
        self.assertTrue(self.store.run(run['id'])['dialogue_draft'])
        context,_=json.JSONDecoder().raw_decode(model.call_args.args[1])
        self.assertEqual([(c['id'],c['revised']) for c in context['retrieved_cases']],[(saved['id'],'描述当天的配速')])

    def test_short_editorial_corrections_stay_distinct_from_feedback_and_review(self):
        from review_verdicts import dialogue_rewrite
        snap = dict(dialogue=True, version=dict(content='跟练日常。今天也要闪闪发光。'),
                    conversation=[dict(assistant='练完后我沿着河堤回家。大家评论区聊聊。')])
        for request in ('不要评论区聊聊，这营销感觉太重了', '这篇不行，在修改一下', '这篇不行，再改一下',
                        '别改开头，只删最后一句', '请把第二句删掉', '不要今天也要闪闪发光', '不要大家评论区聊聊'):
            with self.subTest(request=request):
                self.assertTrue(dialogue_rewrite(dict(snap, instruction=request), 'review'))
        for request in ('为什么不要写评论区聊聊？', '给达人一条反馈，提醒不要写评论区聊聊',
                        '先不要修改，只列建议', '不要删掉最后一句', '记住，以后都不要写评论区聊聊',
                        '删除飞书评论', '帮我修改一下这条评论', '不要给我建议'):
            with self.subTest(request=request):
                self.assertFalse(dialogue_rewrite(dict(snap, instruction=request), 'review'))
        self.assertFalse(dialogue_rewrite(dict(snap, instruction='删掉最后一句', full_review=True), 'review'))

    def test_correction_uses_latest_copy_from_another_model_and_returns_edited_words(self):
        prior = self.store.create_run(self.script['id'], 'review', 'model-a', [], instruction='改一下开头', dialogue=True)
        self.store.add_step(prior['id'], '审核对话', '跟练结束，我沿着河堤走回家。大家评论区聊聊。')
        self.store.finish_run(prior['id'])
        request = '不要评论区聊聊，这营销感觉太重了'
        run = self.store.create_run(self.script['id'], 'review', 'model-b', [], instruction=request, dialogue=True)
        with patch.object(Provider, 'complete', autospec=True, return_value='跟练结束，我沿着河堤走回家。') as model:
            self.agent.execute(run['id'], {'api_key': ''})
        saved = self.store.run(run['id'])
        self.assertEqual(saved['status'], 'completed', saved['error'])
        model.assert_called_once()
        provider, system, prompt = model.call_args.args[:3]
        history = provider.review_binding['snapshot']['conversation']
        self.assertEqual(history[-1]['assistant'], '跟练结束，我沿着河堤走回家。大家评论区聊聊。')
        self.assertIn('只给改好的对应片段', prompt)
        self.assertIn(request, prompt)
        self.assertNotIn('不自动改写原稿', prompt)
        self.assertNotIn('REVIEW_ENVELOPE_JSON', system)
        self.assertNotIn('"kind":"feedback"', system)
        self.assertTrue(saved['dialogue_draft'])
        self.assertFalse(saved.get('creator_feedback'))
        self.assertEqual(len(self.store.script(self.script['id'])['versions']), 1)

    def test_editing_another_script_applies_the_rule_without_injecting_the_old_manuscript(self):
        source_text = '旧稿独有的体验描述，不应进入下一篇。'
        version = self.store.save_version(self.script['id'], source_text, '开头使用短句。', self.script['current_version_id'])
        job = self.store.create_learning_job('version', version['id'])
        self.store.finish_learning_job(job['id'], [dict(title='短句开头', content='开头使用短句。',
                                                        quote='开头使用短句', scope='project')])
        candidate = self.store.learning_state(self.script['id'])['candidates'][0]
        self.store.confirm_candidate(candidate['id'], {})
        second = self.store.create_script(self.script['project_id'], self.script['creator_id'], '新稿', '今天去跑步。')
        for instruction, wants_quote in [('再修改一下', False), ('这条经验的出处和原话是什么？', True)]:
            with self.subTest(instruction=instruction):
                run = self.store.create_run(second['id'], 'review', 'test', [], instruction=instruction, dialogue=True)
                with patch.object(Provider, 'complete', autospec=True, return_value='{"kind":"answer","answer":"今天去跑步。"}') as model:
                    self.agent.execute(run['id'], {'api_key': ''})
                saved = self.store.run(run['id'])
                self.assertEqual(saved['status'], 'completed', saved['error'])
                binding = model.call_args.args[0].review_binding
                self.assertNotIn(source_text, binding['context'])
                rule, = json.loads(binding['context'])['confirmed_memories']
                self.assertEqual(rule['content'], '开头使用短句。')
                self.assertEqual(rule.get('source_quote'), '开头使用短句' if wants_quote else None)
                self.assertNotIn('source', rule)
                local_recall = next(s['content'] for s in saved['steps'] if s['stage']=='审稿经验检索')
                self.assertIn(source_text, local_recall)

    def test_reading_question_returns_the_model_outline_in_one_call(self):
        raw = '开头写跟练场景，随后展开当天的练习经过，结尾回到个人感受。'
        instruction = '看下这篇文章的主要内容结构'
        self.store.save_skill(None, '发布审核', '检查发布规范。', self.script['project_id'])
        feedback = self.store.new_round(self.script['id'], 'script', first_feedback=dict(text='调整标题。'))
        self.store.seal_round(feedback['id'], 1)
        run = self.store.create_run(self.script['id'], 'review', 'test', instruction=instruction, dialogue=True,
                                    feedback_round_id=feedback['id'])
        with patch.object(Provider, 'complete', return_value=raw) as model:
            self.agent.execute(run['id'], {'api_key': 'local-test'})
        saved = self.store.run(run['id'])
        self.assertEqual(saved['status'], 'completed', saved['error'])
        steps = {step['stage']:step['content'] for step in saved['steps']}
        self.assertEqual(steps['审核对话'], raw)
        self.assertEqual(json.loads(steps['审稿结构化结果']), dict(kind='answer', answer=raw))
        self.assertNotIn('审稿分级核验', steps)
        self.assertNotIn('项目规则核对', steps)
        self.assertNotIn('逐项反馈复核', steps)
        self.assertEqual(self.store.learning_state(self.script['id'])['jobs'], [])
        self.assertIsNone(saved['output_version_id'])
        model.assert_called_once()
        self.assertNotIn('REVIEW_ENVELOPE_JSON', model.call_args.args[0])
        self.assertIn('跟练日常', model.call_args.args[1])
        self.assertIn(instruction, model.call_args.args[1])

    def test_memory_off_omits_recall_and_learning_but_keeps_same_script_conversation(self):
        prior=self.store.create_run(self.script['id'],'review','old-model',instruction='上一轮讨论开头',dialogue=True)
        self.store.add_step(prior['id'],'审核对话','已讨论开头')
        self.store.finish_run(prior['id'])
        with patch.object(self.store,'_memories',side_effect=AssertionError('读了经验库')), \
             patch.object(self.store,'select_style_references',side_effect=AssertionError('读了风格样稿')), \
             patch.object(self.store,'_search_cases',side_effect=AssertionError('检索了案例')):
            run=self.store.create_run(self.script['id'],'review','new-model',instruction='请审核结构',dialogue=True,
                                      use_project_memory=False)
        self.assertIn('已讨论开头',str(run['snapshot']['conversation']))
        self.assertTrue(run['snapshot']['project']['brief'])
        with patch('agent.select_memories',side_effect=AssertionError('调用经验选择')), \
             patch.object(Provider,'complete',return_value='{"kind":"review","items":[]}'):
            self.agent.execute(run['id'],dict(api_key='test-only'))
        saved=self.store.run(run['id'])
        self.assertEqual(saved['status'],'completed',saved['error'])
        for step in saved['steps']:
            self.assertNotIn(step['stage'],('项目案例检索','审稿经验检索','风格参考','认可样稿未匹配'))
        self.assertEqual(self.store.learning_state(self.script['id'])['jobs'],[])

    def test_reading_answers_and_formal_tasks_are_distinguished(self):
        from review_verdicts import dialogue_reading, recover_dialogue_answer
        snap = dict(dialogue=True, instruction='这篇主要讲了什么？')
        for instruction in ('这篇主要讲了什么？', '梳理一下段落结构', '文章分为哪几个部分？',
                            '用两句话概括这篇稿子', '只讲主要内容，不用给修改建议', '这句话是什么意思',
                            '帮我梳理一下结构，不用分级', '这篇的核心内容是什么？'):
            with self.subTest(instruction=instruction):
                self.assertTrue(dialogue_reading(dict(snap, instruction=instruction), 'review'))
        for instruction in ('帮我看看这篇稿', '分析结构是否合理', '概括主要内容，再提修改建议',
                            '审阅结构', '复核文章结构', '总结给达人的反馈', '帮我润色这段',
                            '看下内容结构，以后每篇都按这个方式总结'):
            with self.subTest(instruction=instruction):
                self.assertFalse(dialogue_reading(dict(snap, instruction=instruction), 'review'))
        for flag in ('full_review', 'context_erased', 'legacy_private_reply'):
            self.assertFalse(dialogue_reading(dict(snap, **{flag:True}), 'review'))
        self.assertFalse(dialogue_reading(snap, 'pipeline'))
        self.assertFalse(dialogue_reading(dict(snap, dialogue=False), 'review'))
        for raw in ('```markdown\n先写场景，再讲感受。\n```', '{"kind":"answer","answer":"先写场景，再讲感受。"}'):
            self.assertEqual(recover_dialogue_answer(raw, snap, 'review'), '先写场景，再讲感受。')
        for raw in ('【必须修改】请换个开头', '{"kind":"review","items":[]}', '{"kind":"answer","answer":'):
            self.assertIsNone(recover_dialogue_answer(raw, snap, 'review'))

    def test_plain_draft_recovery_excludes_formal_reviews_and_broken_json(self):
        from review_verdicts import recover_dialogue_answer
        snap = dict(dialogue=True, instruction='把第一篇润色一下')
        self.assertIsNone(recover_dialogue_answer('【必须修改】请删除原句', snap, 'review'))
        self.assertIsNone(recover_dialogue_answer('{"kind":"review","items":[', snap, 'review'))
        self.assertIsNone(recover_dialogue_answer('一段普通正文', dict(snap, full_review=True), 'review'))
        self.assertIsNone(recover_dialogue_answer('一段普通正文', dict(snap, instruction='请审核全文'), 'review'))
        self.assertIsNone(recover_dialogue_answer('一段普通正文', snap, 'pipeline'))

    def test_unverified_findings_do_not_generate_an_automatic_rewrite(self):
        reply = dict(kind='review', items=[dict(id='topic', nature='uncertain',
            observation='话题关联尚不清楚', action='删除安娜话题', location='话题', evidence=[], basis=[])])
        saved, calls = self.run_reply(reply, mode='pipeline')
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual(calls, 1)
        self.assertIsNone(saved['output_version_id'])
        self.assertEqual(len(self.store.script(self.script['id'])['versions']), 1)

    def test_an_ordinary_answer_is_not_an_unverified_pipeline_edit_instruction(self):
        saved, calls = self.run_reply(dict(kind='answer', answer='资料不足，先保留原稿。'), mode='pipeline')
        self.assertEqual(saved['status'], 'completed')
        self.assertEqual(calls, 1)
        self.assertIsNone(saved['output_version_id'])

    def test_mixed_review_only_sends_actionable_findings_to_the_rewriter(self):
        items = [dict(id='topic', nature='uncertain', observation='话题关联尚不清楚',
                      action='删除安娜话题', location='话题', evidence=[], basis=[]),
                 dict(id='style', nature='style', observation='句子可以更顺',
                      action='调整开场语序', location='开场', evidence=[], basis=[])]
        run = self.store.create_run(self.script['id'], 'pipeline', 'test', [], instruction='审核并润色')
        calls = []
        def complete(provider, system, prompt, images=None):
            calls.append(prompt)
            if 'REVIEW_ENVELOPE_JSON' in system:
                return json.dumps(dict(kind='review', items=items), ensure_ascii=False)
            if '只输出完整改写后' in prompt:
                self.assertNotIn('删除安娜话题', prompt)
                self.assertIn('调整开场语序', prompt)
                return '今天跟练。#安娜'
            return '已保留待核实的原内容。'
        with patch.object(Provider, 'complete', complete):
            self.agent.execute(run['id'], {'api_key': ''})
        self.assertEqual(self.store.run(run['id'])['status'], 'completed')
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.store.script(self.script['id'])['versions'][-1]['content'], '今天跟练。#安娜')

    def test_full_review_checks_only_selected_project_skills(self):
        project_id = self.script['project_id']
        for number in range(13):
            self.store.save_skill(None, f'规则 {number}', f'禁用词：无关词{number}', project_id)
        chosen=self.store.save_skill(None, '文稿规则', '禁用词：跟练\n必带话题：#打卡', project_id)
        self.store.save_skill(None, '别的项目', '禁用词：日常', self.store.create_project('其他')['id'])
        self.store.save_skill(None, '通用方法', '禁用词：安娜')
        run = self.store.create_run(self.script['id'], 'review', 'test', [chosen['id']], instruction='开始审稿',
                                    dialogue=True, full_review=True)
        with patch.object(Provider, 'complete', return_value=json.dumps(dict(kind='answer', answer='已读。'))):
            self.agent.execute(run['id'], {'api_key': ''})
        result = self.store.run(run['id'])
        self.assertEqual(result['status'], 'completed', result['error'])
        steps = {step['stage']:step['content'] for step in result['steps']}
        checked = {c['term']:c['status'] for c in json.loads(steps['项目规则核对'])['literal']}
        self.assertEqual(len(checked), 2)
        self.assertEqual(checked['跟练'], 'hit')
        self.assertEqual(checked['#打卡'], 'missing')
        self.assertNotIn('日常', checked)
        self.assertNotIn('安娜', checked)
        self.assertIn('#打卡', steps['审核对话'])
        self.assertIn('跟练', steps['审核对话'])


if __name__ == '__main__':
    unittest.main()
