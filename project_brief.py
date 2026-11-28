"""Store immutable project Brief originals and read the version pinned to a review."""
from contextlib import closing, contextmanager, ExitStack
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
from threading import Lock
from typing import BinaryIO
import xml.etree.ElementTree as ET
import zipfile

from domain import ProjectConflict, ValidationError, required

BRIEF_TYPES = {
    '.pdf': 'application/pdf',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.doc': 'application/msword',
}
CHUNK_BYTES = 256 * 1024
# PDFium requires callers to serialize access, even across different documents.
_pdf_lock = Lock()


@dataclass
class BriefUpload:
    name: str
    stream: BinaryIO
    size: int
    digest: str
    extracted: dict | None = None


def _file_name(value):
    name = required(value, 'Brief 文件名', 255)
    if Path(name).name != name or any(c in name for c in '/\\\x00') or Path(name).suffix.lower() not in BRIEF_TYPES:
        raise ValidationError('请选择 PDF 或 Word（.docx、.doc）文件，也可以直接填写 Brief 文字。')
    return name


def _word_sections(archive, part, label, references):
    paragraphs = []
    ns = ('http://schemas.openxmlformats.org/wordprocessingml/2006/main',
          'http://purl.oclc.org/ooxml/wordprocessingml/main')
    prefixes = tuple('{' + uri + '}' for uri in ns)
    with archive.open(part) as xml:
        for _, elem in ET.iterparse(xml):
            if not elem.tag.startswith(prefixes):
                continue
            tag = elem.tag.split('}', 1)[1]
            if tag in ('headerReference', 'footerReference'):
                references.update(v for k, v in elem.attrib.items() if k.endswith('}id'))
            if tag != 'p':
                continue
            prefix = elem.tag[:-1]
            tokens = {prefix + 't': None, prefix + 'tab': '\t', prefix + 'br': '\n', prefix + 'cr': '\n'}
            text = ''.join((node.text or '') if tokens[node.tag] is None else tokens[node.tag]
                           for node in elem.iter() if node.tag in tokens).strip()
            if text:
                paragraphs.append(dict(location=f'{label}第 {len(paragraphs)+1} 段', text=text))
            elem.clear()
    return paragraphs


def read_brief_docx(stream):
    from script_intake import related_parts
    try:
        with zipfile.ZipFile(stream) as archive:
            references = set()
            parts = _word_sections(archive, 'word/document.xml', '', references)
            included = set()
            if references:
                for rid, kind, path in related_parts(archive, 'word/document.xml'):
                    if rid in references and kind in ('header', 'footer') and path not in included:
                        included.add(path)
                        label = '页眉' if kind == 'header' else '页脚'
                        parts.extend(_word_sections(archive, path, label, set()))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, RuntimeError, EOFError, NotImplementedError) as error:
        raise ValidationError('无法读取此 Word 文件，请确认文件可正常打开，或另存为 .docx 后上传。') from error
    if not parts:
        raise ValidationError('此 Word 文件没有可读的正文，请直接填写 Brief，或将图片版另存为 PDF 以识别文字。')
    return dict(format='docx', sections=parts)


def _antiword():
    # Prefer trusted system installations. Never search the manuscript or working directory.
    if os.name == 'nt':
        for key in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)'):
            root = os.environ.get(key)
            if root:
                candidate = Path(root) / 'Git/mingw64/bin/antiword.exe'
                if candidate.is_file():
                    return candidate
    else:
        for path in ('/usr/bin/antiword', '/usr/local/bin/antiword'):
            if Path(path).is_file():
                return Path(path)
    raise ValidationError('此工作台未安装旧版 Word 读取器，请将 .doc 另存为 .docx，或直接粘贴 Brief 文字。')


def read_brief_doc(path):
    executable = _antiword()
    path = Path(path).resolve()
    env = os.environ.copy()
    if os.name == 'nt':
        env['ANTIWORDHOME'] = str(executable.parent.parent / 'share/antiword')
    with tempfile.TemporaryFile() as output:
        try:
            result = subprocess.run([str(executable), '-m', 'UTF-8.txt', '-w', '0', path.name],
                                    stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                                    cwd=path.parent, env=env, timeout=120,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ValidationError('读取旧版 Word 失败，请另存为 .docx 或直接粘贴文字。') from error
        output.seek(0)
        sections = []
        for raw_line in output:
            text = raw_line.decode('utf-8', errors='replace').strip()
            if text:
                sections.append(dict(location=f'第 {len(sections)+1} 段', text=text))
    if result.returncode or not sections:
        raise ValidationError('旧版 Word 无可读正文或文件受保护，请另存为 .docx 或直接粘贴文字。')
    return dict(format='doc', sections=sections)


@contextmanager
def receive_brief(name, source, size):
    name = _file_name(name)
    if size <= 0:
        raise ValidationError('请选择有内容的 Brief 文件。')
    digest = hashlib.sha256()
    # Local temporary storage avoids both base64 inflation and keeping the original in memory.
    with tempfile.NamedTemporaryFile(suffix=Path(name).suffix, delete_on_close=False) as temp:
        remaining = size
        while remaining:
            block = source.read(min(CHUNK_BYTES, remaining))
            if not block:
                raise ValidationError('Brief 文件传输中断，请重新提交。')
            temp.write(block)
            digest.update(block)
            remaining -= len(block)
        temp.flush()
        temp.seek(0)
        suffix = Path(name).suffix.lower()
        extracted = None
        if suffix == '.pdf':
            if b'%PDF-' not in temp.read(1024):
                raise ValidationError('无法识别此 PDF，请确认文件可以正常打开。')
        elif suffix == '.docx':
            extracted = read_brief_docx(temp)
        else:
            extracted = read_brief_doc(temp.name)
        temp.seek(0)
        yield BriefUpload(name, temp, size, digest.hexdigest(), extracted)


def set_brief_file(c, project, upload, expected):
    current = project.get('brief_file_id')
    file_id = (hashlib.sha256(json.dumps([project['id'], upload.name, upload.digest]).encode()).hexdigest()
               if upload else None)
    if file_id == current:
        return
    if expected != current:
        row = c.execute('SELECT name FROM project_brief_files WHERE id=?', (current,)).fetchone()
        raise ProjectConflict(dict(project, brief_file_name=row[0] if row else None), ['brief_file_id'])
    if upload:
        extracted = dict(upload.extracted, name=upload.name) if upload.extracted else None
        try:
            inserted = c.execute('''INSERT OR IGNORE INTO project_brief_files(id,project_id,name,content,extracted)
                                VALUES (?,?,?,zeroblob(?),?)''', (file_id, project['id'], upload.name, upload.size,
                                json.dumps(extracted, ensure_ascii=False) if extracted else None))
        except sqlite3.DataError as error:
            raise ValidationError('此文件超过当前 SQLite 数据库可存储的单个文件大小，请压缩或拆分文件。') from error
        if inserted.rowcount:
            upload.stream.seek(0)
            with c.blobopen('project_brief_files', 'content', inserted.lastrowid) as blob:
                shutil.copyfileobj(upload.stream, blob, CHUNK_BYTES)
    c.execute('UPDATE projects SET brief_file_id=? WHERE id=?', (file_id, project['id']))
    project['brief_file_id'] = file_id


def review_brief(store, project_id, file_id):
    with ExitStack() as resources:
        with store.db() as c:
            row = c.execute('SELECT rowid,name,extracted FROM project_brief_files WHERE id=? AND project_id=?',
                            (file_id, project_id)).fetchone()
            if row is None:
                raise ValidationError('找不到本轮审稿关联的项目 Brief 文件，请在项目设置核对。')
            if row['extracted'] is not None:
                result = json.loads(row['extracted'])
                result.setdefault('format', Path(row['name']).suffix.lower().lstrip('.'))
                return result
            # New Word uploads already have indexed text. PDFs (including old rows) defer OCR until needed.
            stream = resources.enter_context(tempfile.TemporaryFile())
            with c.blobopen('project_brief_files', 'content', row['rowid'], readonly=True) as blob:
                shutil.copyfileobj(blob, stream, CHUNK_BYTES)
        stream.seek(0)
        result = dict(read_brief_pdf(stream), name=row['name'], format='pdf')
    with store.db(True) as c:
        c.execute('UPDATE project_brief_files SET extracted=? WHERE id=? AND extracted IS NULL',
                  (json.dumps(result, ensure_ascii=False), file_id))
    return result


def _ocr_engine():
    from tesserocr import PyTessBaseAPI
    return PyTessBaseAPI(path=str(Path(__file__).resolve().parent / '.runtime/brief-ocr'),
                         lang='chi_sim+eng')


def _image_page_text(page, engine):
    # Bound the longest edge while retaining small text on slide-sized pages.
    longest = max(page.get_size())
    if longest <= 0:
        return ''
    with closing(page.render(scale=min(3, 2400 / longest))) as bitmap:
        engine.SetImage(bitmap.to_pil().convert('RGB'))
        return engine.GetUTF8Text()


def read_brief_pdf(content):
    import pypdfium2 as pdf
    from pypdfium2.raw import FPDF_ERR_PASSWORD

    sections, empty = [], []
    try:
        with _pdf_lock, pdf.PdfDocument(content) as document, ExitStack() as resources:
            pages = len(document)
            engine = None
            for number in range(1, pages + 1):
                with closing(document[number - 1]) as page:
                    with closing(page.get_textpage()) as textpage:
                        text = textpage.get_text_bounded().strip()
                    scanned = not text
                    if scanned:
                        try:
                            if engine is None:
                                engine = resources.enter_context(_ocr_engine())
                            text = _image_page_text(page, engine).strip()
                        except Exception as error:
                            raise ValidationError(f'第 {number} 页的本地文字识别失败，请重试，或用带文字层的 PDF 导入。') from error
                if not text:
                    empty.append(number)
                    continue
                sections.append(dict(page=number, text=text.replace('\r\n', '\n'), ocr=scanned))
    except pdf.PdfiumError as error:
        if error.err_code == FPDF_ERR_PASSWORD:
            raise ValidationError('PDF 受密码保护，请解锁后再导入。') from error
        raise ValidationError('无法读取此 PDF，请确认文件可以正常打开后再试。') from error
    if not sections:
        raise ValidationError('这份 PDF 没有识别出文字，请提供清晰的扫描件或带文字层的 PDF。')
    return dict(sections=sections, pages=pages, empty_pages=empty)
