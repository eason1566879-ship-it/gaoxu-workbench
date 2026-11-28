"""Local decoding. Images are normalised for model input; source bytes remain archived."""
import io
import math
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from domain import ValidationError

video_lock=threading.Semaphore(1)

@lru_cache(maxsize=1)
def capabilities():
    import importlib.util
    try:import cv2; native=True
    except ImportError:native=False
    return dict(images=bool(importlib.util.find_spec('PIL')),native_video_frames=native,browser_video_frames=True)

def image_preview(blob):
    try:
        from PIL import Image,ImageOps
        with Image.open(io.BytesIO(blob)) as image:
            if image.width*image.height>40000000:raise ValidationError('图片像素过大，最多 4000 万像素')
            if image.format not in ('PNG','JPEG','WEBP'):raise ValidationError('支持 PNG、JPEG 和 WebP 图片')
            image=ImageOps.exif_transpose(image).convert('RGB');image.thumbnail((1600,1600))
            output=io.BytesIO();image.save(output,'JPEG',quality=88)
            return output.getvalue(),dict(width=image.width,height=image.height)
    except ImportError:raise ValidationError('需要 Pillow 才能读取图片，请按使用说明安装多媒体依赖') from None
    except ValidationError:raise
    except Exception:raise ValidationError('图片无法读取，请使用有效的 PNG、JPEG 或 WebP 文件') from None

def video_frames(blob,name):
    try:import cv2
    except ImportError:raise ValidationError('本机未安装 OpenCV，不能自动抽帧；请按使用说明安装多媒体依赖') from None
    suffix=Path(name).suffix.lower()
    if suffix not in ('.mp4','.mov','.webm'):raise ValidationError('视频支持 MP4、MOV 和 WebM')
    with video_lock,tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/('input'+suffix);path.write_bytes(blob)
        capture=cv2.VideoCapture(str(path))
        try:
            fps=capture.get(cv2.CAP_PROP_FPS);count=capture.get(cv2.CAP_PROP_FRAME_COUNT)
            if not capture.isOpened() or not math.isfinite(fps) or fps<=0 or count<=0:raise ValidationError('视频无法解码，请转为常见的 H.264 MP4 格式')
            duration=count/fps
            if duration>300:raise ValidationError('单个视频最多支持 5 分钟，请先剪辑后上传')
            count_samples=min(10,max(2,math.ceil(duration/3)))
            output=[]
            for i in range(count_samples):
                seconds=max(0,(duration-1/fps)*i/max(1,count_samples-1))
                capture.set(cv2.CAP_PROP_POS_MSEC,seconds*1000)
                ok,frame=capture.read()
                if not ok:continue
                h,w=frame.shape[:2];factor=min(1,1280/max(w,h));frame=cv2.resize(frame,(max(1,int(w*factor)),max(1,int(h*factor))))
                ok,encoded=cv2.imencode('.jpg',frame,[int(cv2.IMWRITE_JPEG_QUALITY),85])
                if ok:output.append((encoded.tobytes(),dict(timestamp=round(seconds,3),duration=round(duration,3),width=frame.shape[1],height=frame.shape[0])))
            if not output:raise ValidationError('没有抽取到可用画面，请更换视频编码')
            return output,dict(duration=round(duration,3),sample_count=len(output),method='等时间间隔抽帧，未逐帧检查')
        finally:capture.release()
