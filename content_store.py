import json
import hashlib
import tempfile
from threading import Lock, Timer
from domain import ValidationError,Conflict,uid,now,required,rows
from content import normalise_package,package_text
from media import image_preview,video_frames,capabilities
from document_images import embedded_images

class MediaUploads:
    """Pending originals live in temporary files until their version or chat turn commits."""
    lifetime = 30 * 60
    max_bytes = 512 * 1024 * 1024

    def __init__(self):
        self.items = {}
        self.lock = Lock()

    def add(self, script, kind, name, blob, mime, preview=None, metadata=None):
        asset_id = uid()
        summary = dict(id=asset_id, script_id=script['id'], project_id=script['project_id'],
                       kind=kind, name=name, mime=mime, metadata=metadata or {},
                       sha256=hashlib.sha256(blob).hexdigest(), created_at=now())
        length = len(blob)
        size = length + (len(preview) if preview else 0)
        with self.lock:
            if len(self.items) >= 256 or sum(item['size'] for item in self.items.values()) + size > self.max_bytes:
                raise ValidationError('待保存的素材太多，请先完成其他窗口中的上传再重试')
            stream = tempfile.TemporaryFile()
            try:
                stream.write(blob)
                if preview:
                    stream.write(preview)
                timer = Timer(self.lifetime, self.discard, args=(script['id'], [asset_id]))
                timer.daemon = True
                self.items[asset_id] = dict(summary=summary, stream=stream, length=length, size=size, timer=timer)
                timer.start()
            except Exception:
                self.items.pop(asset_id, None)
                stream.close()
                raise
        return summary

    def summary(self, asset_id):
        with self.lock:
            item = self.items.get(asset_id)
            return item['summary'] if item else None

    def insert_assets(self, c, script_id, asset_ids):
        with self.lock:
            for asset_id in asset_ids:
                item = self.items.get(asset_id)
                if item is None:
                    continue  # Previously committed assets are checked by validate_assets.
                summary = item['summary']
                if summary['script_id'] != script_id:
                    raise ValidationError('素材不属于当前笔记')
                if c.execute('SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
                    continue
                stream = item['stream']
                stream.seek(0)
                c.execute('INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                          (asset_id, script_id, summary['project_id'], summary['kind'], summary['name'],
                           summary['mime'], stream.read(item['length']), stream.read() or None,
                           json.dumps(summary['metadata'], ensure_ascii=False), summary['sha256'], summary['created_at']))

    def discard(self, script_id=None, ids=None):
        with self.lock:
            for asset_id in list(self.items) if ids is None else ids:
                item = self.items.get(asset_id)
                if item and (script_id is None or item['summary']['script_id'] == script_id):
                    self.items.pop(asset_id)
                    item['timer'].cancel()
                    item['stream'].close()


class ContentMixin:
    asset_columns = 'id,script_id,project_id,kind,name,mime,metadata,sha256,created_at'

    def asset_record(self, c, asset_id):
        row = c.execute(f'SELECT {self.asset_columns} FROM assets WHERE id=?', (asset_id,)).fetchone()
        if row is None:
            raise ValidationError('这条记录不存在，请刷新后重试')
        return row

    @staticmethod
    def init_content(c):
        c.executescript('''
          CREATE TABLE IF NOT EXISTS version_packages(version_id TEXT PRIMARY KEY REFERENCES versions(id),payload TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY,script_id TEXT NOT NULL REFERENCES scripts(id),project_id TEXT NOT NULL REFERENCES projects(id),kind TEXT NOT NULL,name TEXT NOT NULL,mime TEXT NOT NULL,content BLOB NOT NULL,preview BLOB,metadata TEXT NOT NULL,sha256 TEXT NOT NULL,created_at TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS asset_script ON assets(script_id);
        ''')

    def package_for(self,c,version,script):
        record=c.execute('SELECT payload FROM version_packages WHERE version_id=?',(version['id'],)).fetchone()
        return json.loads(record['payload']) if record else normalise_package({},script['title'],version['content'])

    def validate_assets(self,c,script_id,package):
        metadata=[]
        for asset_id in package['asset_ids']:
            record=self.asset_record(c,asset_id)
            if record['script_id']!=script_id:raise ValidationError('素材不属于当前笔记')
            if record['kind']=='chat_image':raise ValidationError('对话附图只属于对应的消息')
            metadata.append(self.asset_summary(record))
        for kind in ('cover','video','audio'):
            if sum(m['kind']==kind for m in metadata)>1:raise ValidationError('每篇笔记最多保留一份封面、视频或音轨')
        if sum(m['kind'] in ('cover','image','video_frame') for m in metadata)>24:raise ValidationError('封面、配图与视频采样帧合计最多 24 张')
        active_videos={m['id'] for m in metadata if m['kind']=='video'}
        for m in metadata:
            if m['kind']=='video_frame' and m['metadata'].get('parent_id') not in active_videos:raise ValidationError('视频采样帧必须与来源视频一起保存')
        return metadata

    def save_package(self,script_id,package,note,base_version_id,source='manual',run_id=None):
        note=required(note,'修改说明',2000)
        with self.db(True) as c:
            script=self.one(c,'scripts',script_id)
            if script['current_version_id']!=base_version_id:raise Conflict('笔记已有新版本，你的未保存内容仍在页面中；请先复制备份再刷新')
            package=normalise_package(package,script['title'])
            self.media_uploads.insert_assets(c,script_id,package['asset_ids'])
            self.validate_assets(c,script_id,package)
            version=self._append(c,script,package['body'],note,source,run_id,package)
        self.media_uploads.discard(script_id,package['asset_ids'])
        return version

    @staticmethod
    def asset_summary(record):
        return dict(id=record['id'],script_id=record['script_id'],project_id=record['project_id'],kind=record['kind'],name=record['name'],mime=record['mime'],metadata=json.loads(record['metadata']),sha256=record['sha256'],created_at=record['created_at'])

    def add_media(self,script_id,kind,name,blob,supplied_metadata=None):
        if kind not in ('cover','image','video','audio','video_frame','chat_image'):raise ValidationError('不支持的素材类型')
        name=required(name,'文件名',255).replace('\\','/').split('/')[-1]
        if not isinstance(blob,bytes) or not blob:raise ValidationError('文件为空')
        limit=50_000_000 if kind=='video' else 20_000_000 if kind=='audio' else 8_000_000
        if len(blob)>limit:raise ValidationError(f'该文件最多支持 {limit//1000000} MB')
        with self.db() as c:
            self.ensure_script_writable(c,script_id)
            script=self.one(c,'scripts',script_id)
        frames=[];preview=None;metadata={};mime='application/octet-stream'
        if kind in ('cover','image','video_frame','chat_image'):
            preview,metadata=image_preview(blob)
            mime='image/png' if blob.startswith(b'\x89PNG') else 'image/webp' if blob[8:12]==b'WEBP' else 'image/jpeg'
            if kind=='video_frame':
                meta=supplied_metadata or {}
                parent=self.media_uploads.summary(meta.get('parent_id'))
                if parent is None:
                    with self.db() as c:parent=self.asset_record(c,meta.get('parent_id'))
                if parent['script_id']!=script_id or parent['kind']!='video':raise ValidationError('采样帧来源视频不属于当前笔记')
                timestamp=meta.get('timestamp')
                if isinstance(timestamp,bool) or not isinstance(timestamp,(int,float)) or not 0<=timestamp<=300:raise ValidationError('采样时间点必须在 0–300 秒之间')
                metadata.update(parent_id=parent['id'],timestamp=round(timestamp,3),method='浏览器解码时间采样')
        elif kind=='video':
            if not (blob[4:8]==b'ftyp' or blob[:4]==b'\x1aE\xdf\xa3'):raise ValidationError('请选择有效的 MP4、MOV 或 WebM 视频文件')
            if capabilities()['native_video_frames']:frames,metadata=video_frames(blob,name)
            else:
                duration=(supplied_metadata or {}).get('duration')
                if not isinstance(duration,(int,float)) or not 0<duration<=300:raise ValidationError('请通过工作台上传可解码、时长不超过 5 分钟的视频')
                metadata=dict(duration=round(duration,3),method='视频原文件；画面由浏览器按时间采样')
            mime='video/webm' if name.lower().endswith('.webm') else 'video/mp4'
        else:
            ext=name.rsplit('.',1)[-1].lower()
            mime={'wav':'audio/wav','mp3':'audio/mpeg','m4a':'audio/mp4','mp4':'audio/mp4','webm':'audio/webm'}.get(ext)
            if not mime:raise ValidationError('音轨支持 WAV、MP3、M4A、MP4 或 WebM')
        asset=self.media_uploads.add(script,kind,name,blob,mime,preview,metadata)
        images=[]
        try:
            for data,m in frames:
                images.append(self.media_uploads.add(script,'video_frame',f'{name} @ {m["timestamp"]:.2f}s',data,'image/jpeg',data,dict(m,parent_id=asset['id'])))
        except Exception:
            self.media_uploads.discard(script_id,[asset['id']]+[image['id'] for image in images])
            raise
        return dict(asset=asset,frames=images)

    def asset(self,asset_id,preview=False):
        with self.db() as c:
            record=self.one(c,'assets',asset_id)
            return self.asset_summary(record),record['preview'] if preview and record['preview'] else record['content']

    def media_for(self, c, package, script_id):
        media = self.validate_assets(c, script_id, package)
        source = package.get('source', {})
        file_id = source.get('image_file_id') or source.get('file_id')
        if file_id:
            file = c.execute('SELECT name FROM review_files WHERE id=?', (file_id,)).fetchone()
            if file is None:
                raise ValidationError('稿件原文件不存在，请重新接入')
            if source.get('image_file_id') or file['name'].lower().endswith(('.docx', '.xlsx')):
                record = c.execute('SELECT images,error FROM review_image_index WHERE file_id=?', (file_id,)).fetchone()
                if record is None or record['error']:
                    raise ValidationError(record['error'] if record else '原件缺少配图索引，请重新接入有效的文档')
                allowed = set(source['xlsx_image_indices']) if 'xlsx_image_indices' in source else None
                for index, image in enumerate(json.loads(record['images'])):
                    if allowed is not None and index not in allowed:
                        continue
                    name = image['placeholder'] if source.get('image_file_id') else ''
                    media.append(dict(
                        id=f'embedded:{file_id}:{index}', script_id=script_id, kind='image',
                        name=name or f'文档配图 {index+1}', sha256=image['sha256'],
                        metadata=dict(file_id=file_id, image_index=index, archive_path=image['path'], placeholder=name),
                        preview_url=f'/api/review/file/{file_id}?image={index}',
                        embedded=True,
                    ))
        unique = []
        hashes = set()
        for item in media:
            if item['kind'] in ('cover', 'image'):
                if item['sha256'] in hashes:
                    continue
                hashes.add(item['sha256'])
            unique.append(item)
        return unique

    def review_image(self, item):
        if not item.get('embedded'):
            return self.asset(item['id'], True)[1]
        with self.db() as c:
            file = self.one(c, 'review_files', item['metadata']['file_id'])
        images = embedded_images(file['content'])
        index = item['metadata']['image_index']
        if not 0 <= index < len(images):
            raise ValidationError('本轮图片不存在，请重新接入稿件')
        blob = images[index][1]
        if hashlib.sha256(blob).hexdigest() != item['sha256']:
            raise ValidationError('本轮图片与留档记录不一致，请重新接入稿件')
        return image_preview(blob)[0]
