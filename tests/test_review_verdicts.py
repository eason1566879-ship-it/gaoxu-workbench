import copy
import json
import unittest

from domain import ValidationError
try:
    from review_verdicts import parse_review, assess_review, render_review
except ImportError:
    parse_review = assess_review = render_review = None


class Judge:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def complete(self, system, prompt, images=None):
        self.calls.append((system, json.loads(prompt), images))
        if self.error:
            raise self.error
        return self.result if isinstance(self.result, str) else json.dumps(self.result, ensure_ascii=False)


def ref(source_id, quote):
    return dict(source_id=source_id, quote=quote)


def issue(item_id='brand', nature='requirement', evidence=None, basis=None):
    return dict(id=item_id, nature=nature, observation='正文没有写完整产品名', action='补充完整产品名',
                location='正文', evidence=evidence if evidence is not None else [ref('body', '今天喝了小粉条')],
                basis=basis if basis is not None else [ref('brief', '必须保留产品完整名称：迪巧小粉条')])


class ReviewVerdictsTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(assess_review, '结构化来源验证尚未实现')
        self.sources = [
            dict(id='body', kind='material', text='今天喝了小粉条，每盒30条。', label='正文',
                 version_id='v2', review_version_id='v2'),
            dict(id='brief', kind='requirement', text='本项目必须保留产品完整名称：迪巧小粉条。',
                 label='项目 Brief', stage='script', applicability='当前初稿'),
            dict(id='approved', kind='material', text='每盒20条。', label='已确认产品信息',
                 source_type='approved_script', version_id='v1', review_version_id='v2'),
        ]

    def parsed(self, items):
        return parse_review(json.dumps(dict(kind='review', items=items), ensure_ascii=False))

    def test_answer_is_plain_and_review_labels_cannot_bypass_validation(self):
        answer = parse_review('{"kind":"answer","answer":"必须修改表示已有明确依据，并非主观建议。"}')
        judge = Judge(error=AssertionError('ordinary answers do not need judging'))
        validated, audit = assess_review(answer, self.sources, judge)
        self.assertEqual(render_review(validated), '必须修改表示已有明确依据，并非主观建议。')
        self.assertFalse(audit['judge_called'])
        for text in ('【必须修改】删标签', '**必须修改**：删标签', '1. 必须修改：删标签',
                     '**1.【必须修改】** 删除标签', '- **【必须修改】** 删除标签', '[待核实]卖点'):
            with self.subTest(text=text), self.assertRaises(ValidationError):
                parse_review(json.dumps(dict(kind='answer', answer=text)))

    def test_answer_can_explain_a_quoted_grade_inside_an_ordinary_sentence(self):
        text = '这里的【必须修改】指有明确依据，并非要求你修改。'
        answer = parse_review(json.dumps(dict(kind='answer', answer=text), ensure_ascii=False))
        judge = Judge(error=AssertionError('explanations must not invoke a review judge'))
        validated, audit = assess_review(answer, self.sources, judge)
        self.assertEqual(render_review(validated), text)
        self.assertFalse(audit['judge_called'])

    def test_parser_rejects_unstructured_grades_duplicate_ids_and_extra_summary(self):
        values = ['plain review', dict(kind='review', items=[issue(), issue()]),
                  dict(kind='review', items=[dict(issue(), decision='required')]),
                  dict(kind='review', items=[dict(issue(), nature='required')]),
                  dict(kind='review', items=[dict(issue(), nature=[])]),
                  dict(kind='review', items=[], summary='【必须修改】删标签'),
                  dict(kind='review', items=[dict(issue(), observation='【必须修改】正文')])]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                parse_review(json.dumps(value) if not isinstance(value, str) else value)
        self.assertEqual(self.parsed([]), dict(kind='review', items=[]))

    def test_missing_or_fabricated_requirement_never_becomes_required(self):
        items = [issue('missing', basis=[]), issue('unknown', basis=[ref('generic', '标签必须出现')]),
                 issue('fabricated', basis=[ref('brief', '所有话题必须在正文出现')]),
                 issue('wrong-kind', basis=[ref('body', '今天喝了小粉条')])]
        envelope = self.parsed(items)
        before = copy.deepcopy(envelope)
        judge = Judge(error=AssertionError('invalid sources must not be judged'))
        validated, audit = assess_review(envelope, self.sources, judge)
        self.assertEqual([i['decision'] for i in validated['items']], ['verify'] * 4)
        self.assertEqual([i['action'] for i in validated['items']], [i['action'] for i in items])
        self.assertEqual(envelope, before)
        self.assertFalse(audit['judge_called'])
        self.assertNotIn('【必须修改】', render_review(validated))

    def test_real_requirement_and_direct_fact_conflict_share_one_judge_call(self):
        conflict = issue('count', 'fact_conflict', [ref('body', '每盒30条')], [ref('approved', '每盒20条')])
        conflict.update(observation='正文数量与确认资料不同', action='改为每盒20条')
        envelope = self.parsed([issue(), conflict])
        judge = Judge(dict(items=[dict(id='brand', decision='required', reason='项目明确要求保留全名，正文缺少。'),
                                  dict(id='count', decision='required', reason='30条与已确认20条直接矛盾。')]))
        validated, audit = assess_review(envelope, self.sources, judge)
        self.assertEqual([i['decision'] for i in validated['items']], ['required', 'required'])
        self.assertEqual(len(judge.calls), 1)
        self.assertEqual(audit['judge_status'], 'validated')
        payload = judge.calls[0][1]
        self.assertEqual({s['id'] for s in payload['sources']}, {'body', 'brief', 'approved'})
        self.assertEqual(next(s for s in payload['sources'] if s['id'] == 'brief')['applicability'], '当前初稿')
        self.assertIn('必须保留产品完整名称：迪巧小粉条', render_review(validated))
        self.assertEqual(render_review(validated).count('【必须修改】'), 2)

    def test_existing_quote_is_not_automatically_a_requirement_and_other_natures_stay_scoped(self):
        items = [issue(), issue('style', 'style', basis=[]), issue('missing-data', 'uncertain', basis=[])]
        judge = Judge(dict(items=[dict(id='brand', decision='optional', reason='该段只是表达示例，不能约束此问题。')]))
        validated, audit = assess_review(self.parsed(items), self.sources, judge)
        self.assertEqual([i['decision'] for i in validated['items']], ['optional', 'optional', 'verify'])
        self.assertEqual([i['id'] for i in judge.calls[0][1]['items']], ['brand'])
        self.assertEqual(audit['candidate_ids'], ['brand'])

    def test_incomplete_duplicate_or_unknown_judge_results_leave_all_candidates_unconfirmed(self):
        envelope = self.parsed([issue('a'), issue('b')])
        answers = [dict(items=[dict(id='a', decision='required', reason='有依据')]),
                   dict(items=[dict(id='a', decision='required', reason='有依据')] * 2),
                   dict(items=[dict(id='a', decision='required', reason='有依据'), dict(id='other', decision='required', reason='有依据')]),
                   dict(items=[dict(id='a', decision='required', reason=''), dict(id='b', decision='required', reason='有依据')]),
                   'not json']
        for answer in answers:
            with self.subTest(answer=answer):
                judge = Judge(answer)
                validated, audit = assess_review(envelope, self.sources, judge)
                self.assertEqual([i['decision'] for i in validated['items']], ['verify', 'verify'])
                self.assertEqual(len(judge.calls), 1)
                self.assertEqual(audit['judge_status'], 'invalid_response')

    def test_judge_error_keeps_every_issue_and_does_not_retry(self):
        judge = Judge(error=ValidationError('provider unavailable'))
        validated, audit = assess_review(self.parsed([issue()]), self.sources, judge)
        self.assertEqual(len(judge.calls), 1)
        self.assertEqual(validated['items'][0]['decision'], 'verify')
        self.assertEqual(validated['items'][0]['observation'], '正文没有写完整产品名')
        self.assertEqual(audit['judge_status'], 'failed')

    def test_image_observation_needs_actual_matching_image_and_judge_sees_only_referenced_images(self):
        picture = dict(id='image:1', kind='image', text='', label='配图1')
        item = issue('picture', 'fact_conflict', [ref('body', '每盒30条')], [ref('image:1', '包装显示20条')])
        images = [dict(source_id='image:1', label='配图1', data=b'actual-picture'),
                  dict(source_id='image:2', label='配图2', data=b'unrelated-picture')]
        judge = Judge(dict(items=[dict(id='picture', decision='required', reason='实际图中文字与正文数量相反。')]))
        validated, _ = assess_review(self.parsed([item]), self.sources + [picture], judge, images)
        self.assertEqual(validated['items'][0]['decision'], 'required')
        self.assertEqual(judge.calls[0][2], [images[0]])
        absent = Judge(error=AssertionError('no image must not be judged as visual proof'))
        validated, audit = assess_review(self.parsed([item]), self.sources + [picture], absent, images[1:])
        self.assertEqual(validated['items'][0]['decision'], 'verify')
        self.assertFalse(audit['judge_called'])

    def test_empty_field_is_valid_evidence_only_when_the_catalog_field_is_actually_empty(self):
        sources = [dict(id='title', kind='material', text='', label='标题'),
                   dict(id='rule', kind='requirement', text='本轮必须提交发布标题', label='本轮要求')]
        item = issue('empty', evidence=[ref('title', '')], basis=[ref('rule', '本轮必须提交发布标题')])
        judge = Judge(dict(items=[dict(id='empty', decision='required', reason='明确要求提交，当前标题为空。')]))
        validated, _ = assess_review(self.parsed([item]), sources, judge)
        self.assertEqual(validated['items'][0]['decision'], 'required')
        sources[0]['text'] = '已经有标题'
        absent = Judge(error=AssertionError('an empty quote cannot match nonempty text'))
        validated, audit = assess_review(self.parsed([item]), sources, absent)
        self.assertEqual(validated['items'][0]['decision'], 'verify')
        self.assertFalse(audit['judge_called'])

    def test_old_material_cannot_be_current_evidence_and_identical_quotes_are_not_a_conflict(self):
        items = [issue('old', evidence=[ref('approved', '每盒20条')]),
                 issue('same', 'fact_conflict', [ref('body', '每盒30条')], [ref('body', '每盒30条')])]
        validated, audit = assess_review(self.parsed(items), self.sources, Judge(error=AssertionError('no valid candidates')))
        self.assertEqual([i['decision'] for i in validated['items']], ['verify', 'verify'])
        self.assertFalse(audit['judge_called'])

    def test_two_distinct_quotes_in_the_current_manuscript_can_prove_a_fact_conflict(self):
        sources = [dict(id='body', kind='material', text='参数表写每盒20条，结尾写每盒30条。', label='正文')]
        item = issue('inconsistency', 'fact_conflict', [ref('body', '每盒20条')], [ref('body', '每盒30条')])
        judge = Judge(dict(items=[dict(id='inconsistency', decision='required', reason='同一规格前后直接矛盾。')]))
        validated, audit = assess_review(self.parsed([item]), sources, judge)
        self.assertEqual(validated['items'][0]['decision'], 'required')
        self.assertEqual(audit['judge_status'], 'validated')

    def test_version_id_quote_maps_to_exactly_one_current_manuscript_field(self):
        from review_verdicts import verified_manuscript_refs
        body = dict(self.sources[0], source_id='v2', source_type='manuscript')
        sources = [body, *self.sources[1:]]
        quote = body['text'][:6]
        raw = ref('v2', quote)
        canonical = ref(body['id'], quote)
        judge = Judge(dict(items=[dict(id='brand', decision='verify', reason='需核实。')]))
        envelope, audit = assess_review(self.parsed([issue(evidence=[raw])]), sources, judge)
        self.assertTrue(audit['judge_called'])
        self.assertEqual(judge.calls[0][1]['items'][0]['evidence'], [canonical])
        self.assertEqual(envelope['items'][0]['verified_evidence'], [dict(canonical, label='正文')])
        self.assertEqual(verified_manuscript_refs([raw], sources), [dict(canonical, label='正文')])
        self.assertEqual(verified_manuscript_refs([ref('fabricated', quote), ref('v2', '不存在'),
                                                  ref('v2', ''), ref('v1', '每盒20条')], sources), [])
        self.assertEqual(verified_manuscript_refs([raw], [*sources, dict(body, id='cover')]), [])


if __name__ == '__main__':
    unittest.main()
