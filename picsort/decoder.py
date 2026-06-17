# -*- coding: utf-8 -*-
"""统一图像解码：Pillow + HEIF 兜底 + 截断容错。"""
import numpy as np
from PIL import Image, ImageOps, ImageFile
ImageFile.LOAD_TRUNCATED_IMAGES = True

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIC = True
except Exception:
    HEIC = False


_HEIC_BRANDS = {b'heic', b'heix', b'mif1', b'msf1', b'heim', b'heis', b'hevc', b'hevx', b'avif', b'avis'}
_VIDEO_BRANDS = {b'mp41', b'mp42', b'isom', b'iso2', b'm4v ', b'M4V ', b'mmp4', b'3gp4',
                 b'3gp5', b'avc1', b'dash', b'MSNV'}


def sniff_kind(path: str) -> str:
    """按文件头判断真实类型：'image' | 'video' | 'other' | 'empty'（不看扩展名）。"""
    try:
        with open(path, 'rb') as f:
            head = f.read(32)
    except Exception:
        return 'other'
    if not head:
        return 'empty'
    if len(head) >= 12 and head[4:8] == b'ftyp':
        brand = head[8:12]
        if brand in _HEIC_BRANDS:
            return 'image'                 # HEIC/AVIF 静态图
        if brand in _VIDEO_BRANDS or brand[:2] == b'qt':
            return 'video'                 # MOV/MP4 等
        return 'video'                     # 其它 ftyp 容器多为视频
    if head[:3] == b'\xff\xd8\xff':
        return 'image'                     # JPEG
    if head[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image'
    if head[:6] in (b'GIF87a', b'GIF89a'):
        return 'image'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image'
    if head[:2] == b'BM' or head[:4] in (b'II*\x00', b'MM\x00*'):
        return 'image'                     # BMP / TIFF
    if head.lstrip()[:5].lower() == b'<?xml':
        return 'other'
    return 'other'


def open_image(path: str) -> Image.Image:
    """返回已按 EXIF 方向校正的 PIL.Image；失败抛异常。"""
    try:
        img = Image.open(path)
        img.load()
    except Exception:
        if not HEIC:
            raise
        import pillow_heif
        h = pillow_heif.read_heif(path)   # 按内容解 HEIC（即使扩展名是 .jpg）
        return Image.frombytes(h.mode, h.size, h.data, "raw", h.mode, h.stride)
    try:
        img = ImageOps.exif_transpose(img)
    except Exception:
        pass
    return img


def to_bgr(img: Image.Image, maxside: int = 1400) -> np.ndarray:
    img = img.convert('RGB')
    w, h = img.size
    if max(w, h) > maxside:
        s = maxside / max(w, h)
        img = img.resize((max(1, int(w * s)), max(1, int(h * s))))
    return np.array(img)[:, :, ::-1].copy()   # RGB->BGR
