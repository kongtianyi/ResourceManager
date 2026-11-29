# -*- coding: utf-8 -*-
"""视频画面 OCR：按间隔抽帧 → 识别文字 → 把连续出现的同一段文字合并成带起止时间的片段。

- 抽帧：OpenCV 顺序 grab，只在采样点 retrieve（比逐点 seek 稳，HEVC 也不跳帧）。
- 省算力：与上一次识别的帧几乎一样（静态字幕/PPT/录屏停留）时不再识别，直接沿用上次结果。
- 合并：同一句文字（归一化后相同）在相邻采样帧里出现，合并为一个片段 [t_start, t_end]，
  中间允许漏识别一帧。只按精确文字合并——只差一个字的两句不同字幕不会被误并；
  OCR 偶尔认错字产生的短碎片（时间上被一句相似文字完全覆盖）在收尾时剔除。
"""
import difflib

import numpy as np

from ..resindex import Unit, normalize_text

MIN_TEXT_LEN = 2          # 归一化后短于此长度的碎字丢弃（单字多为噪声）
SIMILAR_RATIO = 0.8       # 认错字碎片与主文字的相似度阈值（仅用于收尾剔除）
MAX_GAP_SAMPLES = 1       # 允许中间漏识别的采样帧数
STATIC_PIX_DIFF = 24      # 缩略灰度图上，单像素差超过它才算"变了"
STATIC_MAX_PIXELS = 2     # 变了的像素不超过这么多 → 视为画面未变（字幕只占一小块，不能用平均差）


class VideoOpenError(RuntimeError):
    pass


# ---------------------------------------------------------------- 抽帧
def iter_frames(path, interval=2.0, max_frames=3600):
    """逐个产出 (t_seconds, bgr_frame, duration)。打不开抛 VideoOpenError。"""
    import cv2
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise VideoOpenError("无法打开视频")
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        if not fps or fps != fps or fps > 1000:      # 0 / NaN / 异常值
            fps = 30.0
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = n / fps if n > 0 else 0.0
        step = max(1, int(round(interval * fps)))
        idx, emitted = 0, 0
        while emitted < max_frames:
            if idx % step == 0:
                ok, fr = cap.read()
                if not ok or fr is None:
                    break
                yield idx / fps, fr, duration
                emitted += 1
            else:
                if not cap.grab():
                    break
            idx += 1
    finally:
        cap.release()


def _signature(bgr):
    """画面指纹：160x90 灰度缩略图（足以感知字幕变化，又能平滑压缩噪声）。"""
    import cv2
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, (160, 90), interpolation=cv2.INTER_AREA).astype(np.int16)


def is_static(sig_a, sig_b):
    return int((np.abs(sig_a - sig_b) > STATIC_PIX_DIFF).sum()) <= STATIC_MAX_PIXELS


def _resize_for_ocr(bgr, maxside=1600):
    import cv2
    h, w = bgr.shape[:2]
    if max(h, w) <= maxside:
        return bgr, 1.0
    s = maxside / max(h, w)
    return cv2.resize(bgr, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA), s


# ---------------------------------------------------------------- 合并
class _Seg:
    __slots__ = ("text", "key", "t0", "t1", "box", "score", "last_seen")

    def __init__(self, text, key, t, box, score, sample):
        self.text, self.key = text, key
        self.t0 = self.t1 = t
        self.box, self.score, self.last_seen = box, score, sample


class SegmentMerger:
    """把逐帧的 [(text, (x,y,w,h), score)] 合并成时间片段。纯逻辑，便于单测。"""

    def __init__(self, interval):
        self.interval = float(interval)
        self.open = []          # 进行中的片段
        self.done = []
        self.sample = -1

    def _match(self, key):
        for seg in self.open:
            if seg.key == key:
                return seg
        return None

    def feed(self, t, items):
        self.sample += 1
        used = set()
        for text, box, score in items:
            key = normalize_text(text)
            if len(key.replace(" ", "")) < MIN_TEXT_LEN:
                continue
            seg = self._match(key)
            if seg is not None and id(seg) not in used:
                seg.t1 = t
                seg.last_seen = self.sample
                if score > seg.score:            # 留识别置信度最高的那次（原文大小写/标点、位置）
                    seg.text, seg.box, seg.score = text, box, score
                used.add(id(seg))
            else:
                ns = _Seg(text, key, t, box, score, self.sample)
                self.open.append(ns)
                used.add(id(ns))
        keep = []
        for seg in self.open:
            if self.sample - seg.last_seen > MAX_GAP_SAMPLES:
                self.done.append(seg)
            else:
                keep.append(seg)
        self.open = keep

    def _drop_jitter(self, segs):
        """剔除 OCR 认错字的碎片：与另一段相似、且时间被其完全覆盖、且更短。"""
        segs = sorted(segs, key=lambda g: (g.t1 - g.t0), reverse=True)
        kept = []
        for g in segs:
            dup = False
            for k in kept:
                covered = k.t0 <= g.t0 and g.t1 <= k.t1 and (g.t1 - g.t0) < (k.t1 - k.t0)
                if covered and difflib.SequenceMatcher(None, k.key, g.key).ratio() >= SIMILAR_RATIO:
                    dup = True
                    break
            if not dup:
                kept.append(g)
        return kept

    def finish(self, duration=0.0):
        self.done.extend(self.open)
        self.open = []
        units = []
        for seg in self._drop_jitter(self.done):
            end = seg.t1 + self.interval
            if duration and end > duration:
                end = max(seg.t1, duration)
            x, y, w, h = seg.box
            units.append(Unit(seg.text, t_start=round(seg.t0, 2), t_end=round(end, 2),
                              x=x, y=y, w=w, h=h, score=seg.score))
        units.sort(key=lambda u: (u.t_start, u.y or 0, u.x or 0))
        return units


# ---------------------------------------------------------------- 主流程
def ocr_video(path, engine, interval=2.0, max_frames=3600, progress=None, should_stop=None):
    """识别一个视频。返回 (units, duration, (w,h), stats)；中途停止返回 None。

    progress(frac) 汇报当前视频进度 0~1。坐标统一换算回原始分辨率。
    """
    merger = SegmentMerger(interval)
    last_sig, last_items = None, []
    duration, size = 0.0, (0, 0)
    n_frames = n_ocr = 0
    for t, fr, duration in iter_frames(path, interval, max_frames):
        if should_stop and should_stop():
            return None
        n_frames += 1
        if size == (0, 0):
            size = (int(fr.shape[1]), int(fr.shape[0]))
        sig = _signature(fr)
        if last_sig is not None and is_static(sig, last_sig):
            items = last_items                          # 画面没变：沿用上次识别结果
        else:
            small, s = _resize_for_ocr(fr)
            boxes, _ = engine.recognize_array(small)
            k = 1.0 / s
            items = [(b.text, (b.x * k, b.y * k, b.w * k, b.h * k), b.score) for b in boxes]
            last_sig, last_items = sig, items
            n_ocr += 1
        merger.feed(t, items)
        if progress:
            if duration > 0:
                progress(min(1.0, t / duration))
    units = merger.finish(duration)
    if not duration and n_frames:
        duration = n_frames * interval
    return units, duration, size, {"frames": n_frames, "ocr": n_ocr}
