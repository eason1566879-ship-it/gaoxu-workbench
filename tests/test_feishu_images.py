import io
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from feishu import Feishu
from domain import ValidationError


class FeishuImagesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls = []
        self.downloads = []
        self.pages = [dict(items=[dict(block_type=27, image=dict(token='image1'))], has_more=False)]
        self.client = Feishu(Path(self.tmp.name)/'connection.json', 8859, self.request)
        self.client.app_id = 'test'
        self.client.vault = dict(app_secret='test', script_enabled=True, access_token='private', expires_at=10**20)
        stream = io.BytesIO()
        Image.new('RGB', (3, 4), 'red').save(stream, 'PNG')
        self.image = stream.getvalue()
        self.client._download_media = self.download

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, url, method, headers, body):
        self.calls.append(url)
        self.assertEqual(method, 'GET')
        self.assertIsNone(body)
        if '/blocks?' in url:
            return dict(code=0, data=self.pages.pop(0))
        if '/raw_content' in url:
            return dict(code=0, data=dict(content='正文\npicture.png\n图片后的正文'))
        return dict(code=0, data=dict(document=dict(title='真实图文')))

    def download(self, file_token, document_id, token):
        self.downloads.append((file_token, document_id, token))
        return dict(name='picture.png', content=self.image)

    def test_docx_reads_image_bytes_with_document_context(self):
        result = self.client.read_script('https://example.feishu.cn/docx/document1')
        self.assertEqual(result['images'][0]['content'], self.image)
        self.assertEqual(result['images'][0]['name'], 'picture.png')
        self.assertEqual(self.downloads, [('image1', 'document1', 'private')])
        self.assertEqual(result['image_total'], 1)
        self.assertEqual(result['image_errors'], [])
        self.assertIn('图片后的正文', result['content'])

    def test_pagination_reads_all_images_in_order(self):
        self.pages = [dict(items=[dict(block_type=27, image=dict(token='one'))], has_more=True, page_token='next'),
                      dict(items=[dict(block_type=27, image=dict(token='two'))], has_more=False)]
        result = self.client.read_script('https://example.feishu.cn/docx/document1')
        self.assertEqual(len(result['images']), 2)
        self.assertEqual([d[0] for d in self.downloads], ['one', 'two'])
        self.assertTrue(any('page_token=next' in u for u in self.calls))

    def test_denied_image_keeps_text_and_reports_incomplete_coverage(self):
        def denied(*args): raise ValidationError('图片读取权限不足')
        self.client._download_media = denied
        result = self.client.read_script('https://example.feishu.cn/docx/document1')
        self.assertIn('正文', result['content'])
        self.assertEqual(result['images'], [])
        self.assertEqual(result['image_total'], 1)
        self.assertTrue(result['image_errors'])
        self.assertEqual(result['image_missing'], '1')

    def test_partially_read_document_retains_original_missing_positions_for_chat(self):
        items = [dict(block_type=27, image=dict(token=f'image{i}')) for i in range(1, 6)]
        self.pages = [dict(items=items, has_more=False)]
        def download(token, *args):
            if token in ('image1', 'image4', 'image5'):
                raise ValidationError('图片读取失败')
            return self.download(token, *args)
        self.client._download_media = download
        result = self.client.read_script('https://example.feishu.cn/docx/document1')
        self.assertEqual(len(result['images']), 2)
        self.assertEqual(result['image_missing'], '1、4–5')
        from content import normalise_package, coverage
        from review_workflow import content_value
        source = dict(kind='feishu', image_status='partial', image_missing=result['image_missing'], image_total='5')
        package = normalise_package(dict(body='稿件', source=source))
        self.assertIn('原文第 1、4–5 张', coverage(package, [], True)['gaps'][0])
        self.assertNotEqual(content_value(package), content_value(dict(package, source={})))

    def test_untrusted_media_token_never_becomes_a_request(self):
        self.pages = [dict(items=[dict(block_type=27, image=dict(token='../other'))], has_more=False)]
        result = self.client.read_script('https://example.feishu.cn/docx/document1')
        self.assertEqual(self.downloads, [])
        self.assertTrue(result['image_errors'])


if __name__ == '__main__': unittest.main()
