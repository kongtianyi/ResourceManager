# -*- coding: utf-8 -*-
"""图片 OCR 流水线：扫目录 → (增量)识别文字 → 写统一资源索引（可选导出 .txt）。

安全：不改动源图片。增量逻辑与音频一致（路径+大小+mtime；同指纹改名/移动复用）。
无文字的图片（风景等）识别为空，记 empty 并跳过，不污染索引。
"""
import os

from ..models import IMG_EXT
from ..hashing import fast_fingerprint
from ..decoder import sniff_kind
from ..resindex import Unit, KIND_IMAGE
from .engine import OCRUnavailable


def scan(inputs, exclude_dirs):
    excl = set(exclude_dirs or [])
    out = []
    for root in inputs:
        if not root or not os.path.isdir(root):
            continue
        for dp, dn, fns in os.walk(root):
            dn[:] = [d for d in dn if d not in excl]
            for fn in fns:
                if os.path.splitext(fn)[1].lower() in IMG_EXT:
                    out.append(os.path.join(dp, fn))
    out.sort()
    return out


def _maybe_write_txt(cfg, src_path, boxes):
    if not getattr(cfg, "write_txt", False) or not boxes:
        return ""
    d = cfg.output or os.path.join(os.path.dirname(src_path), "_OCR文本")
    os.makedirs(d, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src_path))[0]
    p = os.path.join(d, stem + ".txt")
    i = 1
    while os.path.exists(p):
        p = os.path.join(d, "%s_%d.txt" % (stem, i)); i += 1
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(b.text for b in boxes))
    return p


def run(cfg, index, engine, logger=None, progress=None, should_stop=None):
    """progress(done, total, current, sub_frac); should_stop()->bool。返回 summary。"""
    def _log(level, msg):
        if logger:
            getattr(logger, level, logger.info)(msg)

    overwrite = (cfg.mode == "overwrite")
    paths = scan(cfg.inputs, cfg.exclude_dirs)
    total = len(paths)
    _log("info", "扫描到 %d 张图片。" % total)
    counts = {"done": 0, "skip": 0, "moved": 0, "empty": 0, "fail": 0, "units": 0}
    if total == 0:
        return {"total": 0, "counts": counts, "stats": index.stats()}

    for i, path in enumerate(paths):
        if should_stop and should_stop():
            _log("warn", "已手动中止。")
            break
        name = os.path.basename(path)
        if progress:
            progress(i, total, name, 0.0)
        try:
            st = os.stat(path)
        except OSError:
            counts["fail"] += 1
            continue
        size, mtime = st.st_size, st.st_mtime

        need, _ = index.needs_process(path, size, mtime, overwrite)
        if not need:
            counts["skip"] += 1
            if progress:
                progress(i + 1, total, name, 1.0)
            continue

        try:
            h = fast_fingerprint(path)
        except Exception:
            h = ""
        if not overwrite and h and index.relink_if_moved(path, name, size, mtime, h):
            counts["moved"] += 1
            if progress:
                progress(i + 1, total, name, 1.0)
            continue

        # 内容嗅探：扩展名说谎的（实际是视频/损坏）跳过，避免误判
        if sniff_kind(path) != "image":
            counts["fail"] += 1
            index.mark_status(path, name, size, mtime, h, KIND_IMAGE, "fail", "非图片内容")
            if progress:
                progress(i + 1, total, name, 1.0)
            continue

        try:
            boxes, (w, hh) = engine.recognize(path)
        except OCRUnavailable:
            raise
        except Exception as e:
            counts["fail"] += 1
            index.mark_status(path, name, size, mtime, h, KIND_IMAGE, "fail", str(e)[:300])
            _log("error", "识别失败：%s —— %s" % (name, e))
            continue

        if not boxes:
            counts["empty"] += 1
            index.mark_status(path, name, size, mtime, h, KIND_IMAGE, "empty", "无文字")
            if progress:
                progress(i + 1, total, name, 1.0)
            continue

        units = [Unit.from_bbox(b.x, b.y, b.w, b.h, b.text, b.score) for b in boxes]
        txt = _maybe_write_txt(cfg, path, boxes)
        index.upsert_asset(path, name, size, mtime, h, KIND_IMAGE, units,
                           width=w, height=hh, status="done", transcript=txt)
        counts["done"] += 1
        counts["units"] += len(units)
        _log("info", "完成：%s（%d 块文字）" % (name, len(units)))
        if progress:
            progress(i + 1, total, name, 1.0)

    summary = {"total": total, "counts": counts, "stats": index.stats()}
    _log("info", "OCR 结束：新识别 %d，跳过 %d，移动复用 %d，无文字 %d，失败 %d。"
         % (counts["done"], counts["skip"], counts["moved"], counts["empty"], counts["fail"]))
    return summary
