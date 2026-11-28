import copy
import json
import unittest

from domain import ValidationError
from review_verdicts import render_chat_review, render_review
try:
    from review_output import condense_review
except ImportError:
    condense_review = None


class Condenser:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def complete(self, system, prompt, images=None):
        self.calls.append((system, json.loads(prompt), images))
        if self.error:
            raise self.error
        return self.result if isinstance(self.result, str) else json.dumps(self.result, ensure_ascii=False)


class ReviewCondenseContractTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(condense_review, '核验后的审稿结构精简尚未实现')
        self.envelope = dict(kind='review', items=[
            dict(id='dose', nature='uncertain', decision='verify', observation='剂量资料尚未确认。' * 25,
                 action='向品牌核实剂量依据。' * 20, location='产品段',
                 evidence=[dict(source_id='body', quote='500mg')], basis=[],
                 verified_evidence=[dict(source_id='body', quote='500mg', label='正文')], verified_basis=[],
                 verdict_reason='缺少可确认的产品剂量资料。'),
            dict(id='brand', nature='requirement', decision='required', observation='产品完整名称缺失。' * 25,
                 action='补充完整产品名称。' * 20, location='品牌段',
                 evidence=[dict(source_id='body', quote='小粉条')],
                 basis=[dict(source_id='brief', quote='本项目必须写完整名称：迪巧小粉条')],
                 verified_evidence=[dict(source_id='body', quote='小粉条', label='正文')],
                 verified_basis=[dict(source_id='brief', quote='本项目必须写完整名称：迪巧小粉条', label='项目 Brief')],
                 verdict_reason='项目明确要求，与当前缺失有直接对应。'),
        ])
        self.edits = [dict(id='dose', observation='剂量待核实', action='请向品牌确认', location='产品段'),
                      dict(id='brand', observation='产品名缺失', action='补全产品名', location='品牌段')]

    def test_condenser_cannot_promote_grade_or_insert_grade_labels(self):
        for changed in [dict(self.edits[0], decision='required'),
                        dict(self.edits[0], nature='requirement'),
                        dict(self.edits[0], basis=[]),
                        dict(self.edits[0], observation='【必须修改】剂量错误')]:
            with self.subTest(changed=changed):
                model = Condenser(dict(items=[changed, self.edits[1]]))
                result, check = condense_review(model, '400字以内', self.envelope, 400)
                self.assertEqual(result, self.envelope)
                self.assertEqual(result['items'][0]['decision'], 'verify')
                self.assertEqual(check['status'], 'failed')
                self.assertEqual(len(model.calls), 1)

    def test_missing_duplicate_unknown_or_extra_results_preserve_every_original_item(self):
        responses = [dict(items=self.edits[:1]), dict(items=[self.edits[0], self.edits[0]]),
                     dict(items=[self.edits[0], dict(self.edits[1], id='invented')]),
                     dict(items=self.edits, summary='另外必须删掉标题')]
        for response in responses:
            with self.subTest(response=response):
                model = Condenser(response)
                result, check = condense_review(model, '400字以内', self.envelope, 400)
                self.assertEqual(result, self.envelope)
                self.assertEqual(check['final_chars'], len(render_chat_review(self.envelope)))
                self.assertEqual(check['status'], 'failed')

    def test_normal_text_edits_preserve_full_evidence_verdicts_order_and_input(self):
        before = copy.deepcopy(self.envelope)
        model = Condenser(dict(items=list(reversed(self.edits))))
        result, check = condense_review(model, '400字以内', self.envelope, 400)
        self.assertEqual(self.envelope, before)
        self.assertEqual([i['id'] for i in result['items']], ['dose', 'brand'])
        for old, new in zip(before['items'], result['items']):
            for key in old.keys() - {'observation', 'action', 'location'}:
                self.assertEqual(new[key], old[key])
            self.assertIsNot(new['evidence'], old['evidence'])
        self.assertEqual(result['items'][0]['observation'], '剂量待核实')
        self.assertEqual(check['status'], 'within_limit')
        self.assertEqual(check['final_chars'], len(render_chat_review(result)))
        rendered = render_review(result)
        self.assertIn('1.【待核实】', rendered)
        self.assertIn('2.【必须修改】', rendered)
        self.assertIn('本项目必须写完整名称：迪巧小粉条', rendered)
        self.assertEqual(len(model.calls), 1)
        self.assertIsNone(model.calls[0][2])
        self.assertTrue(all(set(item) == {'id', 'observation', 'action', 'location'}
                            for item in model.calls[0][1]['items']))

    def test_failure_and_remaining_excess_never_retry_or_cut_text(self):
        failed = Condenser(error=ValidationError('provider unavailable'))
        result, check = condense_review(failed, '400字以内', self.envelope, 400)
        self.assertEqual(result, self.envelope)
        self.assertEqual(check['status'], 'failed')
        self.assertEqual(len(failed.calls), 1)
        long_edits = [dict(edit, observation='保留完整问题观察。' * 40) for edit in self.edits]
        long_model = Condenser(dict(items=long_edits))
        result, check = condense_review(long_model, '400字以内', self.envelope, 400)
        self.assertEqual(result['items'][0]['observation'], long_edits[0]['observation'])
        self.assertEqual(check['status'], 'still_over_limit')
        self.assertGreater(check['final_chars'], 400)
        self.assertEqual(len(long_model.calls), 1)


if __name__ == '__main__':
    unittest.main()
