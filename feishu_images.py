"""Bounded, read-only Feishu media downloads and immutable local image bundles."""
import hashlib
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from email.message import Message

from agent import NoRedirect
from domain import ValidationError
from feishu_comment_locations import has_comment_ids
from media import image_preview

API = 'https://open.feishu.cn/open-apis'
MAX_IMAGE_BYTES = 8_000_000
MAX_TOTAL_BYTES = 28_000_000
MAX_IMAGES = 24


class MediaAuthorizationError(ValidationError):
    """An API scope is absent; retrying other images cannot repair it."""




def download_media(file_token, document_id, token):
    if any(not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', v) for v in (file_token, document_id)):
        raise ValidationError('飞书图片编号无效')
    extra = json.dumps(dict(doc_id=document_id, doc_type='docx'))
    url = API+'/drive/v1/medias/'+file_token+'/download?'+urllib.parse.urlencode(dict(extra=extra))
    request = urllib.request.Request(url, headers={'Authorization': 'Bearer '+token})
    try:
        # Credentials never follow redirects or leave the official API host.
        with urllib.request.build_opener(NoRedirect).open(request, timeout=25) as response:
            if response.headers.get('Content-Length') and int(response.headers['Content-Length']) > MAX_IMAGE_BYTES:
                raise ValidationError('单张配图超过 8 MB')
            blob = response.read(MAX_IMAGE_BYTES+1)
            header = Message(); header['Content-Disposition'] = response.headers.get('Content-Disposition', '')
            name = header.get_filename() or ''
        if len(blob) > MAX_IMAGE_BYTES: raise ValidationError('单张配图超过 8 MB')
        image_preview(blob)  # Reject non-images and oversized decoded images.
        return dict(name=str(name).replace('\\','/').split('/')[-1][:255], content=blob)
    except urllib.error.HTTPError as error:
        # Only interpret a bounded structured error. Never expose raw responses,
        # which can contain tokens, permission URLs and diagnostic identifiers.
        try:
            with error: detail = json.loads(error.read(65_537))
        except (ValueError, OSError): detail = {}
        if isinstance(detail, dict) and str(detail.get('code')) == '99991672':
            raise MediaAuthorizationError('缺少图片下载权限（docs:document.media:download）。请重新授权；若仍被拒绝，需在飞书开放平台为已有应用开通并发布这项权限。') from None
        raise ValidationError(f'图片下载失败（HTTP {error.code}），请检查该文档的图片下载权限') from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise ValidationError('图片下载暂时中断，请重新读取') from None


def read_doc_images(reader, document_id, token, *, observed_blocks=None, comment_blocks=None):
    images, errors, blocks, seen = [], [], [], set()
    auth_required = False
    page = ''; total = None
    try:
        for _ in range(40):
            query = dict(page_size=500)
            if page: query['page_token'] = page
            data = reader._call(API+'/docx/v1/documents/'+document_id+'/blocks?'+urllib.parse.urlencode(query), token=token).get('data', {})
            if not isinstance(data.get('items'), list) or type(data.get('has_more')) is not bool:
                raise ValidationError('图片列表未完整返回')
            if observed_blocks:
                for block in data['items']:
                    key = block.get('block_id')
                    if key in observed_blocks:
                        observed_blocks[key] = block
            if comment_blocks is not None:
                comment_blocks.extend(block for block in data['items'] if has_comment_ids(block))
            blocks.extend(b for b in data['items'] if b.get('block_type') == 27)
            if not data['has_more']: break
            page = data.get('page_token')
            if not isinstance(page, str) or not page or page in seen: raise ValidationError('图片列表分页异常')
            seen.add(page)
        else: raise ValidationError('文档块过多，请拆分后读取')
        total = len(blocks)
    except ValidationError as error:
        if comment_blocks is not None:
            comment_blocks.clear()
        if observed_blocks:
            raise ValidationError('暂时无法核对已写回的飞书修订，请重新更新。') from error
        return dict(images=[], image_total=None, image_errors=[str(error)])
    size = 0; deadline = time.monotonic()+90
    received_positions = []
    if total > MAX_IMAGES: errors.append(f'本次最多读取 {MAX_IMAGES} 张配图，文档共 {total} 张')
    for index, block in enumerate(blocks[:MAX_IMAGES]):
        try:
            if time.monotonic() > deadline: raise ValidationError('图片读取超时，请重新读取')
            media_token = block.get('image', {}).get('token')
            if not isinstance(media_token, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', media_token):
                raise ValidationError('图片编号缺失或无效')
            item = reader._download_media(media_token, document_id, token)
            blob = item['content']
            if len(blob) > MAX_IMAGE_BYTES or size+len(blob) > MAX_TOTAL_BYTES:
                raise ValidationError('图片总大小超过本次读取限制')
            image_preview(blob)
            size += len(blob)
            images.append(dict(name=item.get('name') or f'飞书配图 {index+1}.jpg', content=blob))
            received_positions.append(index+1)
        except MediaAuthorizationError as error:
            errors.append(str(error)); auth_required = True
            break
        except ValidationError as error:
            errors.append(f'配图 {index+1}：{error}')
    missing = []
    previous = 0
    for position in [*received_positions, total+1]:
        if position-previous > 1:
            start, end = previous+1, position-1
            missing.append(str(start) if start == end else f'{start}–{end}')
        previous = position
    return dict(images=images, image_total=total, image_errors=errors, image_auth_required=auth_required,
                image_missing='、'.join(missing))


def bundle_images(images):
    """Deterministic bytes deduplicate unchanged rereads, independent of read time."""
    stream = io.BytesIO(); manifest = []; digest = hashlib.sha256(); total_size = 0
    if len(images) > MAX_IMAGES: raise ValidationError('配图数量超过读取限制')
    with zipfile.ZipFile(stream, 'w') as archive:
        for index, item in enumerate(images):
            blob = item['content']; total_size += len(blob)
            if len(blob)>MAX_IMAGE_BYTES or total_size>MAX_TOTAL_BYTES: raise ValidationError('配图大小超过读取限制')
            image_preview(blob)
            extension = '.png' if blob.startswith(b'\x89PNG') else '.webp' if blob[8:12]==b'WEBP' else '.jpg'
            path = f'media/{index:03d}{extension}'
            name = str(item.get('name', '')).replace('\\','/').split('/')[-1][:255]
            manifest.append(dict(path=path, name=name))
            archive.writestr(zipfile.ZipInfo(path), blob)
            digest.update(hashlib.sha256(blob).digest()); digest.update(name.encode('utf-8'))
        archive.writestr(zipfile.ZipInfo('images.json'), json.dumps(manifest, ensure_ascii=False).encode('utf-8'))
    return stream.getvalue(), dict(image_count=str(len(images)), media_hash=digest.hexdigest())


def image_names(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        if 'images.json' not in archive.namelist(): return {}
        if archive.getinfo('images.json').file_size > 100_000: raise ValidationError('配图清单过大')
        return {item['path']: str(item.get('name', ''))[:255] for item in json.loads(archive.read('images.json'))}
