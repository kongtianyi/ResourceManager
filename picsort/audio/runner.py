# -*- coding: utf-8 -*-
"""音频转写流水线：扫目录 → (增量)转写 → 写 txt/srt → 建索引。

与照片模块一致的安全原则：默认不改动源音频；转写产物写到独立输出目录。
增量：路径+大小+mtime 未变则跳过；改名/移动(同指纹)直接复用旧转写，免重转。
"""
import os
import time

from ..models import AUDIO_EXT, VIDEO_EXT, AudioConfig
from ..hashing import fast_fingerprint
from ..resindex import Unit
from .asr import segments_to_srt, segments_to_text, ASRUnavailable


def scan(inputs, exclude_dirs, include_videos=True):
    """遍历目录，返回 [(path, kind)]；kind in {'audio','video'}。"""
    exts = set(AUDIO_EXT)
    if include_videos:
        exts |= set(VIDEO_EXT)
    excl = set(exclude_dirs or [])
    out = []
    for root in inputs:
        if not root or not os.path.isdir(root):
            continue
        for dp, dn, fns in os.walk(root):
            dn[:] = [d for d in dn if d not in excl]
            for fn in fns:
                ext = os.path.splitext(fn)[1].lower()
                if ext in exts:
                    kind = 'video' if ext in VIDEO_EXT else 'audio'
                    out.append((os.path.join(dp, fn), kind))
    out.sort()
    return out


def _transcript_dir(cfg, path):
    if cfg.output:
        # 集中输出：保留文件名，平铺到输出目录（同名加序号在 _unique 里处理）
        return cfg.output
    return os.path.join(os.path.dirname(path), "_ASR转写")


def _unique(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 1
    while os.path.exists("%s_%d%s" % (base, i, ext)):
        i += 1
    return "%s_%d%s" % (base, i, ext)


def _write_outputs(cfg, src_path, segments):
    """按配置写 txt / srt，返回已写文件路径列表。"""
    written = []
    if not (cfg.write_txt or cfg.write_srt) or not segments:
        return written
    d = _transcript_dir(cfg, src_path)
    os.makedirs(d, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src_path))[0]
    if cfg.write_txt:
        p = _unique(os.path.join(d, stem + ".txt"))
        with open(p, 'w', encoding='utf-8') as f:
            f.write(segments_to_text(segments))
        written.append(p)
    if cfg.write_srt:
        p = _unique(os.path.join(d, stem + ".srt"))
        with open(p, 'w', encoding='utf-8') as f:
            f.write(segments_to_srt(segments))
        written.append(p)
    return written


def _try_diarizer(cfg, logger):
    """按配置尝试加载说话人分离；失败只警告一次并禁用，不影响转写。"""
    if not getattr(cfg, 'diarize', False):
        return None
    from .diarize import load_diarizer, DiarizeUnavailable
    try:
        return load_diarizer(logger)
    except DiarizeUnavailable as e:
        if logger:
            logger.warn("说话人分离不可用，本次转写不带说话人标签：%s" % e)
        return None


def run(cfg: AudioConfig, index, engine, logger=None, progress=None, should_stop=None):
    """执行转写。
    progress(done_files, total_files, current_name, sub_frac) — sub_frac 为当前文件内进度(0~1)。
    should_stop() -> bool 用于中止。
    返回 summary dict。
    """
    def _log(level, msg):
        if logger:
            getattr(logger, level, logger.info)(msg)

    overwrite = (cfg.mode == 'overwrite')
    files = scan(cfg.inputs, cfg.exclude_dirs, cfg.include_videos)
    total = len(files)
    _log('info', "扫描到 %d 个音/视频文件（含视频音轨=%s）。" % (total, cfg.include_videos))

    counts = {'done': 0, 'skip': 0, 'moved': 0, 'fail': 0, 'empty': 0, 'segments': 0}
    if total == 0:
        return {'total': 0, 'counts': counts, 'stats': index.stats()}

    diarizer = _try_diarizer(cfg, logger)

    for i, (path, kind) in enumerate(files):
        if should_stop and should_stop():
            _log('warn', "已手动中止。")
            break
        name = os.path.basename(path)
        if progress:
            progress(i, total, name, 0.0)
        try:
            st = os.stat(path)
        except OSError:
            counts['fail'] += 1
            continue
        size, mtime = st.st_size, st.st_mtime

        need, reason = index.needs_process(path, size, mtime, overwrite)
        if not need:
            counts['skip'] += 1
            if progress:
                progress(i + 1, total, name, 1.0)
            continue

        # 计算指纹（快，仅头尾+大小）：用于改名/移动复用
        try:
            h = fast_fingerprint(path)
        except Exception:
            h = ""

        if not overwrite and h and index.relink_if_moved(path, name, size, mtime, h):
            counts['moved'] += 1
            _log('info', "复用既有转写（文件被移动/改名）：%s" % name)
            if progress:
                progress(i + 1, total, name, 1.0)
            continue

        # 真正转写
        try:
            def _sub(done_sec, total_sec):
                if progress and total_sec > 0:
                    progress(i, total, name, max(0.0, min(1.0, done_sec / total_sec)))
            t0 = time.time()
            segments, meta = engine.transcribe(path, progress=_sub)
            dt = time.time() - t0
        except ASRUnavailable:
            raise
        except Exception as e:
            counts['fail'] += 1
            index.mark_status(path, name, size, mtime, h, kind, 'fail', str(e)[:300])
            _log('error', "转写失败：%s —— %s" % (name, e))
            continue

        if diarizer is not None and segments:
            try:
                from .diarize import diarize_file, assign_speakers
                turns = diarize_file(diarizer, path)
                segments = assign_speakers(segments, turns)
                n_spk = len({t[2] for t in turns})
                _log('info', "说话人分离：%s 共 %d 人。" % (name, n_spk))
            except Exception as e:
                _log('warn', "说话人分离失败（该文件不带标签）：%s" % str(e)[:120])

        if not segments:
            counts['empty'] += 1
            index.mark_status(path, name, size, mtime, h, kind, 'empty', '无可识别语音')
            _log('warn', "无语音内容：%s" % name)
            if progress:
                progress(i + 1, total, name, 1.0)
            continue

        written = _write_outputs(cfg, path, segments)
        transcript_ref = written[0] if written else ''
        units = [Unit.from_time(s.start, s.end, s.text) for s in segments]
        index.upsert_asset(path, name, size, mtime, h, kind, units,
                           duration=meta.get('duration', 0.0),
                           language=meta.get('language', ''),
                           status='done', transcript=transcript_ref)
        counts['done'] += 1
        counts['segments'] += len(segments)
        _log('info', "完成：%s（%d 段 / %.0fs 时长 / 用时 %.1fs / 语言 %s）"
             % (name, len(segments), meta.get('duration', 0.0), dt, meta.get('language', '')))
        if progress:
            progress(i + 1, total, name, 1.0)

    summary = {'total': total, 'counts': counts, 'stats': index.stats()}
    _log('info', "转写结束：新转 %d，跳过 %d，移动复用 %d，空 %d，失败 %d。"
         % (counts['done'], counts['skip'], counts['moved'], counts['empty'], counts['fail']))
    return summary
