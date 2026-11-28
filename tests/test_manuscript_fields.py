import copy
import tempfile
import unittest
from pathlib import Path

from core import Store
from manuscript_fields import extract_manuscript_fields, prepare_import_package


class ManuscriptFieldTests(unittest.TestCase):
    def test_marked_title_and_adjacent_hashtags_are_extracted_without_changing_body(self):
        body = '达人昵称：多喝美式\n标题：真正的发布标题\n文案：\n日常表达\n\n#迪巧小粉条K2液体钙#迪巧小粉条\u00a0#女性液体钙 #女性\n图片（包括压字也给到）：'
        package = dict(body=body, publish_title='稿件.docx', tags=[], source=dict(kind='file', name='稿件.docx'))
        before = copy.deepcopy(package)
        result = prepare_import_package(package, '稿件.docx')
        self.assertEqual(result['publish_title'], '真正的发布标题')
        self.assertEqual(result['tags'], ['迪巧小粉条K2液体钙', '迪巧小粉条', '女性液体钙', '女性'])
        self.assertEqual(result['body'], body)
        self.assertEqual(package, before)

    def test_ambiguous_titles_and_narrative_hashes_are_not_guessed(self):
        fields = extract_manuscript_fields('标题：方案一\n标题：方案二\n正文里有 #普通提及 不当作标签行')
        self.assertNotIn('publish_title', fields)
        self.assertNotIn('tags', fields)
        result = prepare_import_package(dict(body='只有正文', publish_title='稿件.docx', source=dict(kind='file', name='稿件.docx')), '稿件.docx')
        self.assertEqual(result['publish_title'], '')

    def test_explicit_editorial_values_win_and_file_metadata_is_not_parsed_as_title(self):
        result = prepare_import_package(dict(body='标题：原文标题\n#原文标签', publish_title='人工标题', tags=['人工标签'], source=dict(kind='file', name='原件.docx')), '内部名称')
        self.assertEqual(result['publish_title'], '人工标题')
        self.assertEqual(result['tags'], ['人工标签'])

    def test_label_on_own_line_and_explicit_tag_list(self):
        self.assertEqual(extract_manuscript_fields('发布标题：\n真正标题\n话题标签：旅行，日常 分享'), dict(publish_title='真正标题', tags=['旅行', '日常 分享']))
        self.assertNotIn('publish_title', extract_manuscript_fields('标题：\n文案：正文内容'))
        self.assertNotIn('publish_title', extract_manuscript_fields('标题：\n#标签'))
        self.assertEqual(extract_manuscript_fields('标题：教你读懂 README.md')['publish_title'], '教你读懂 README.md')

    def test_hashtag_delimiters_preserve_internal_spaces_and_match_the_editor(self):
        for body, expected in [
            ('#slow living #coffee time', ['slow living', 'coffee time']),
            ('＃slow living\u00a0＃coffee time', ['slow living', 'coffee time']),
            ('#slow living#coffee time', ['slow living', 'coffee time']),
            ('#slow living,＃coffee time\n#daily life，#tea time', ['slow living', 'coffee time', 'daily life', 'tea time']),
            ('话题标签：slow living，coffee time;daily life', ['slow living', 'coffee time', 'daily life']),
        ]:
            with self.subTest(body=body):
                self.assertEqual(extract_manuscript_fields(body)['tags'], expected)
        self.assertNotIn('tags', extract_manuscript_fields('正文中提到 #slow living，仍然是叙述'))

    def test_tables_remain_authoritative_and_are_not_guessed_from_flat_body(self):
        sheets = [dict(name='脚本', rows=[['标题', ''], ['口播', '标题：这是一句台词']])]
        package = dict(body='标题：这是一句台词', sheets=sheets, publish_title='脚本.xlsx', source=dict(kind='file', name='脚本.xlsx'))
        result = prepare_import_package(package, '脚本.xlsx')
        self.assertEqual(result['sheets'], sheets)
        self.assertEqual(result['body'], package['body'])
        self.assertEqual(result['publish_title'], '')
        self.assertNotIn('tags', result)

    def test_projection_does_not_hide_invalid_input_types(self):
        invalid = dict(body='标题：标记标题\n#标签', publish_title=[], tags={}, source=dict(kind='file', name='原件.docx'))
        result = prepare_import_package(invalid, '原件.docx')
        self.assertEqual(result['publish_title'], [])
        self.assertEqual(result['tags'], {})
        self.assertEqual(prepare_import_package(dict(invalid, source='invalid')), dict(invalid, source='invalid'))


class ManuscriptAdoptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'test.sqlite3', seed=False)
        p = self.store.create_project('项目')
        c = self.store.create_creator(p['id'], '达人')
        self.body = '标题：旧标题\n文案：正文完整保留\n#旧标签'
        self.script = self.store.create_script(p['id'], c['id'], '稿件.docx', self.body,
            dict(body=self.body, publish_title='旧标题', tags=['旧标签'], source=dict(kind='file', name='稿件.docx')))

    def tearDown(self):
        self.tmp.cleanup()

    def adopt(self, body):
        current = self.store.script(self.script['id'])['current_version_id']
        read = self.store.capture_review_read(self.script['id'], dict(body=body, source=dict(kind='file', name='下一版.docx')), current)
        self.store.adopt_review_read(self.script['id'], read['id'], current)
        return self.store.script(self.script['id'])

    def test_next_import_updates_source_derived_fields_and_preserves_immutable_old_version(self):
        body = '标题：新标题\n文案：新原文\n#新标签#第二标签'
        result = self.adopt(body)
        current = result['versions'][-1]['package']
        self.assertEqual(current['publish_title'], '新标题')
        self.assertEqual(current['tags'], ['新标签', '第二标签'])
        self.assertEqual(current['body'], body)
        self.assertEqual(result['versions'][0]['package']['body'], self.body)
        self.assertEqual(result['versions'][0]['package']['publish_title'], '旧标题')
        again = self.adopt(body)
        self.assertEqual(len(result['versions']), len(again['versions']))

    def test_next_import_preserves_independent_manual_fields(self):
        script = self.store.script(self.script['id'])
        package = dict(script['versions'][-1]['package'], publish_title='手动改过的标题', tags=['手动话题'])
        self.store.save_package(script['id'], package, '手动修改', script['current_version_id'])
        result = self.adopt('标题：新来源标题\n新原文\n#新来源标签')
        self.assertEqual(result['versions'][-1]['package']['publish_title'], '手动改过的标题')
        self.assertEqual(result['versions'][-1]['package']['tags'], ['手动话题'])

    def test_missing_or_ambiguous_new_labels_clear_only_old_source_derived_fields(self):
        result = self.adopt('标题：方案一\n标题：方案二\n没有确定话题')
        self.assertEqual(result['versions'][-1]['package']['publish_title'], '')
        self.assertEqual(result['versions'][-1]['package']['tags'], [])
        package = dict(result['versions'][-1]['package'], publish_title='人工独立标题', tags=['人工话题'])
        self.store.save_package(result['id'], package, '手动填写', result['current_version_id'])
        result = self.adopt('没有标题标记或话题标签的返稿')
        self.assertEqual(result['versions'][-1]['package']['publish_title'], '人工独立标题')
        self.assertEqual(result['versions'][-1]['package']['tags'], ['人工话题'])

    def test_next_import_updates_hashtags_with_internal_spaces_after_editor_save(self):
        script = self.store.script(self.script['id'])
        package = dict(script['versions'][-1]['package'], body='标题：旧标题\n正文\n#slow living #coffee time', tags=['slow living', 'coffee time'])
        self.store.save_package(script['id'], package, '模拟编辑器保存带空格的话题', script['current_version_id'])
        result = self.adopt('标题：新标题\n新正文\n＃daily life\u00a0＃tea time')
        self.assertEqual(result['versions'][-1]['package']['tags'], ['daily life', 'tea time'])
        self.assertEqual(result['versions'][-2]['package']['tags'], ['slow living', 'coffee time'])


if __name__ == '__main__':
    unittest.main()
