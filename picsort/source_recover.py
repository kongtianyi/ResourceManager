# -*- coding: utf-8 -*-
"""找回人物库样例的原图路径（v0.5.1 之前录入的样例没有记录来源）。

两类样例分别比对：
- 聚类/纠错裁出来的人脸（face_*.png）：当年是 crop_from(to_bgr(原图), bbox, pad=0.35) 得到的，
  在候选照片上重新检测人脸并按同样方式裁剪，裁剪尺寸一致（±2px）且灰度归一化相关 ≥ 阈值
  即认定为同一张原图——比的是像素而不是"像不像同一个人"，同一人的其他照片不会被误认。
- 整张复制进来的样例（添加样例图）：按文件大小 + 内容哈希精确匹配。

候选顺序：先查整理台账里归到该人物（含合照）的照片，再查目录其余照片；全部找到即提前结束。
"""
import os
import hashlib

import numpy as np

from .models import IMG_EXT
from .decoder import open_image, to_bgr
from .cluster import crop_from

NCC_MIN = 0.90            # 灰度归一化相关阈值（同一原图裁出的同一块 ≈ 0.99）
DIM_TOL = 2               # 裁剪尺寸容差（像素）
_SKIP_DIRS = {"_deprecated", "_OCR文本", "_ASR转写"}


def _gray_vec(rgb, size=32):
    """裁剪图 → 32x32 灰度 → 零均值单位向量（用于归一化相关）。"""
    from PIL import Image
    g = Image.fromarray(np.ascontiguousarray(rgb)).convert("L").resize((size, size), Image.BILINEAR)
    v = np.asarray(g, dtype=np.float32).ravel()
    v -= v.mean()
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-6 else v


def _file_hash(path):
    h = hashlib.blake2b(digest_size=16)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class _Crop:
    __slots__ = ("name", "fn", "h", "w", "vec")

    def __init__(self, name, fn, rgb):
        self.name, self.fn = name, fn
        self.h, self.w = int(rgb.shape[0]), int(rgb.shape[1])
        self.vec = _gray_vec(rgb)


def pending_samples(gallery, names):
    """返回 [(name, fn, path)]：没有来源记录、或记录的原图已不存在的样例。"""
    out = []
    for name in names:
        for fn, path in gallery.sample_paths(name):
            src = gallery.source_of(name, fn)
            if not src or not os.path.exists(src):
                out.append((name, fn, path))
    return out


def _walk_images(dirs):
    seen = set()
    for root in dirs:
        if not root or not os.path.isdir(root):
            continue
        for dp, dn, fns in os.walk(root):
            dn[:] = [d for d in dn if d not in _SKIP_DIRS]
            for fn in fns:
                if os.path.splitext(fn)[1].lower() in IMG_EXT:
                    p = os.path.normpath(os.path.join(dp, fn))
                    k = os.path.normcase(p)
                    if k not in seen:
                        seen.add(k)
                        yield p


def _ledger_priority(dirs, names):
    """整理台账里归到这些人物（含合照）的照片路径，优先比对。"""
    from .ledger import Ledger
    out = []
    want = set(names)
    for root in dirs:
        lp = os.path.join(root or "", ".picsort_ledger.db")
        if not os.path.exists(lp):
            continue
        led = Ledger(lp)
        try:
            for cat, person, _n in led.categories():
                ppl = set((person or "").split("&"))
                if ppl & want:
                    for row in led.rows(cat, person, limit=100000):
                        if row[7] and os.path.exists(row[7]):
                            out.append(os.path.normpath(row[7]))
        finally:
            led.close()
    return out


def recover_sources(gallery, names, dirs, face_engine, progress=None, should_stop=None,
                    logger=None):
    """为 names 里缺原图记录的样例找回来源并写入 gallery.sources。

    face_engine 需已 load()（只用到 face_engine.app.get(bgr) 返回的 bbox）。
    progress(done, total, found, pending)；返回 dict 统计。
    """
    def _log(m):
        if logger:
            logger.info(m)

    crops, wholes = [], {}            # wholes: size -> [(name, fn, hash)]
    todo = pending_samples(gallery, names)
    for name, fn, path in todo:
        try:
            if fn.startswith("face_"):
                rgb = np.asarray(open_image(path).convert("RGB"))
                crops.append(_Crop(name, fn, rgb))
            else:
                wholes.setdefault(os.path.getsize(path), []).append((name, fn, _file_hash(path)))
        except Exception:
            continue
    n_pending = len(crops) + sum(len(v) for v in wholes.values())
    stats = {"pending": n_pending, "found": 0, "scanned": 0, "stopped": False}
    if not n_pending:
        return stats
    _log("待找回：%d 张人脸裁剪 + %d 张整图样例。" % (len(crops), n_pending - len(crops)))

    first = _ledger_priority(dirs, names)
    first_keys = set(os.path.normcase(p) for p in first)
    order = first + [p for p in _walk_images(dirs) if os.path.normcase(p) not in first_keys]
    total = len(order)
    _log("候选照片 %d 张（其中台账优先 %d 张）。" % (total, len(first)))

    def _found(name, fn, src):
        gallery.sources.setdefault(name, {})[fn] = os.path.abspath(src)
        stats["found"] += 1

    for i, p in enumerate(order):
        if should_stop and should_stop():
            stats["stopped"] = True
            break
        left = len(crops) + sum(len(v) for v in wholes.values())
        if not left:
            break
        stats["scanned"] = i + 1
        # 整图样例：大小相同再比哈希
        if wholes:
            try:
                sz = os.path.getsize(p)
            except OSError:
                sz = -1
            if sz in wholes:
                try:
                    hh = _file_hash(p)
                except Exception:
                    hh = None
                keep = []
                for name, fn, h in wholes[sz]:
                    if hh and h == hh:
                        _found(name, fn, p)
                    else:
                        keep.append((name, fn, h))
                if keep:
                    wholes[sz] = keep
                else:
                    wholes.pop(sz, None)
        # 人脸裁剪：重新检测并按原方式裁剪，比尺寸 + 像素相关
        if crops:
            try:
                bgr = to_bgr(open_image(p))
                rgb = bgr[:, :, ::-1]
                faces = face_engine.app.get(bgr)
            except Exception:
                faces = []
            for f in faces:
                if not crops:
                    break
                c = crop_from(rgb, tuple(float(v) for v in f.bbox))
                ch, cw = c.shape[:2]
                cand = [k for k in crops if abs(k.h - ch) <= DIM_TOL and abs(k.w - cw) <= DIM_TOL]
                if not cand:
                    continue
                v = _gray_vec(c)
                best = max(cand, key=lambda k: float(k.vec @ v))
                if float(best.vec @ v) >= NCC_MIN:
                    _found(best.name, best.fn, p)
                    crops.remove(best)
        if progress and (i % 10 == 0 or i == total - 1):
            progress(i + 1, total, stats["found"], n_pending - stats["found"])
    gallery.save()
    stats["left"] = n_pending - stats["found"]
    _log("找回 %d / %d 张样例的原图。" % (stats["found"], n_pending))
    return stats
