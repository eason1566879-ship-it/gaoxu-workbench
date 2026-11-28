import unittest

from annotation_drafts import (article_bounds, final_article_from_history, final_draft_request, final_revision_dialogue,
                               same_numbered_article, whole_draft)
from review_verdicts import dialogue_rewrite


class WholeDraftTest(unittest.TestCase):
    def test_comment_edit_delivers_single_paragraph_as_manuscript_copy(self):
        original = '请在图书馆东门集合。'
        revised = '请在图书馆东门集合。到场后请先签到。'
        for instruction in ('按飞书评论改一下', '按评论改', '根据客户反馈出一版'):
            with self.subTest(instruction=instruction):
                self.assertTrue(dialogue_rewrite(dict(dialogue=True,instruction=instruction), 'review'))
                self.assertEqual(whole_draft(instruction, revised, original)['text'], revised)
        for instruction in ('按评论只改第一句', '分析飞书评论', '先不要按评论改'):
            self.assertIsNone(whole_draft(instruction, revised, original))

    original = '标题：去湖边散步\n内容：清晨从修船铺出发。\n沿着河堤走回家。\n话题：#河堤'
    updated = ('## 改写后图文（保留原来口吻）\n\n**标题**（7字）：湖上的早晨\n\n**正文**：\n'
               '一个人走到修船铺，木窗已经打开。\n\n沿着河堤走回家。\n\n**话题**：#河堤')
    text = '标题：湖上的早晨\n\n正文：\n一个人走到修船铺，木窗已经打开。\n\n沿着河堤走回家。\n\n话题：#河堤'

    def test_single_script_preserves_copy_and_omits_reply_commentary(self):
        for tail in ('## 这一稿动了什么', '## 这次改了什么', '## 两处需要你确认（我不替你编）',
                     '**需要你补的一处**', '如果你需要，我还可以改。'):
            with self.subTest(tail=tail):
                reply = self.updated + '\n\n' + tail + '\n请核实图片出处。'
                draft = whole_draft('帮我把这篇文章改写成小红书风格', reply, self.original)
                self.assertEqual(dict(article=None, heading='建议稿', text=self.text), draft)

    def test_final_copy_after_a_discussion_is_ready_for_writeback(self):
        source = '今天真的很开心啊'
        final = '今天天气正好，真的很开心啊'
        for instruction in ('结合本次对话，整理这篇稿件的最终稿。', '给我沟通完以后的最终版本', '出一份定稿', '按上面的修改意见给我最终版'):
            with self.subTest(instruction=instruction):
                self.assertTrue(dialogue_rewrite(dict(dialogue=True,instruction=instruction), 'review'))
                self.assertEqual(whole_draft(instruction, final, source)['text'], final)
        for discussion in ('最终稿和建议稿的区别是什么？', '先不要整理最终稿', '分析一下最终稿', '给达人的反馈最终版'):
            self.assertFalse(final_draft_request(discussion))

    def test_numbered_optimization_heading_from_existing_conversations(self):
        original = '2.' + self.original + '\n3.' + self.original
        reply = self.updated.replace('改写后图文（保留原来口吻）', '第3篇优化稿')
        self.assertEqual(whole_draft('用小红书风格对第3篇优化',reply,original)['article'],3)
        self.assertIn('沿着河堤走回家。',whole_draft('给个最终版本',reply,original,context_article=3)['text'])
        self.assertIsNone(whole_draft('给个最终版本',reply,original,context_article=2))
        history = [dict(version_id='v1',user='改写第3篇'), dict(version_id='v1',user='标题再短一点')]
        self.assertEqual(final_article_from_history('给我最终版',original,history,'v1'),3)
        self.assertIsNone(final_article_from_history('给我最终版',original,history,'v2'))
        self.assertIsNone(final_article_from_history('给我最终版',original,history+[dict(version_id='v1',user='两篇都看看，第一篇和第二篇')],'v1'))

    def test_numbered_articles_have_one_scope(self):
        body = '1.' + self.original + '\n2.' + self.original + '\n3.' + self.original
        reply = self.updated.replace('改写后图文（保留原来口吻）', '第2篇改写稿')
        draft = whole_draft('用小红书风格改写第二篇', reply, body)
        self.assertEqual(dict(article=2, heading='第2篇 · 建议稿', text=self.text), draft)
        for request in ('改写第三篇', '改写第一到第三篇', '全文重写', '改写第四篇'):
            with self.subTest(request=request):
                self.assertIsNone(whole_draft(request, reply, body))
        self.assertIsNone(whole_draft('改写第二篇', reply, self.original))
        self.assertIsNone(whole_draft('用小红书风格改写', self.updated, self.original + '\n' + self.original))

    def test_renumbered_articles_do_not_inherit_the_previous_selection(self):
        lake = '标题：沿着湖面散步\n正文：清晨从木栈道向西走。'
        hill = '标题：穿过林间小路\n正文：夕阳下从山顶下山。'
        original = '1.' + lake + '\n2.' + hill
        reordered = '1.' + hill + '\n2.' + lake
        self.assertFalse(same_numbered_article(original, reordered, 1))
        history = [dict(version_id='v1', user='改写第1篇')]
        self.assertIsNone(final_article_from_history('整理最终稿', reordered, history, 'v2',
                          lambda _, article: same_numbered_article(original, reordered, article)))

    def test_implicit_rewrite_after_selecting_article_only_in_a_discussion(self):
        body = '2.' + self.original + '\n3.' + self.original
        turns = [dict(version_id='v1', user='看看第3篇', assistant='这里可以更简短。'),
                 dict(version_id='v1', user='这篇不行，再修改一下', assistant=self.updated)]
        view = final_revision_dialogue('整理最终稿', body, turns, 'v1', 3, lambda *_: False)
        self.assertTrue(view[-1]['final_working_copy'])
        self.assertEqual(view[-1]['assistant'], self.text)

    def test_partial_and_discussion_requests_are_not_whole_drafts(self):
        for request in ('帮我改写一下开头', '只改话题', '改写第2段', '帮我改一下标题',
                        '点评一下这篇文章的全文', '解释怎么改写全文', '给我三个版本'):
            with self.subTest(request=request):
                self.assertIsNone(whole_draft(request, self.updated, self.original))
        for reply in ('## 改写稿\n**标题**：只有标题',
                      '## 改写稿\n开头可以更利落。',
                      '标题：新标题\n正文：新开头。',
                      '## 方案一：城市走走\n' + self.updated + '\n方案二：乡村走走\n' + self.updated,
                      self.updated + '\n\n版本二：\n走到别处去吧。'):
            with self.subTest(reply=reply):
                self.assertIsNone(whole_draft('改写这篇稿', reply, self.original))
        self.assertIsNone(whole_draft('帮我润色', '## 改写稿\n在湖边走走。', '去湖边走走。'))

    def test_plain_manuscript_and_markdown_title(self):
        source = '码头的修船铺亮着一盏煤油灯。\n一队白鹭掠过河岸的芦苇丛。'
        revised = '码头的修船铺又亮起一盏煤油灯。\n一队白鹭轻轻掠过河岸的芦苇丛。'
        self.assertEqual(revised, whole_draft('帮我润色这篇文章', revised, source)['text'])
        self.assertIsNone(whole_draft('帮我润色这篇文章', '我认为你写得非常不错。', source))
        reply = '下面是完整稿。\n# 在湖边过周末\n正文：清晨从修船铺出发。\n和朋友在湖边小坐。'
        self.assertEqual('标题：在湖边过周末\n正文：清晨从修船铺出发。\n和朋友在湖边小坐。',
                         whole_draft('全文改写', reply, self.original)['text'])

    def test_followup_requires_trusted_prior_scope_and_complete_copy(self):
        body = '1.' + self.original + '\n2.' + self.original
        prior = whole_draft('改写第二篇', self.updated, body)
        next_reply = self.updated.replace('一个人走到修船铺，木窗已经打开。', '走到修船铺，木窗已经打开。')
        self.assertIsNone(whole_draft('开头短一点', next_reply, body))
        result = whole_draft('开头短一点', next_reply, body, prior)
        self.assertEqual('第2篇 · 建议稿', result['heading'])
        self.assertIn('走到修船铺，木窗已经打开。', result['text'])
        for reply in ('走到修船铺。', '## 改写稿\n标题：湖上的早晨\n正文：去修船铺。',
                      next_reply.replace('改写后图文', '第1篇改写稿'),
                      self.updated.replace('沿着河堤走回家。', '窗户轻轻晃动。')):
            with self.subTest(reply=reply):
                self.assertIsNone(whole_draft('开头短一点', reply, body, prior))
        self.assertIsNone(whole_draft('第1篇的开头短一点', next_reply, body, prior))

    def test_refreshed_source_no_longer_treats_suggestion_heading_as_another_article(self):
        body = '2.' + self.original + '\n第2篇 · 建议稿\n' + self.text + '\n3.' + self.original
        # Unowned duplicate copy is ambiguous; service strips owned sections
        # using its stored block IDs and exact text before passing the snapshot.
        self.assertIsNone(article_bounds(body, 2))
        self.assertEqual('3.' + self.original, body[slice(*article_bounds(body, 3))])
        clean = body.replace('第2篇 · 建议稿\n' + self.text + '\n', '')
        self.assertEqual(2, whole_draft('重写第二篇', self.updated, clean)['article'])


if __name__ == '__main__':
    unittest.main()
