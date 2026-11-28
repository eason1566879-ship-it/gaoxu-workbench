from dataclasses import replace
from io import BytesIO
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import Store
from domain import Conflict, ValidationError
from project_brief import receive_brief, review_brief


class ProjectBriefFileTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.store = Store(Path(workspace.name) / 'workbench.sqlite3', seed=False)

    def test_original_is_saved_without_ocr_and_frozen_review_keeps_its_file(self):
        import pypdfium2 as pdf
        stream = BytesIO()
        with pdf.PdfDocument.new() as document:
            document.new_page(100, 100).close()
            document.save(stream)
        raw = stream.getvalue()
        upload = self.enterContext(receive_brief('旧版.pdf', BytesIO(raw), len(raw)))
        project = self.store.create_project('甲', '补充要求', brief_file=upload, request_id='create')
        replay = self.store.create_project('甲', '补充要求', brief_file=upload, request_id='create')
        self.assertEqual(replay['id'], project['id'])
        creator = self.store.create_creator(project['id'], '作者')
        script = self.store.create_script(project['id'], creator['id'], '稿件', '正文')
        run = self.store.create_run(script['id'], 'review', 'test')
        frozen = run['snapshot']['project']['brief_file_id']
        with self.store.db() as c:
            stored = c.execute('SELECT content,extracted FROM project_brief_files WHERE id=?', (frozen,)).fetchone()
            self.assertEqual(tuple(stored), (raw, None))
        replacement = replace(upload, name='新版.pdf')
        self.store.update_project(project['id'], '甲', '补充要求', base=project, brief_file=replacement)
        with self.assertRaises(Conflict):
            self.store.update_project(project['id'], '甲', '覆盖原文', base=project,
                                      brief_file=replace(upload, name='第三版.pdf'))
        self.assertEqual(self.store.state()['projects'][0]['brief'], '补充要求')
        self.assertNotEqual(self.store.snapshot(script['id'])['project']['brief_file_id'], frozen)
        other = self.store.create_project('乙')
        with self.assertRaises(ValidationError):
            review_brief(self.store, other['id'], frozen)
        with patch('project_brief._image_page_text', return_value='扫描页的文字') as ocr:
            result = review_brief(self.store, project['id'], frozen)
            self.assertEqual(result['name'], '旧版.pdf')
            self.assertEqual(result['sections'], [dict(page=1, text='扫描页的文字', ocr=True)])
            self.assertEqual(review_brief(self.store, project['id'], frozen), result)
            ocr.assert_called_once()
