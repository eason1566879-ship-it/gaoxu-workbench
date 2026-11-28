import unittest

from review_hard_rules import scan_hard_rules
from review_sources import build_review_sources


def scan(brief, body, *, tags=None, skills=(), title='', **fields):
    project = dict(id='p', brief=brief)
    snapshot = dict(project=project,version=dict(id='v'),script=dict(id='s',project_id='p'))
    package = dict(body=body,publish_title=title,tags=tags or [],**fields)
    return scan_hard_rules(build_review_sources(snapshot,package,skills,[]))


class HardRuleTests(unittest.TestCase):
    def test_every_article_and_exact_tag_are_checked_and_separate_anchors_survive(self):
        brief = '必带话题 tag 齐全（#春茶第一季 #春茶#品牌）\n违禁词：不得出现“治疗、掉秤、便秘、缓解等敏感词语'
        body = '1.标题：青山\n文案一 #春茶第一季#品牌\n2.标题：明月\n太容易便秘\n声称可以缓解症状\n＃春茶'
        copy = dict(id='k',project_id='p',name='审核',content=brief)
        result = scan(brief,body,skills=[copy])
        checks = {c['term']: c for c in result['checks']}
        self.assertEqual(checks['#春茶']['locations'], ['第1篇'])
        self.assertEqual(checks['#春茶第一季']['locations'], ['第2篇'])
        self.assertEqual(checks['#品牌']['locations'], ['第2篇'])
        self.assertEqual(checks['便秘']['locations'], ['第2篇 · 正文 · 第4行'])
        self.assertEqual(checks['治疗']['status'],'pass')
        self.assertEqual(len(checks['便秘']['basis']),2)
        items = result['items']
        self.assertEqual(len(items),4)
        self.assertEqual(len({i['id'] for i in items}),4)
        self.assertTrue(all(i['evidence'] and i['basis'] for i in items))
        absent = next(i for i in items if i['location']=='第2篇')
        self.assertEqual(absent['rule_terms'],['#春茶第一季','#品牌'])
        self.assertEqual(absent['verified_evidence'],[])
        self.assertIn('2.标题：明月',absent['evidence'][0]['quote'])

    def test_qualifiers_and_alternative_tags_are_not_unconditional_requirements(self):
        rules = '任选一个：#青山 #飞鸟\n必带话题：#A 或 #B\n禁用词：出错（仅限封面）\n' \
                '如果是视频，禁用词：白茶\n示例：\n禁用词：绿茶\n1. 新章节\n' \
                '标题禁用词：促销'
        result = scan(rules, '正文中的促销、白茶和绿茶',title='清单')
        self.assertEqual([(c['term'],c['status']) for c in result['checks']], [('促销','pass')])
        self.assertFalse(result['items'])

    def test_keyword_spellings_with_source_scope_and_literal_evidence(self):
        rules = '正文产品全称必须出现「Alpha+ 2.0」\n禁用词：Easy\n封面：\n禁用词：甲'
        result = scan(rules,'Easygo 开场；甲',title='Alpha+ 2.0', cover_text='甲版')
        by_term = {c['term']:c for c in result['checks']}
        self.assertEqual(by_term['Alpha+ 2.0']['status'],'missing')
        self.assertEqual(by_term['Easy']['status'],'pass')
        self.assertEqual(by_term['甲']['locations'],['封面文字'])
        self.assertEqual(result['items'][-1]['verified_evidence'][0]['quote'],'甲版')

    def test_multiline_citations_are_exact_and_shared_tags_are_unassigned(self):
        rules='必带话题：\r\n- #热茶\r\n- #冷茶'
        result = scan(rules,'1.标题：甲\n#冷茶\n2.标题：乙\n',tags=['热茶'])
        by_term = {c['term']:c for c in result['checks']}
        self.assertEqual(by_term['#热茶']['status'],'unverified')
        self.assertEqual(by_term['#冷茶']['locations'],['第2篇'])
        self.assertEqual(by_term['#冷茶']['basis'][0]['quote'],rules)

    def test_no_article_text_does_not_declare_hashtag_missing(self):
        result=scan('必带标签：#晨光','', cover_text='包装正面')
        self.assertEqual(result['checks'][0]['status'],'unverified')
        self.assertFalse(result['items'])

    def test_literal_contradiction_is_a_question_not_two_mandatory_edits(self):
        result = scan('禁用词：登顶\n品牌全称必须出现「登顶茶坊」','新稿')
        self.assertEqual([i['decision'] for i in result['items']],['verify'])
        self.assertEqual({c['status'] for c in result['checks']},{'conflict'})
        self.assertEqual(len(result['items'][0]['verified_basis']),2)
        # A title-only ban allows the required brand name in the body.
        valid = scan('标题禁用词：登顶\n品牌全称必须出现「登顶茶坊」','我常去登顶茶坊',title='茶会')
        self.assertFalse(valid['items'])
