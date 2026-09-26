# -*- coding: utf-8 -*-
"""视频处理：抽帧 + 复用人脸/CLIP 分类 + 取拍摄年份。
解码优先 OpenCV(快)，失败回退 PyAV(对 iPhone HEVC 更稳)。"""
import os, datetime
from PIL import Image
from .models import (CAT_SELF, CAT_GROUP, CAT_PERSON, CAT_OTHERS, CAT_SCENERY,
                     CAT_CHAT, CAT_SCREENSHOT, CAT_MEME, CAT_OTHER)
from .classifier import year_from_name, YEAR_MAX


def _frames_cv2(path, fracs=(0.1, 0.5, 0.9)):
    try:
        import cv2
    except Exception:
        return []
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return []
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    out = []
    idxs = [int(n * f) for f in fracs] if n > 0 else [0]
    for i in idxs:
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, i))
            ok, fr = cap.read()
            if ok and fr is not None:
                out.append(Image.fromarray(fr[:, :, ::-1]))   # BGR->RGB
        except Exception:
            pass
    cap.release()
    return out


def _frames_av(path, fracs=(0.1, 0.5, 0.9), cap_frames=400):
    try:
        import av
    except Exception:
        return []
    out = []
    try:
        c = av.open(path)
        s = c.streams.video[0]
        got = []
        for fr in c.decode(s):
            got.append(fr)
            if len(got) >= cap_frames:
                break
        if got:
            for f in fracs:
                j = min(int(len(got) * f), len(got) - 1)
                try:
                    out.append(got[j].to_image())
                except Exception:
                    pass
        c.close()
    except Exception:
        return out
    return out


def get_frames(path):
    frames = _frames_cv2(path)
    if frames:
        return frames
    return _frames_av(path)


def video_year(path):
    # 1) 容器元数据（Apple MOV: creation_time / com.apple.quicktime.creationdate）
    try:
        import av
        c = av.open(path); meta = dict(c.metadata or {}); c.close()
        for k in ('creation_time', 'com.apple.quicktime.creationdate', 'date'):
            v = meta.get(k)
            if v and str(v)[:4].isdigit():
                y = int(str(v)[:4])
                if 1995 <= y <= YEAR_MAX:
                    return str(y)
    except Exception:
        pass
    # 2) 文件名
    y = year_from_name(os.path.basename(path))
    if y:
        return y
    # 3) 修改时间
    try:
        y = datetime.datetime.fromtimestamp(os.path.getmtime(path)).year
        if 1995 <= y <= YEAR_MAX:
            return str(y)
    except Exception:
        pass
    return "未知年份"


def classify_video(path, face_engine, gallery, scene_engine, cfg):
    """返回 (category, person, year, sim, note)。category 用照片同一套类目。"""
    year = video_year(path)
    frames = get_frames(path)
    if not frames:
        return CAT_OTHER, "", year, 0.0, "video:no-frame"

    max_n = 0
    max_names = []                      # 人脸最多那一帧里、识别出的人名
    best_name, best_score = None, -1.0
    for fr in frames:
        embs = face_engine.faces(fr) if (face_engine and face_engine.app) else []
        names = []
        for e in embs:
            nm, sc = gallery.best_match(e)
            if sc > best_score:
                best_name, best_score = nm, sc
            if nm and sc >= gallery.threshold_of(nm, cfg.self_threshold):
                names.append(nm)
        if len(embs) > max_n:
            max_n = len(embs); max_names = names

    if max_n >= 2:
        uniq = sorted(set(max_names))
        if len(max_names) == max_n and 2 <= len(uniq) <= 4:
            pair = "&".join(uniq)
            return CAT_GROUP, pair, year, 0.0, "video:pair=%s" % pair
        return CAT_GROUP, "", year, 0.0, "video:faces>=2"
    if max_n == 1:
        if best_name and best_score >= gallery.threshold_of(best_name, cfg.self_threshold):
            if gallery.is_self(best_name):
                return CAT_SELF, best_name, year, best_score, "video:self %.2f" % best_score
            return CAT_PERSON, best_name, year, best_score, "video:person %.2f" % best_score
        return CAT_OTHERS, "", year, best_score, "video:face %.2f" % best_score

    # 无人脸 -> 取中间帧用 CLIP；聊天/截图/表情包对视频无意义，统一归其他
    lab = scene_engine.label(frames[len(frames) // 2])
    if lab in (CAT_CHAT, CAT_SCREENSHOT, CAT_MEME):
        lab = CAT_OTHER
    return lab, "", year, 0.0, "video:clip"
