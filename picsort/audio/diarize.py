# -*- coding: utf-8 -*-
"""说话人分离（可选功能）：pyannote.audio 划分说话人区间，再指派给 whisper 转写段。

依赖与授权（都缺省则功能自动禁用，转写正常进行）：
    pip install pyannote.audio
    模型 pyannote/speaker-diarization-3.1 需在 HuggingFace 同意条款，
    并设置环境变量 HF_TOKEN（或 HUGGING_FACE_HUB_TOKEN）。

核心的 assign_speakers() 是纯函数：按时间重叠最大原则给每段配说话人，
文本加 [S1]/[S2] 前缀 —— 前缀进入索引后，全局搜索可直接搜说话人标签。
"""
import os

from .asr import Segment


class DiarizeUnavailable(RuntimeError):
    pass


INSTALL_HINT = (
    "说话人分离需要：pip install pyannote.audio；"
    "在 HuggingFace 同意 pyannote/speaker-diarization-3.1 的条款；"
    "设置环境变量 HF_TOKEN=<你的token>。"
)


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def assign_speakers(segments, turns):
    """segments: 具有 .start/.end/.text 的转写段；turns: [(start, end, speaker)]。
    返回新的 Segment 列表，文本带 [说话人] 前缀；无重叠的段沿用上一段的说话人。"""
    if not turns:
        return list(segments)
    # 说话人名归一为 S1/S2…（按首次出现顺序）
    order, alias = [], {}
    for _s, _e, spk in sorted(turns, key=lambda t: t[0]):
        if spk not in alias:
            order.append(spk)
            alias[spk] = "S%d" % len(order)
    out, last = [], None
    for seg in segments:
        best_spk, best_ov = None, 0.0
        for t0, t1, spk in turns:
            ov = _overlap(seg.start, seg.end, t0, t1)
            if ov > best_ov:
                best_ov, best_spk = ov, spk
        spk = alias.get(best_spk) if best_spk else last
        last = spk or last
        prefix = ("[%s] " % spk) if spk else ""
        out.append(Segment(seg.start, seg.end, prefix + seg.text))
    return out


def load_diarizer(logger=None):
    """加载 pyannote 管线；不可用抛 DiarizeUnavailable。"""
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if not token:
        raise DiarizeUnavailable("未设置 HF_TOKEN。" + INSTALL_HINT)
    try:
        from pyannote.audio import Pipeline
    except Exception as e:
        raise DiarizeUnavailable("未安装 pyannote.audio。" + INSTALL_HINT) from e
    try:
        pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1",
                                        use_auth_token=token)
        try:
            import torch
            if torch.cuda.is_available():
                pipe.to(torch.device("cuda"))
        except Exception:
            pass
        if logger:
            logger.info("说话人分离管线就绪。")
        return pipe
    except Exception as e:
        raise DiarizeUnavailable("加载分离模型失败：%s\n%s" % (str(e)[:200], INSTALL_HINT)) from e


def diarize_file(pipe, path):
    """对单个音频跑分离，返回 turns=[(start, end, speaker)]。"""
    ann = pipe(path)
    turns = []
    for turn, _tk, speaker in ann.itertracks(yield_label=True):
        turns.append((float(turn.start), float(turn.end), str(speaker)))
    return turns
