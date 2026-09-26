# -*- coding: utf-8 -*-
"""分类决策：人脸 → 人物/自己/合照/其他人；无脸 → CLIP 场景。"""
import os, re, datetime
from .models import (CAT_SELF, CAT_GROUP, CAT_PERSON, CAT_OTHERS,
                     CAT_CHAT, CAT_SCREENSHOT, CAT_MEME)

CHAT_HINTS = ('com.tencent.mm', 'com.tencent.mobileqq', 'tencent.mm', 'mobileqq',
              'wechat', 'weixin', 'micromsg', 'com.tencent.wework')

YEAR_MAX = datetime.date.today().year + 1     # 合理年份上限（动态，避免写死过期）


def is_chat_name(n): n = n.lower(); return any(h in n for h in CHAT_HINTS)
def is_shot_name(n):
    n = n.lower(); return n.startswith('screenshot') or n.startswith('scr_') or 'screencap' in n or 'screen_shot' in n


def year_from_name(name):
    m = re.search(r'(?:IMG|WIN|VID|MVIMG|PANO|Screenshot|SAVE|mmexport|wx_camera|Camera|DSC|P|C)[_\- ]?(20\d\d)(0[1-9]|1[0-2])([0-3]\d)', name)
    if m and int(m.group(1)) <= YEAR_MAX: return m.group(1)
    m = re.search(r'(20\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?([0-3]\d)', name)
    if m and int(m.group(1)) <= YEAR_MAX: return m.group(1)
    m = re.search(r'(1[0-9]{9})\d{0,3}', name)
    if m:
        try:
            y = datetime.datetime.fromtimestamp(int(m.group(1)[:10])).year
            if 2008 <= y <= YEAR_MAX: return str(y)
        except Exception: pass
    return None


def get_year(path, img):
    try:
        ex = img._getexif() if hasattr(img, '_getexif') else None
        if ex:
            for t in (36867, 36868, 306):
                v = ex.get(t)
                if v and isinstance(v, str) and v[:4].isdigit():
                    y = int(v[:4])
                    if 1995 <= y <= YEAR_MAX: return str(y)
    except Exception: pass
    y = year_from_name(os.path.basename(path))
    if y: return y
    try:
        y = datetime.datetime.fromtimestamp(os.path.getmtime(path)).year
        if 1995 <= y <= YEAR_MAX: return str(y)
    except Exception: pass
    return "未知年份"


def classify(path, img, face_engine, gallery, scene_engine, cfg):
    """返回 (category, person, year, sim, note)。category 为顶层文件夹名；person 仅人物类有值。"""
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    year = get_year(path, img)

    if ext == '.gif':
        return CAT_MEME, "", year, 0.0, "gif"

    faces = face_engine.faces(img) if face_engine and face_engine.app else []
    n = len(faces)
    if n >= 1:
        # 逐张人脸做识别
        names, best = [], 0.0
        for e in faces:
            nm, sc = gallery.best_match(e)
            if sc > best:
                best = sc
            if nm and sc >= gallery.threshold_of(nm, cfg.self_threshold):
                names.append(nm)
        if n == 1:
            if names:
                nm = names[0]
                if gallery.is_self(nm):
                    return CAT_SELF, nm, year, best, "self sim=%.2f" % best
                return CAT_PERSON, nm, year, best, "person=%s sim=%.2f" % (nm, best)
            return CAT_OTHERS, "", year, best, "face sim=%.2f" % best
        # n >= 2 合照：全部人脸都认出且 2~4 位不同人物 -> 以姓名命名文件夹
        uniq = sorted(set(names))
        if len(names) == n and 2 <= len(uniq) <= 4:
            pair = "&".join(uniq)
            return CAT_GROUP, pair, year, best, "pair=%s" % pair
        return CAT_GROUP, "", year, best, "faces=%d" % n

    # 无人脸 -> CLIP
    lab = scene_engine.label(img)
    if is_chat_name(name):
        lab = CAT_CHAT
    elif is_shot_name(name) and lab not in (CAT_CHAT, CAT_SCREENSHOT):
        lab = CAT_SCREENSHOT
    return lab, "", year, 0.0, "clip"
