import copy
import importlib.util
import unittest


class ReviewSourcesTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = dict(
            script=dict(id='script', project_id='project', creator_id='creator', content_form_id='form'),
            project=dict(id='project', brief='请保留作者口吻。示例只是参考。'),
            creator=dict(id='creator', notes='作者介绍不是产品证据'),
            content_form=dict(id='form', project_id='project', brief='此类内容保留生活场景。'),
            version=dict(id='v2', number=2), instruction='只核对标题与包装是否一致。',
            review_workflow=dict(stage='script', confirmed_opinion=None, feedback_items=[]))
        self.package = dict(body='当前正文', publish_title='当前发布标题', cover_text='封面原文',
                            tags=['日常记录'], transcript='实际音轨转写', subtitles='字幕原文', visual_notes='画面说明')

    def build(self, skills=None, memories=None, **kwargs):
        self.assertIsNotNone(importlib.util.find_spec('review_sources'), 'Current review sources are not implemented')
        from review_sources import build_review_sources
        return build_review_sources(self.snapshot, self.package, skills or [], memories or [], **kwargs)

    def test_current_human_sources_and_manuscript_fields_keep_exact_text_and_version(self):
        skills = [dict(id='skill', version_id='skv2', project_id='project', number=2, name='项目约定', content='标题必须写明产品名称。')]
        memories = [dict(id='memory', version_id='mv2', enabled=True, scope='project', project_id='project',
                         content='最新人工编辑规则', source=dict(quote='旧人工原话', human_text='旧人工原话'))]
        before = copy.deepcopy((self.snapshot, self.package, skills, memories))
        sources = self.build(skills, memories)
        self.assertTrue(all(s.get('review_stage') == 'script' for s in sources))
        requirements = {s['text'] for s in sources if s['kind'] == 'requirement'}
        self.assertEqual(requirements, {'只核对标题与包装是否一致。', '请保留作者口吻。示例只是参考。',
                                       '此类内容保留生活场景。', '标题必须写明产品名称。', '最新人工编辑规则'})
        memory = next(s for s in sources if s['source_type'] == 'memory')
        self.assertEqual(memory['revision_id'], 'mv2')
        self.assertNotIn('旧人工原话', str(sources))
        for field in ('body', 'publish_title', 'cover_text', 'transcript', 'subtitles', 'visual_notes'):
            entry = next(s for s in sources if s.get('source_path') == 'note_package.' + field)
            self.assertEqual((entry['kind'], entry['text'], entry['version_id']), ('material', self.package[field], 'v2'))
        self.assertIn('日常记录', [s['text'] for s in sources if s['kind'] == 'material'])
        self.assertEqual(before, (self.snapshot, self.package, skills, memories))

    def test_attached_word_and_written_brief_are_citable_requirements(self):
        from review_hard_rules import scan_hard_rules
        from review_judgment import judgment_rules
        self.snapshot['project']['brief_file_id'] = 'brand-file'
        self.snapshot['brief_file'] = dict(name='品牌要求.docx', format='docx', sections=[
            dict(location='第 2 段', text='禁用词：免单'),
            dict(location='第 3 段', text='开场必须保留真实体验。')])
        sources = self.build()
        self.assertTrue(any(s['text'] == self.snapshot['project']['brief'] for s in sources))
        paragraphs = [s for s in sources if s['source_type'] == 'project_brief_file']
        self.assertEqual([p['source_id'] for p in paragraphs], ['brand-file'] * 2)
        self.assertEqual(paragraphs[0]['label'], '品牌要求.docx · 第 2 段')
        self.assertNotIn('page', paragraphs[0])
        checks = scan_hard_rules(sources)['checks']
        self.assertEqual(checks[0]['basis'][0]['source_id'], paragraphs[0]['id'])
        self.assertTrue(any(r['source_id'] == paragraphs[1]['id'] for r in judgment_rules(sources, checks)))

    def test_old_and_new_pdf_snapshots_keep_the_same_citation_ids(self):
        self.snapshot['project']['brief_file_id'] = 'pdf-file'
        doc = dict(name='客户要求.pdf', sections=[dict(page=5, text='请保留原图。', ocr=True)])
        self.snapshot['brief_pdf'] = doc
        legacy = next(s for s in self.build() if s['source_type'] == 'project_brief_pdf')
        del self.snapshot['brief_pdf']
        self.snapshot['brief_file'] = dict(doc, format='pdf')
        current = next(s for s in self.build() if s['source_type'] == 'project_brief_pdf')
        self.assertEqual(legacy, current)
        self.assertEqual(current['label'], '客户要求.pdf · 第 5 页')

    def test_general_templates_ai_history_unconfirmed_comments_and_retracted_memory_are_excluded(self):
        self.snapshot['conversation'] = [dict(user='旧问题', assistant='必须加三个话题')]
        self.snapshot['review_workflow'].update(source_comments=[dict(text='未确认评论必须照做', resolved=True)], source_comments_are_confirmed=False)
        self.snapshot['memory_catalog'] = []
        self.snapshot['memory_retractions'] = [dict(memory_id='gone', content='已撤销规则', status='undone')]
        skills = [dict(id='general', project_id=None, content='通用模板必须五点'),
                  dict(id='foreign', project_id='other-project', content='另一项目要求')]
        sources = self.build(skills, [dict(id='gone', enabled=True, scope='project', project_id='project', content='已撤销规则')])
        for forbidden in ('必须加三个话题', '未确认评论必须照做', '已撤销规则', '通用模板必须五点', '另一项目要求'):
            self.assertNotIn(forbidden, str(sources))

    def test_selected_memory_uses_current_catalog_version_and_matching_scope(self):
        current = dict(id='m', version_id='mv2', enabled=True, scope='content_form', project_id='project', content_form_id='form', content='当前记忆')
        self.snapshot['memory_catalog'] = [current,
            dict(id='disabled', enabled=False, scope='project', project_id='project', content='停用记忆'),
            dict(id='foreign-form', enabled=True, scope='content_form', project_id='project', content_form_id='other', content='其他形式记忆'),
            dict(id='foreign-creator', enabled=True, scope='creator', project_id='project', creator_id='other', content='其他达人记忆')]
        selection = [dict(current, version_id='mv1', content='选择时的旧内容'), *self.snapshot['memory_catalog'][1:]]
        memories = [s for s in self.build(memories=selection) if s['source_type'] == 'memory']
        self.assertEqual([(m['text'], m['revision_id']) for m in memories], [('当前记忆', 'mv2')])

    def test_confirmed_feedback_types_and_latest_decisions_control_requirement_sources(self):
        workflow = self.snapshot['review_workflow']
        workflow['confirmed_opinion'] = dict(id='opinion', script_id='script', version_id='v1', revision=2, stage='script')
        workflow['feedback_items'] = [
            dict(id='change', revision_id='r1', kind='change', text='修正型号', status='open', location='标题', origin_version_id='v1'),
            dict(id='preserve', revision_id='r2', kind='preserve', text='保留原口吻', status='open', origin_version_id='v1'),
            dict(id='done', revision_id='r3', kind='change', text='已核对项', status='done', resolved_version_id='v1', decision_id='decision'),
            dict(id='ignored', kind='change', text='撤回要求', status='ignored'),
            dict(id='verify', kind='verify', text='还需确认', status='open'),
            dict(id='optional', kind='optional', text='仅建议润色', status='open'),
            dict(id='legacy', kind='change', text='旧版整段混合建议', status='open', legacy=True)]
        items = [s for s in self.build() if s['source_type'] == 'confirmed_feedback']
        self.assertEqual({s['text'] for s in items}, {'修正型号', '保留原口吻', '已核对项'})
        done = next(s for s in items if s['text'] == '已核对项')
        self.assertEqual((done['status'], done['resolved_version_id'], done['decision_id']), ('done', 'v1', 'decision'))
        self.assertIn('回退', done['applicability'])
        self.assertEqual(next(s for s in items if s['text'] == '保留原口吻')['requirement_type'], 'preserve')
        self.snapshot['version'] = dict(id='v1', number=1)
        self.assertEqual({s['source_id'] for s in self.build() if s['source_type'] == 'confirmed_feedback'}, {'change', 'preserve', 'done'})

    def test_feedback_round_current_status_overrides_frozen_status_and_approval_is_material(self):
        self.snapshot['feedback_round'] = dict(id='round', phase='script', source_version_id='v1',
            items=[dict(id='active', revision_id='ra', text='客户确认修改', confirmed=True, status='ignored'),
                   dict(id='gone', revision_id='rb', text='客户已撤回', confirmed=True, status='pending'),
                   dict(id='pending', text='未确认AI整理', confirmed=False, status='pending')],
            current_statuses=dict(active='partial', gone='ignored'))
        self.snapshot['approved_script'] = dict(id='approval', script_id='script', version_id='v1', note='客户同意此版', package=dict(body='客户批准的旧正文'))
        sources = self.build()
        items = [s for s in sources if s['source_type'] == 'feedback_round']
        self.assertEqual([(s['text'], s['status'], s['revision_id']) for s in items], [('客户确认修改', 'partial', 'ra')])
        baseline = [s for s in sources if s['source_type'] == 'approved_script']
        self.assertTrue(baseline)
        self.assertTrue(all(s['kind'] == 'material' and s['version_id'] == 'v1' for s in baseline))
        self.assertIn('客户批准的旧正文', [s['text'] for s in baseline])

    def test_table_sources_preserve_cell_coordinates_and_stable_ids(self):
        self.package['sheets'] = [dict(name='脚本', start_row=14, start_col=2, rows=[['原单元格', ''], ['第二格', '配图描述']])]
        first = self.build()
        cell = next(s for s in first if s['text'] == '原单元格')
        self.assertFalse(any(not s['text'].strip() for s in first if '.sheets[' in s['source_path']))
        self.assertEqual((cell['kind'], cell['version_id'], cell['location']), ('material', 'v2', '脚本 · B14'))
        self.assertEqual(first, self.build())
        self.assertEqual(len({s['id'] for s in first}), len(first))
        self.assertTrue(all(len(s['id']) <= 20 for s in first))
        self.snapshot['version'] = dict(id='v3', number=3)
        second = self.build()
        self.assertNotEqual(cell['id'], next(s for s in second if s['text'] == '原单元格')['id'])

    def test_only_sent_images_with_source_ids_enter_the_catalogue(self):
        media = [dict(id='sent', kind='image', name='实际配图'), dict(id='unsent', kind='image', name='未发送配图')]
        self.assertFalse(any(s['kind'] == 'image' for s in self.build(media=media)))
        sources = self.build(media=media, images=[dict(source_id='image:1', label='配图 1', data=b'pixels'), dict(label='无来源图片', data=b'other')])
        images = [s for s in sources if s['kind'] == 'image']
        self.assertEqual(len(images), 1)
        self.assertEqual((images[0]['id'], images[0]['source_id'], images[0]['text'], images[0]['label'], images[0]['version_id']), ('image:1', 'image:1', '', '配图 1', 'v2'))
        self.assertNotIn('pixels', str(sources))
        self.assertNotIn('未发送配图', str(sources))

    def test_known_empty_title_is_material_without_inventing_a_requirement_or_missing_field(self):
        self.package['publish_title'] = ''
        self.package.pop('cover_text')
        sources = self.build()
        title = next((s for s in sources if s['source_path'] == 'note_package.publish_title'), None)
        self.assertIsNotNone(title)
        self.assertEqual((title['kind'], title['text'], title['label'], title['version_id']), ('material', '', '发布标题', 'v2'))
        self.assertFalse(any(s['source_path'] == 'note_package.cover_text' for s in sources))
        self.assertEqual({s['text'] for s in sources if s['kind'] == 'requirement'},
                         {'只核对标题与包装是否一致。', '请保留作者口吻。示例只是参考。', '此类内容保留生活场景。'})

    def test_image_labels_hide_file_details_but_keep_citable_source_ids(self):
        sent = [dict(source_id='image:1', source_label='视频画面 · 2.9 秒', label='video_frame / abc123-private.jpg', data=b'frame'),
                dict(source_id='image:2', label='配图 / image / xyz456-private.jpg', data=b'picture')]
        sources = [s for s in self.build(images=sent) if s['kind'] == 'image']
        self.assertEqual([s['label'] for s in sources], ['视频画面 · 2.9 秒', '配图 2'])
        self.assertEqual([(s['id'], s['source_id'], s['text'], s['version_id']) for s in sources],
                         [('image:1', 'image:1', '', 'v2'), ('image:2', 'image:2', '', 'v2')])
        self.assertNotIn('private.jpg', str(sources))


if __name__ == '__main__':
    unittest.main()
