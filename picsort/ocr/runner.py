# -*- coding: utf-8 -*-
"""图片/视频 OCR 流水线：扫目录 → (增量)识别文字 → 写统一资源索引（可选导出 .txt）。

视频（可选）：按间隔抽帧识别，连续出现的同一段文字合并成带时间戳的片段，
以来源 ocr 写入——与语音转写（来源 asr）互不覆盖、各自增量。

安全：不改动源图片。增量逻辑与音频一致（路径+大小+mtime；同指纹改名/移动复用）。
无文字的图片（风景等）识别为空，记 empty 并跳过，不污染索引。
"""
import os

from ..models import IMG_EXT, VIDEO_EXT
from ..hashing import fast_fingerprint
from ..decoder import sniff_kind
from ..resindex import Unit, KIND_IMAGE, KIND_VIDEO
from .engine import OCRUnavailable
from .video import ocr_video, VideoOpenError


def scan(inputs, exclude_dirs, include_videos=False):
    """返回 [(path, kind)]，kind ∈ {image, video}。"""
    excl = set(exclude_dirs or [])
    out = []
    for root in inputs:
        if not root or not os.path.isdir(root):
            continue
        for dp, dn, fns in os.walk(root):
            dn[:] = [d for d in dn if d not in excl]
            for fn in fns:
                ext = os.path.splitext(fn)[1].lower()
                if ext in IMG_EXT:
                    out.append((os.path.join(dp, fn), KIND_IMAGE))
                elif include_videos and ext in VIDEO_EXT:
                    out.append((os.path.join(dp, fn), KIND_VIDEO))
    out.sort()
    return out


def _fmt_t(sec):
    sec = int(sec or 0)
    return ("%d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)) if sec >= 3600 \
        else ("%02d:%02d" % (sec // 60, sec % 60))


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
        f.write("\n".join(b.text if getattr(b, "t_start", None) is None
                          else "[%s-%s] %s" % (_fmt_t(b.t_start), _fmt_t(b.t_end), b.text)
                          for b in boxes))
    return p


def run(cfg, index, engine, logger=None, progress=None, should_stop=None):
    """progress(done, total, current, sub_frac); should_stop()->bool。返回 summary。"""
    def _log(level, msg):
        if logger:
            getattr(logger, level, logger.info)(msg)

    overwrite = (cfg.mode == "overwrite")
    with_video = bool(getattr(cfg, "include_videos", False))
    items = scan(cfg.inputs, cfg.exclude_dirs, with_video)
    total = len(items)
    n_vid = sum(1 for _p, k in items if k == KIND_VIDEO)
    _log("info", "扫描到 %d 张图片%s。" % (total - n_vid, ("、%d 个视频" % n_vid) if with_video else ""))
    counts = {"done": 0, "skip": 0, "moved": 0, "empty": 0, "fail": 0, "units": 0,
              "video": 0}
    if total == 0:
        return {"total": 0, "counts": counts, "stats": index.stats()}

    for i, (path, kind) in enumerate(items):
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

        if kind == KIND_VIDEO:
            res = _do_video(cfg, index, engine, path, name, size, mtime, h, counts, _log,
                            (lambda f: progress(i, total, name, f)) if progress else None,
                            should_stop)
            if res == "stopped":
                _log("warn", "已手动中止（当前视频未写入，下次会重新识别）。")
                break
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
    _log("info", "OCR 结束：新识别 %d（其中视频 %d），跳过 %d，移动复用 %d，无文字 %d，失败 %d。"
         % (counts["done"], counts["video"], counts["skip"], counts["moved"],
            counts["empty"], counts["fail"]))
    return summary


def _do_video(cfg, index, engine, path, name, size, mtime, h, counts, _log, sub, should_stop):
    """识别一个视频并入库。返回 'done' | 'empty' | 'fail' | 'stopped'。"""
    try:
        res = ocr_video(path, engine,
                        interval=float(getattr(cfg, "video_interval", 2.0) or 2.0),
                        max_frames=int(getattr(cfg, "video_max_frames", 3600) or 3600),
                        progress=sub, should_stop=should_stop)
    except OCRUnavailable:
        raise
    except VideoOpenError as e:
        counts["fail"] += 1
        index.mark_status(path, name, size, mtime, h, KIND_VIDEO, "fail", str(e))
        _log("warn", "视频无法打开：%s" % name)
        return "fail"
    except Exception as e:
        counts["fail"] += 1
        index.mark_status(path, name, size, mtime, h, KIND_VIDEO, "fail", str(e)[:300])
        _log("error", "视频识别失败：%s —— %s" % (name, e))
        return "fail"
    if res is None:
        return "stopped"
    units, duration, (w, hh), st = res
    if not units:
        counts["empty"] += 1
        index.mark_status(path, name, size, mtime, h, KIND_VIDEO, "empty", "画面无文字")
        _log("info", "视频无文字：%s（抽 %d 帧）" % (name, st["frames"]))
        return "empty"
    txt = _maybe_write_txt(cfg, path, units)
    index.upsert_asset(path, name, size, mtime, h, KIND_VIDEO, units, duration=duration,
                       width=w, height=hh, status="done", transcript=txt)
    counts["done"] += 1
    counts["video"] += 1
    counts["units"] += len(units)
    _log("info", "完成视频：%s（%s，抽 %d 帧、实际识别 %d 帧，%d 段文字）"
         % (name, _fmt_t(duration), st["frames"], st["ocr"], len(units)))
    return "done"
