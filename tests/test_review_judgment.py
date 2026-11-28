import json
import unittest

from review_judgment import judgment_rules, parse_judgment_review


def source(key, kind, text, **meta):
    return dict(id=key, label=kind, kind='material' if kind == 'manuscript' else 'requirement',
                source_type=kind, text=text, review_version_id='v', **meta)


def ref(source_id, quote):
    return dict(source_id=source_id, quote=quote)


def finding(key, observation, action, evidence, basis):
    return dict(id=key, nature='requirement', location='正文', observation=observation,
                action=action, evidence=evidence, basis=basis)


class JudgmentChecks(unittest.TestCase):
    def setUp(self):
        self.sources = [
            source('P', 'project_brief', '不得拉踩竞品\n必带话题：#新款'),
            source('S', 'project_skill', '不得拉踩竞品\n必带话题：#新款'),
            source('B', 'manuscript', '我们肯定比爆款竞品强。', version_id='v')]
        literal = [dict(basis=[ref('P', '必带话题：#新款'), ref('S', '必带话题：#新款')])]
        self.rules = judgment_rules(self.sources, literal)
        self.assertEqual(len(self.rules), 1)

    def parse(self, items, records):
        raw = json.dumps(dict(kind='review', items=items, rule_checks=records))
        return parse_judgment_review(raw, self.rules, self.sources)

    def test_ordinary_answer_and_old_response(self):
        raw = '{"kind":"answer","answer":"建议保留原文口吻。"}'
        self.assertEqual(parse_judgment_review(raw, self.rules, self.sources)[1], [])
        self.assertEqual(parse_judgment_review('{"kind":"review","items":[]}',self.rules,self.sources)[1][0]['status'],
                         'unverified')

    def test_linked_issue_requires_rule_and_current_literal_evidence(self):
        item = finding('1', '负面比较', '改用具体的自身感受', [ref('B','肯定比爆款竞品强')], [ref('S','不得拉踩竞品')])
        check = dict(id=self.rules[0]['id'], status='issue', item_id='1')
        _, rows = self.parse([item],[check])
        self.assertEqual(rows[0]['status'], 'issue')
        self.assertEqual(rows[0]['evidence'][0]['quote'], '肯定比爆款竞品强')
        item['evidence'] = [ref('B','更好')]
        self.assertEqual(self.parse([item],[check])[1][0]['status'], 'unverified')

    def test_observed_only_claims_a_fragment_invalid_or_duplicate_is_unknown(self):
        check = dict(id=self.rules[0]['id'],status='observed',evidence=ref('B','竞品'))
        self.assertEqual(self.parse([],[check])[1][0]['status'], 'observed')
        self.assertEqual(self.parse([],[check,check])[1][0]['status'], 'unverified')
        self.sources[2]['version_id'] = 'old'
        self.assertEqual(self.parse([],[check])[1][0]['status'], 'unverified')

    def test_conflicting_brand_tenure_downgrades_existing_instruction(self):
        rule = '必压卖点：女性液体钙开创者/女性液体钙行业第一/30年专研钙的大品牌，是否出现'
        previous = '在每篇靠前补一句“女性液体钙条开创者、销量第一”，再接29年，排在其它卖点之前。'
        sources = [source('P','project_brief',rule),source('F','confirmed_feedback',previous),
                   source('B','manuscript','做钙29年',version_id='v')]
        item = finding('1','背书不全','请补29年品牌背书',[ref('B','做钙29年')],[ref('F',previous)])
        raw = json.dumps(dict(kind='review',items=[item]))
        envelope, checks = parse_judgment_review(raw,judgment_rules(sources),sources)
        self.assertEqual(len(envelope['items']),1)
        self.assertEqual(envelope['items'][0]['nature'],'uncertain')
        self.assertEqual(checks[0]['status'],'conflict')
        self.assertEqual(envelope['items'][0]['basis'],[ref('P',rule),ref('F',previous)])
        sources[1]['text'] = '说明受访者有29年工作经验。'
        found, checks = parse_judgment_review(raw,judgment_rules(sources),sources)
        self.assertFalse(any(c['status']=='conflict' for c in checks))

    def test_model_reported_conflict_requires_two_actual_requirement_quotes(self):
        prefs = [source('P','project_brief','必须用苹果原味'),source('F','confirmed_feedback','请改为柠檬味。')]
        rules = judgment_rules(prefs)
        item = finding('1','口味口径不一','请核对',[],[ref('P','必须用苹果原味'),ref('F','请改为柠檬味。')])
        check = dict(id=rules[0]['id'],status='conflict',item_id='1',other_basis=ref('F','请改为柠檬味。'))
        def evaluated():
            raw = json.dumps(dict(kind='review',items=[item],rule_checks=[check]))
            return parse_judgment_review(raw,rules,prefs)
        self.assertEqual(evaluated()[0]['items'][0]['nature'], 'uncertain')
        self.assertEqual(evaluated()[1][0]['status'], 'conflict')
        check['other_basis']['quote']='薄荷'
        self.assertEqual(evaluated()[1][0]['status'], 'unverified')


if __name__ == '__main__':
    unittest.main()
