# -*- coding: utf-8 -*-
"""目标路径计算 + 复制/移动 + 重名处理。"""
import os, re, shutil
from .models import CAT_PERSON, CAT_GROUP, YEAR_CATS


def _safe(name):
    s = re.sub(r'[<>:"/\\|?*]', '_', name or '').strip()
    return s or "未命名"


def dest_dir(out, category, person, year, year_split, is_video=False):
    base = os.path.join(out, "视频") if is_video else out
    if category == CAT_PERSON:
        d = os.path.join(base, CAT_PERSON, _safe(person))
    elif category == CAT_GROUP and person:
        # 双人合照：合照/<甲&乙>/
        d = os.path.join(base, CAT_GROUP, _safe(person))
    else:
        d = os.path.join(base, category)
    if year_split and category in YEAR_CATS:
        d = os.path.join(d, year or "未知年份")
    return d


def place(out, src, category, person, year, year_split=True, move=False, is_video=False):
    d = dest_dir(out, category, person, year, year_split, is_video)
    os.makedirs(d, exist_ok=True)
    name = os.path.basename(src)
    t = os.path.join(d, name)
    if os.path.exists(t):
        b, e = os.path.splitext(name); i = 1
        while os.path.exists(os.path.join(d, "%s_%d%s" % (b, i, e))):
            i += 1
        t = os.path.join(d, "%s_%d%s" % (b, i, e))
    if move:
        shutil.move(src, t)
    else:
        shutil.copy2(src, t)
    return t
