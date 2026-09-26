# -*- coding: utf-8 -*-
"""文档索引流水线：扫目录 → (增量)抽取文本 → 写统一资源索引。
增量/指纹/改名复用逻辑与音频、OCR 模块一致；units 的 t_start 存页码（无页概念则空）。"""
import os

from ..hashing import fast_fingerprint
from ..resindex import Unit, KIND_DOC
from .extract import extract, DOC_EXT, DocUnavailable


def scan(inputs, exclude_dirs):
    excl = set(exclude_dirs or [])
    out = []
    for root in inputs:
        if not root or not os.path.isdir(root):
            continue
        for dp, dn, fns in os.walk(root):
            dn[:] = [d for d in dn if d not in excl]
            for fn in fns:
                if os.path.splitext(fn)[1].lower() in DOC_EXT:
                    out.append(os.path.join(dp, fn))
    out.sort()
    return out


def run(cfg, index, logger=None, progress=None, should_stop=None):
    """progress(done, total, current, sub_frac); should_stop()->bool。返回 summary。"""
    def _log(level, msg):
        if logger:
            getattr(logger, level, logger.info)(msg)

    overwrite = (cfg.mode == "overwrite")
    paths = scan(cfg.inputs, cfg.exclude_dirs)
    total = len(paths)
    _log("info", "扫描到 %d 个文档。" % total)
    counts = {"done": 0, "skip": 0, "moved": 0, "empty": 0, "fail": 0,
              "nodep": 0, "units": 0}
    warned_ext = set()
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

        need, _why = index.needs_process(path, size, mtime, overwrite)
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

        try:
            raw_units, meta = extract(path)
        except DocUnavailable as e:
            counts["nodep"] += 1
            ext = os.path.splitext(path)[1].lower()
            if ext not in warned_ext:
                warned_ext.add(ext)
                _log("warn", str(e))
            index.mark_status(path, name, size, mtime, h, KIND_DOC, "nodep", str(e)[:200])
            if progress:
                progress(i + 1, total, name, 1.0)
            continue
        except Exception as e:
            counts["fail"] += 1
            index.mark_status(path, name, size, mtime, h, KIND_DOC, "fail", str(e)[:300])
            _log("error", "抽取失败：%s —— %s" % (name, e))
            continue

        if not raw_units:
            counts["empty"] += 1
            index.mark_status(path, name, size, mtime, h, KIND_DOC, "empty", "无文本内容")
            if progress:
                progress(i + 1, total, name, 1.0)
            continue

        units = [Unit(text, t_start=(float(pg) if pg else None)) for pg, text in raw_units]
        index.upsert_asset(path, name, size, mtime, h, KIND_DOC, units,
                           width=int(meta.get("pages", 0)), status="done")  # width 复用为页数
        counts["done"] += 1
        counts["units"] += len(units)
        _log("info", "完成：%s（%d 块文本）" % (name, len(units)))
        if progress:
            progress(i + 1, total, name, 1.0)

    summary = {"total": total, "counts": counts, "stats": index.stats()}
    _log("info", "文档索引结束：新增 %d，跳过 %d，移动复用 %d，无文本 %d，缺依赖 %d，失败 %d。"
         % (counts["done"], counts["skip"], counts["moved"], counts["empty"],
            counts["nodep"], counts["fail"]))
    return summary
