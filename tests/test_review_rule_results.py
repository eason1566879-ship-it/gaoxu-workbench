import copy
import json
import unittest
from unittest.mock import Mock

from review_output import condense_review
from review_verdicts import merge_rule_findings, render_chat_review, render_review


def finding(item_id, location, kind, terms, *, decision='required'):
    evidence = [dict(source_id='body', quote='吃完又容易便秘', label='正文')] if kind == 'forbidden' else []
    basis = [dict(source_id='skill', quote='不得出现便秘', label='项目规则')]
    return dict(id=item_id, nature='requirement', rule_kind=kind, rule_terms=terms,
                decision=decision, observation='命中项目规则', location=location, action='调整相关表述',
                verdict_reason='来自当前项目的逐条检查', verified_evidence=evidence, verified_basis=basis,
                evidence=[dict(source_id=r['source_id'], quote=r['quote']) for r in evidence],
                basis=[dict(source_id=r['source_id'], quote=r['quote']) for r in basis])


class RuleResultsTests(unittest.TestCase):
    def test_grouped_report_and_all_draft_items_survive(self):
        rules = [finding('r'+str(n), '第%d篇'%n, 'required_tags', ['#水果','#秋天']) for n in range(1,6)]
        rules.append(finding('r6', '第4篇', 'forbidden', ['便秘','缓解']))
        result = merge_rule_findings(dict(kind='review', items=[]), rules)
        report = render_chat_review(result)
        self.assertEqual(len(result['items']), 6)
        self.assertEqual(report.count('#水果'), 1)
        self.assertNotIn('【必须修改】', report)
        self.assertEqual(render_chat_review(result, '按优先级列出').count('【必须修改】'), 2)
        self.assertEqual(render_chat_review(result, '按必须修改、需要确认、可选优化区分').count('【必须修改】'), 2)
        self.assertEqual(render_chat_review(result, '不用分级，直接说哪里要改'), report)
        for word in ['便秘','缓解','#秋天','第4篇']:
            self.assertIn(word, report)
        provider = Mock()
        compact, status = condense_review(provider, '5字以内', result, 5)
        self.assertEqual(compact['items'], result['items'])
        provider.complete.assert_not_called()
        self.assertEqual(status['final_chars'], len(render_chat_review(compact)))

    def test_chat_keeps_conflicts_visible_and_detailed_review_keeps_every_opinion(self):
        literal = finding('f', '第2篇', 'forbidden', ['便秘'])
        checked = {k:v for k,v in literal.items() if not k.startswith('rule_')}
        prose = [dict(checked, id=str(i), observation='其他问题'+str(i)) for i in range(4)]
        prose.append(dict(checked,id='conflict',decision='verify',observation='29年与30年存在冲突'))
        result = merge_rule_findings(dict(kind='review',items=prose),[literal])
        report = render_chat_review(result,'再帮我优化一遍',{'conflict'})
        self.assertIn('29年与30年存在冲突', report)
        self.assertIn('另有 3 条意见', report)
        full = render_review(result)
        self.assertEqual(render_chat_review(result,'按严重程度逐项检查'), full)
        detailed = render_chat_review(result,'逐项检查')
        self.assertNotIn('【待核实】', detailed)
        self.assertIn('修改前请先核实', detailed)
        self.assertIn('其他问题3', detailed)
        self.assertIn('其他问题3', full)

    def test_exact_duplicate_combines_without_losing_suggested_edit(self):
        verified = finding('f', '第4篇', 'forbidden', ['便秘'])
        model = {k: v for k, v in verified.items() if not k.startswith('rule_')}
        model.update(id='model', observation='这里有项目禁用词“便秘”', action='删去整句，前后保留原话')
        before = copy.deepcopy(model)
        result = merge_rule_findings(dict(kind='review', items=[model]), [verified])
        self.assertEqual(len(result['items']), 1)
        self.assertEqual(result['items'][0]['related_suggestions'], [before])
        self.assertEqual(model, before)

    def test_distinct_finding_and_colliding_ids_stay_individually_actionable(self):
        verified = finding('same', '第4篇', 'forbidden', ['便秘'])
        model = {k: v for k, v in verified.items() if not k.startswith('rule_')}
        model.update(nature='uncertain', decision='verify', observation='新旧要求存在冲突')
        result = merge_rule_findings(dict(kind='review', items=[model]), [verified])
        self.assertEqual(len({i['id'] for i in result['items']}), 2)
        self.assertIn('【待核实】', render_review(result))

    def test_model_sentence_excerpt_matches_local_longer_paragraph_without_guessing_between_drafts(self):
        words = ['神奇','超能']
        first = finding('r1','第1篇 · 正文 · 第3行','forbidden',words)
        sentence = '每天上班来一杯，神奇又超能。'
        first['verified_evidence'][0]['quote'] = sentence+'隔壁牌子的咖啡都跟刷锅水一样。'
        first['verified_basis'][0]['quote'] = '禁用词：神奇、超能'
        model = {k:copy.deepcopy(v) for k,v in first.items() if not k.startswith('rule_')}
        model.update(id='m',location='正文“'+sentence+'”', observation='同时出现项目禁用词“神奇”“超能”')
        model['verified_evidence'][0]['quote'] = sentence
        review = dict(kind='review',items=[model])
        self.assertEqual(len(merge_rule_findings(review,[first])['items']),1)
        second = dict(first,id='r2',location='第2篇 · 正文 · 第2行')
        self.assertEqual(len(merge_rule_findings(review,[first,second])['items']),3)
        model['verified_basis'].append(dict(source_id='brief',quote='避免贬损竞品',label='项目要求'))
        self.assertEqual(len(merge_rule_findings(review,[first])['items']),2)

    def test_shortening_a_mixed_report_never_sends_literal_checks_to_the_model(self):
        literal = finding('f', '第2篇', 'forbidden', ['便秘'])
        prose = {k:v for k,v in literal.items() if not k.startswith('rule_')}
        prose.update(id='p', nature='style', decision='optional', observation='开场较长。'*100)
        original = merge_rule_findings(dict(kind='review',items=[prose]), [literal])
        provider = Mock()
        provider.complete.return_value = json.dumps(dict(items=[
            dict(id='p', observation='开场较长。', action='删去重复句。', location='第2篇')]))
        result, _ = condense_review(provider,'100字以内',original,100)
        sent = json.loads(provider.complete.call_args.args[1])
        self.assertEqual([row['id'] for row in sent['items']], ['p'])
        self.assertEqual(result['items'][0],literal)
        self.assertEqual(result['items'][1]['action'],'删去重复句。')

    def test_disputed_literal_never_becomes_an_approved_rewrite_from_one_side(self):
        conflict = finding('conflict','项目要求','literal_conflict',['便秘','便秘'],decision='verify')
        proposal = {k:v for k,v in conflict.items() if not k.startswith('rule_')}
        proposal.update(id='edit',decision='required', action='删去便秘这个词', location='结尾')
        result = merge_rule_findings(dict(kind='review',items=[proposal]), [conflict])
        self.assertEqual([i['decision'] for i in result['items']], ['verify'])
        self.assertEqual(result['items'][0]['related_suggestions'],[proposal])

    def test_no_findings_preserve_followup_and_full_review_cannot_be_empty_answer(self):
        reply = dict(kind='answer',answer='本轮未发现问题')
        self.assertEqual(merge_rule_findings(reply, []), reply)
        result = merge_rule_findings(reply, [finding('f','正文','forbidden',['便秘'])])
        self.assertEqual(result['model_answer'], reply['answer'])
        self.assertNotIn('未发现问题', render_review(result))
