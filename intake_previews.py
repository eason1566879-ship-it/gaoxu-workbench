"""Short-lived manuscript previews. No original reaches disk before confirmation."""
import json
from threading import Lock, Timer
from time import time

from domain import ValidationError, uid


class IntakePreviews:
    MAX_BYTES = 96_000_000
    MAX_ITEMS = 64
    LIFETIME = 30 * 60

    def __init__(self):
        self.lock = Lock()
        self.items = {}

    def stage(self, result, request, attachment=None):
        size = len(json.dumps(result, ensure_ascii=False).encode('utf-8'))
        if attachment:
            size += len(attachment[2])
        token = 'preview:' + uid()
        timer = Timer(self.LIFETIME, self.discard, args=(token,))
        timer.daemon = True
        with self.lock:
            if len(self.items) >= self.MAX_ITEMS or size + sum(v['size'] for v in self.items.values()) > self.MAX_BYTES:
                raise ValidationError('预览空间已满，请关闭其他导入窗口后重新读取')
            self.items[token] = dict(result=result, attachment=attachment, size=size, timer=timer,
                                     script_id=request.get('script_id'), base_version_id=request.get('base_version_id'),
                                     identity=request.get('identity', 'user'))
            timer.start()
        public = dict(result, source=dict(result['source'], preview_token=token),
                      preview_expires_at_ms=int((time() + self.LIFETIME) * 1000))
        if request.get('script_id'):
            public['read_id'] = token
        return public

    def get(self, token):
        with self.lock:
            item = self.items.get(token)
            if item is None:
                raise ValidationError('预览已关闭或过期，请重新读取文件或飞书文档')
            return item

    def discard(self, token):
        with self.lock:
            item = self.items.pop(token, None)
            if item:
                item['timer'].cancel()
