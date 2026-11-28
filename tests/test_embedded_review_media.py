import io
import tempfile
import unittest
import sqlite3
import zipfile
from pathlib import Path

from PIL import Image
from core import Store
from content import coverage


class EmbeddedReviewMediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / 'test.sqlite3', seed=False)
        project = self.store.create_project('品牌', '')
        creator = self.store.create_creator(project['id'], '作者')
        self.script = self.store.create_script(project['id'], creator['id'], '稿件', '正文')
        self.sid = self.script['id']

    def image(self, color):
        output = io.BytesIO()
        Image.new('RGB', (16, 16), color).save(output, 'PNG')
        return output.getvalue()

    def package(self, images):
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as archive:
            for index, image in enumerate(images):
                archive.writestr(f'word/media/image{index+1}.png', image)
        file_id = self.store.save_review_file('稿件.docx', output.getvalue())
        return dict(body='正文', source=dict(kind='file', name='稿件.docx', file_id=file_id,
                                           image_count=str(len(images))))

    def save(self, package):
        current = self.store.script(self.sid)['current_version_id']
        return self.store.save_package(self.sid, package, '更新', current)

    def test_existing_document_images_are_in_the_same_snapshot_and_coverage(self):
        self.save(self.package([self.image('red'), self.image('blue')]))
        snapshot = self.store.snapshot(self.sid)
        self.assertEqual(len(snapshot['media']), 2)
        self.assertEqual(len(self.store.script(self.sid)['current_media']), 2)
        self.assertEqual(coverage(snapshot['version']['package'], snapshot['media'], True)['visuals_sent'], 2)
        for item in snapshot['media']:
            self.assertTrue(self.store.review_image(item).startswith(b'\xff\xd8'))

    def test_reopened_legacy_index_supplies_images_and_audio_without_reading_blobs(self):
        package = self.package([self.image('red')])
        asset = self.store.add_media(self.sid, 'audio', 'voice.wav', bytes(1024 * 1024))['asset']
        package['asset_ids'] = [asset['id']]
        self.save(package)
        with self.store.db(True) as db:
            db.execute('DROP TABLE review_image_index')
        store = Store(self.store.path, seed=False)
        file_id = store.save_review_file('plain.txt', b'plain text')
        with store.db() as db:
            def authorize(action, table, column, *_):
                if action == sqlite3.SQLITE_READ and table in ('assets','review_files') and column in ('content','preview'):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(authorize)
            self.assertEqual(len(store.media_for(db, package, self.sid)), 2)
            self.assertEqual(store.media_for(db, {'asset_ids': [], 'source': {'file_id': file_id}}, self.sid), [])

    def test_duplicate_upload_and_embedded_image_are_counted_and_sent_once(self):
        red = self.image('red')
        uploaded = self.store.add_media(self.sid, 'image', '重复.png', red)['asset']
        package = self.package([red, red, self.image('blue')])
        package['asset_ids'] = [uploaded['id']]
        self.save(package)
        media = self.store.snapshot(self.sid)['media']
        self.assertEqual(len(media), 2)
        self.assertEqual(media[0]['id'], uploaded['id'])

    def test_new_document_replaces_embedded_images_and_frozen_run_keeps_old_pixels(self):
        self.save(self.package([self.image('red')]))
        run = self.store.create_run(self.sid, 'review', 'test')
        old_item = run['snapshot']['media'][0]
        old_pixels = self.store.review_image(old_item)
        self.save(self.package([self.image('blue')]))
        current = self.store.snapshot(self.sid)['media']
        self.assertEqual(len(current), 1)
        self.assertNotEqual(self.store.review_image(current[0]), old_pixels)
        self.assertEqual(self.store.review_image(old_item), old_pixels)


if __name__ == '__main__':
    unittest.main()
