"""Read bounded image bytes from an archived Office document."""
import io
import hashlib
import json
import zipfile

from domain import ValidationError


def index_document_images(c, file_id, name, blob):
    """Frozen file bytes never change, including when shared by several versions."""
    images, error = [], ''
    try:
        pairs = embedded_images(blob)
        placeholders = {}
        if pairs and name.lower().endswith('.zip'):
            from feishu_images import image_names
            placeholders = image_names(blob)
        images = [dict(path=path, sha256=hashlib.sha256(data).hexdigest(), placeholder=placeholders.get(path, ''))
                  for path, data in pairs]
    except ValidationError as problem:
        # Preserve readability of unrelated legacy records with a damaged attachment.
        error = str(problem)
    except (KeyError, ValueError, TypeError, zipfile.BadZipFile):
        error = '原文件配图清单无法读取，请重新接入有效的文档'
    c.execute('INSERT OR IGNORE INTO review_image_index(file_id,images,error) VALUES (?,?,?)',
              (file_id, json.dumps(images, ensure_ascii=False), error))


def embedded_images(blob):
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            entries = archive.infolist()
            if len(entries) > 3000 or sum(entry.file_size for entry in entries) > 30_000_000:
                raise ValidationError('文档解压后过大，请拆分后上传')
            paths = sorted(entry.filename for entry in entries
                           if entry.filename.startswith(('word/media/', 'xl/media/', 'media/'))
                           and entry.filename.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.webp')))
            return [(path, archive.read(path)) for path in paths]
    except (zipfile.BadZipFile, KeyError, RuntimeError):
        raise ValidationError('原文件中的图片无法读取，请重新接入有效的 Word 或 Excel 文件') from None
