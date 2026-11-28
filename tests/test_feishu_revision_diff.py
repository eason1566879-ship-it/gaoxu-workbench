import unittest
from copy import deepcopy

from feishu_revision_diff import plan_revisions


def run(text, **style):
    return {'text_run': dict(content=text, **({'text_element_style':style} if style else {}))}


def tree(*lines):
    nodes = []
    for i,line in enumerate(lines):
        if isinstance(line,dict):
            nodes.append(dict(line,block_id=f'p{i}'))
        else:
            nodes.append(dict(block_id=f'p{i}',text=dict(elements=[run(line)])))
    return [dict(block_id='doc',children=[n['block_id'] for n in nodes]),*nodes]


def text(elements):
    return ''.join(e['text_run']['content'] for e in elements)


class RevisionPlanTests(unittest.TestCase):
    def test_example_marks_only_the_added_words(self):
        raw='今天真的很开心啊'
        new='今天天气正好，真的很开心啊'
        blocks=tree({'text':{'elements':[run('今天',bold=True),run('真的很开心啊',italic=True)]}})
        before=deepcopy(blocks)
        p=plan_revisions('doc',blocks,None,new,raw)
        self.assertEqual(p['mode'],'ready')
        elems=p['requests'][0]['update_text_elements']['elements']
        self.assertEqual(elems,[run('今天',bold=True),run('（天气正好，）',text_color=1),run('真的很开心啊',italic=True)])
        self.assertEqual(text(p['accepted']['p0']),new)
        self.assertEqual(blocks,before)

    def test_replace_delete_and_ordinary_styles(self):
        p=plan_revisions('doc',tree({'text':{'elements':[run('喝水',bold=True),run('果然能令人愉快')]}}),
                         None,'散步能令人愉快','喝水果然能令人愉快')
        elems=p['requests'][0]['update_text_elements']['elements']
        self.assertEqual(elems,[run('喝水',bold=True,strikethrough=True),run('果然',strikethrough=True),
                                run('（散步）',text_color=1),run('能令人愉快')])
        self.assertTrue(all(e['text_run']['content'] for e in elems))

    def test_article_boundaries_metadata_images_and_added_content(self):
        raw=['1.标题：保留前一篇','这就是原稿。','2.标题：湖边散步','达人昵称：小燕','内容：',
             '周末沿着湖边散步。','昨天朋友先到公园。','我在终点等她。','3.标题：保留下一篇','这是另外一篇。']
        blocks=tree(*raw[:7],{'image':{'token':'img'}},*raw[7:])
        draft='标题：湖边散步\n正文：周末沿着湖边散步。\n桥上风很清凉。\n\n喝了口水。\n我在终点等她。\n话题：#周末'
        p=plan_revisions('doc',blocks,2,draft,'\n'.join(raw))
        self.assertEqual(p['mode'],'ready')
        self.assertEqual(p['covered'],['p2','p5','p6','p8'])
        self.assertEqual(text(p['accepted']['p6']),'桥上风很清凉。\n\n喝了口水。')
        self.assertEqual(text(p['accepted']['p8']),'我在终点等她。\n#周末')

    def test_whole_new_paragraph_sits_between_two_unchanged_paragraphs(self):
        raw='早晨一起去买菜\n回家煮了一锅汤'
        new=raw.replace('\n','\n摊主送了我两颗葱\n')
        p=plan_revisions('doc',tree(*raw.splitlines()),None,new,raw)
        self.assertEqual(len(p['requests']),1)
        self.assertEqual(text(p['accepted']['p0']),'早晨一起去买菜\n摊主送了我两颗葱')
        self.assertEqual(p['rows'][0]['segments'][0],{'kind':'equal','text':'早晨一起去买菜'})

    def test_multiline_block_preserves_untouched_whitespace_and_title_label(self):
        raw='达人昵称：晴天\n标题：原稿\n\n内容：今天快乐。\n 明天也快乐。  '
        draft='标题：原稿\n正文：今天很快乐。\n明天也快乐。'
        p=plan_revisions('doc',tree(raw),None,draft,raw)
        self.assertEqual(text(p['accepted']['p0']),raw.replace('今天快乐','今天很快乐'))
        self.assertEqual(p['count'],1)

    def test_plain_body_with_a_trailing_tag_field(self):
        raw='在桥边吃早饭\n然后走路回家\n话题：#清晨'
        new='在桥边慢慢吃早饭\n然后走路回家\n话题：#清晨'
        p=plan_revisions('doc',tree(*raw.splitlines()),None,new,raw)
        self.assertEqual(p['mode'],'ready')
        self.assertEqual(text(p['accepted']['p0']),'在桥边慢慢吃早饭')

    def test_native_formatting_stays_outside_the_selected_article(self):
        raw='1.标题：首篇\n正文：走路\n2.标题：次篇\n正文：散步'
        blocks=tree(*raw.splitlines())
        blocks[1]['text']['elements']=[run('1.标题：首篇',background_color=8)]
        self.assertEqual(plan_revisions('doc',blocks,2,'标题：次篇\n正文：漫步',raw)['mode'],'ready')
        for style in (dict(strikethrough=True),dict(background_color=8)):
            blocks[-1]['text']['elements']=[run('正文：散步',**style)]
            self.assertEqual(plan_revisions('doc',blocks,2,'标题：次篇\n正文：漫步',raw)['mode'],'blocked')

    def test_conflict_and_unsupported_blocks_fail_without_partial_requests(self):
        for blocks in (tree('正文：已被编辑'),tree({'table':{}},'正文：原来'),
                       tree({'text':{'elements':[{'mention_user':{'user_id':'123'}}]}},'正文：原来')):
            p=plan_revisions('doc',blocks,None,'正文：新的','正文：原来')
            self.assertEqual(p['mode'],'blocked')
            self.assertFalse(p['requests'])

    def test_publish_copy_between_brief_and_artwork_tables_keeps_all_candidate_titles(self):
        raw = ['合作产品：书签','初稿：','标题：','我在湖边读书','晴天去阅读角','正文：',
               '周六下午一起读书。','带上书签。','必备：#阅读角 #周末','初稿']
        blocks = tree(*raw, {'table':{'cells':['cell']}}, '封面/配图', {'table':{}})
        frozen = '\n'.join(raw + ['image.png', '封面/配图', '请保留这张照片'])
        draft = '标题：去湖边分享好书\n正文：周日下午一起读书。\n带上书签。\n#阅读角 #分享'
        plan = plan_revisions('doc',blocks,None,draft,frozen)
        self.assertEqual(plan['mode'],'ready',plan['reason'])
        self.assertEqual(set(plan['accepted']),{'p3','p6','p8'})
        self.assertEqual(text(plan['accepted']['p3']),'去湖边分享好书\n我在湖边读书')
        self.assertEqual(plan['rows'][0]['segments'],[dict(kind='insert',text='去湖边分享好书\n'), dict(kind='equal',text=raw[3])])
        self.assertTrue(any(p['kind']=='delete' for p in plan['rows'][1]['segments']))
        self.assertEqual(text(plan['accepted']['p8']), '必备：#阅读角 #分享')
        self.assertIn('2 个备选标题全部保留',plan['notice'])
        for change in ('修改过的正文','不同的话题','封面变动'):
            changed = frozen.replace({'修改过的正文':raw[6],'不同的话题':raw[8],'封面变动':'\n初稿\n'}[change],change)
            self.assertEqual(plan_revisions('doc',blocks,None,draft,changed)['mode'],'blocked')

    def test_opaque_content_inside_body_is_still_protected(self):
        raw = '标题：\n湖边读书\n正文：\n线上订座\n纸质书\n标签：#阅读\n封面/配图'
        blocks = tree('标题：','湖边读书','正文：',{'table':{}},'纸质书','标签：#阅读','封面/配图',{'table':{}})
        p = plan_revisions('doc',blocks,None,'标题：新标题\n正文：新正文\n#阅读',raw)
        self.assertEqual(p['mode'],'blocked')
        self.assertEqual(p['requests'],[])

    def test_only_remaining_active_candidate_is_revised(self):
        options = ['候选甲','候选乙','候选丙','候选丁']
        raw = ['标题：',*options,'正文：','周六来读书','话题：#读书','初稿']
        blocks = tree(*raw,{'table':{}})
        for index in (1,3,4):
            blocks[index+1]['text']['elements'] = [run(raw[index],strikethrough=True)]
        p = plan_revisions('doc',blocks,None,'标题：新标题\n正文：周日来读书\n#读书','\n'.join(raw))
        self.assertEqual(p['mode'],'ready',p['reason'])
        self.assertEqual(set(p['accepted']),{'p2','p6'})
        self.assertEqual(text(p['accepted']['p2']),'新标题')
        self.assertIn('3 个已划掉的备选标题',p['notice'])

    def test_inline_title_label_with_following_candidate_keeps_both(self):
        raw = ['标题：甲稿候选','乙稿候选','正文：','周六来读书。','必备：#读书','封面参考','别改封面文案']
        p = plan_revisions('doc',tree(*raw),None,'标题：阅读角开放啦\n正文：周日来读书。\n#读书','\n'.join(raw))
        self.assertEqual(p['mode'],'ready',p['reason'])
        self.assertEqual(set(p['accepted']),{'p0','p3'})
        self.assertEqual(text(p['accepted']['p0']),'标题：阅读角开放啦\n甲稿候选')

    def test_document_title_from_raw_content_and_unchanged_plan(self):
        nodes=tree('今天去散步')
        nodes[0]['page']={'elements':[run('测试文件')]}
        p=plan_revisions('doc',nodes,None,'今天去散步','测试文件\n今天去散步')
        self.assertEqual(p['mode'],'unchanged')
        self.assertEqual(p['covered'],['p0'])


if __name__ == '__main__':
    unittest.main()
