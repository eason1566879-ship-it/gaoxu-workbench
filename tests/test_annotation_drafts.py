import unittest

from annotation_drafts import draft_changes, scoped_draft_locations


class DraftAnnotationsTest(unittest.TestCase):
    def test_numbered_rewrite_uses_requested_scope_and_stops_at_explanation(self):
        source = ('2.标题：周末骑行\n内容：清晨从小镇出发，沿河骑行。\n'
                  '3.标题：周末野餐\n内容：清晨从小镇出发，到湖畔的柳树下野餐。\n'
                  '4.标题：周末看海\n内容：清晨从小镇出发，乘车去海边。')
        reply = ('## 第3篇改写稿\n**标题**（8字）：柳树下的周末野餐\n**正文**：\n'
                 '清晨从小镇出发，一路走到湖畔的柳树下。\n一起铺开野餐垫吧。\n'
                 '**话题**：#周末野餐\n## 改写说明\n把原来的开场挪了位置。\n'
                 '## 待确认\n当地的公园几点开门？')
        rows, coverage = draft_changes('改写第三篇', reply, source)
        self.assertEqual(2, len(rows))
        self.assertEqual(['周末野餐', '清晨从小镇出发，到湖畔的柳树下野餐。'], [r['recovered'][0] for r in rows])
        self.assertEqual('清晨从小镇出发，一路走到湖畔的柳树下。\n一起铺开野餐垫吧。', rows[1]['note'])
        self.assertEqual(['#周末野餐'], coverage['unmatched_notes'])
        self.assertFalse(coverage['complete'])
        self.assertTrue(all(r['article_number'] == 3 for r in rows))

    def test_multiple_or_conflicting_targets_require_manual_location(self):
        source = '1.标题：一号刊\n2.标题：二号刊\n3.标题：三号刊'
        for instruction in ('改写第1到第3篇', '改写第1、3篇', '改写第二篇', '都改写一下'):
            with self.subTest(instruction=instruction):
                rows, coverage = draft_changes(instruction, '## 第三篇改写稿\n标题：灯火', source)
                self.assertFalse(rows)
                self.assertEqual(['灯火'], coverage['unmatched_notes'])
                self.assertFalse(coverage['complete'])
        rows, _ = draft_changes('改写第三篇', '## 第2篇改写稿\n标题：灯火\n## 第3篇改写稿\n标题：河堤', source)
        self.assertFalse(rows)

    def test_single_rewrite_with_unlabelled_body_and_unanchored_new_lines(self):
        source = '标题：湖边\n\n石桥旁有一间修船铺，窗外晾着渔网。\n回程沿着鹅卵石小路，远远就能看见钟楼。'
        reply = ('## 改写后图文\n**标题：湖上的城镇**\n石桥旁有一间修船铺，木窗外晾着渔网。\n'
                 '今天午餐想吃什么？\n回程沿着鹅卵石小路，过路口就能看见钟楼。\n## 待确认\n里面有停车位吗？')
        rows, coverage = draft_changes('帮我改写', reply, source)
        self.assertEqual(['湖边', '石桥旁有一间修船铺，窗外晾着渔网。', '回程沿着鹅卵石小路，远远就能看见钟楼。'],
                         [r['recovered'][0] for r in rows])
        self.assertEqual(['今天午餐想吃什么？'], coverage['unmatched_notes'])
        self.assertTrue(all(r['article_number'] is None for r in rows))

    def test_existing_text_is_noop_and_explicit_labels_can_anchor_new_wording(self):
        rows, coverage = draft_changes('改写', '标题：散步\n正文：先穿过花园。\n**标签**：#花园',
                                      '标题：散步\n正文：从栅栏出发吧。\n话题：#早晨')
        self.assertEqual(['从栅栏出发吧。', '#早晨'], [r['recovered'][0] for r in rows])
        self.assertTrue(coverage['complete'])
        self.assertEqual([], coverage['unmatched_notes'])

    def test_repeated_source_text_is_not_proposed(self):
        source = '标题：湖畔日记\n带着帆布包沿湖步行。\n带着帆布包沿湖步行。'
        rows, coverage = draft_changes('改写', '## 改写稿\n正文：今天带着帆布包沿湖步行。', source)
        self.assertFalse(rows)
        self.assertEqual(['今天带着帆布包沿湖步行。'], coverage['unmatched_notes'])

    def test_field_on_separate_line_has_correct_quote_and_stable_id(self):
        source = '标题：\n湖畔日记\n正文：原来的正文内容'
        reply = '**标题**：\n周末在湖边\n**正文**：明天一起散步'
        first, _ = draft_changes('改写', reply, source)
        second, _ = draft_changes('改写', reply, source)
        self.assertEqual('湖畔日记', first[0]['recovered'][0])
        self.assertEqual(first, second)
        self.assertEqual(2, len(set(row['id'] for row in first)))

    def test_ordinary_dialogue_does_not_claim_coverage(self):
        self.assertEqual(([], None), draft_changes('这篇的结构如何？', '## 我的看法\n开场有些长。', '正文：旧稿'))
        self.assertEqual(([], None), draft_changes('改写之前先解释', '## 改写思路\n先写开场再写结尾', '正文：旧稿'))

    def test_plain_rewrite_requires_clear_intent_and_strong_correspondence(self):
        source = '码头的修船铺亮着一盏煤油灯。\n一队白鹭掠过河岸的芦苇丛。'
        reply = '码头的修船铺又亮起一盏煤油灯。\n一队白鹭轻轻掠过河岸的芦苇丛。'
        rows, coverage = draft_changes('帮我润色这篇文章', reply, source)
        self.assertEqual(2, len(rows))
        self.assertTrue(coverage['complete'])
        for instruction, response in (
            ('解释一下如何改写', reply), ('帮我润色', '建议：'+reply),
            ('帮我改写', '要保留河岸的芦苇丛吗？'), ('帮我重写', '这是完全无关的事情。'),
            ('可以怎么优化标题？', '**标题**：码头的修船铺'),
        ):
            with self.subTest(instruction=instruction):
                self.assertEqual(([], None), draft_changes(instruction, response, source))

    def test_alternative_drafts_are_not_chosen_automatically(self):
        rows, coverage = draft_changes('改写标题，给两个版本', '## 改写稿\n版本一：亲近自然\n版本二：一起写生', '标题：出游')
        self.assertFalse(rows)
        self.assertFalse(coverage['complete'])

    def test_scope_checks_character_offsets_with_multiple_articles_in_one_live_block(self):
        doc = '2.标题：山居\n门口的石榴树\n3.标题：秋天\n门口的石榴树\n4.标题：收获\n门口的石榴树'
        quote = '门口的石榴树'
        locations = []
        start = doc.find(quote)
        while start >= 0:
            locations.append(dict(block='a', start=start, end=start+len(quote)))
            start = doc.find(quote, start+1)
        row = dict(article_number=3)
        self.assertEqual(locations[1:2], scoped_draft_locations(row, {'a': (doc, [], '')}, locations))
        moved = doc.replace('3.标题', '8.标题')
        self.assertEqual([], scoped_draft_locations(row, {'a': (moved, [], '')}, locations))
        self.assertEqual([], scoped_draft_locations(dict(article_number=None), {'a': (doc, [], '')}, locations))


if __name__ == '__main__':
    unittest.main()
