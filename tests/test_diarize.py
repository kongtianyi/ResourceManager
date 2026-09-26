# -*- coding: utf-8 -*-
"""diarize：说话人指派（重叠最大原则 + 无重叠沿用上一位）。"""
from picsort.audio.asr import Segment
from picsort.audio.diarize import assign_speakers, _overlap


def test_overlap():
    assert _overlap(0, 10, 5, 15) == 5
    assert _overlap(0, 5, 5, 10) == 0


def test_assign_basic():
    segs = [Segment(0, 4, "你好"), Segment(4, 8, "在吗"), Segment(8, 12, "我在")]
    turns = [(0, 7.5, "SPEAKER_00"), (7.5, 12, "SPEAKER_01")]
    out = assign_speakers(segs, turns)
    assert out[0].text == "[S1] 你好"
    assert out[1].text == "[S1] 在吗"          # 4~8 与 S1 重叠 3.5s > S2 0.5s
    assert out[2].text == "[S2] 我在"


def test_alias_order_by_first_appearance():
    segs = [Segment(0, 1, "a"), Segment(1, 2, "b")]
    turns = [(1, 2, "SPEAKER_07"), (0, 1, "SPEAKER_03")]
    out = assign_speakers(segs, turns)
    assert out[0].text.startswith("[S1]")       # SPEAKER_03 先出现 -> S1
    assert out[1].text.startswith("[S2]")


def test_gap_inherits_last_speaker():
    segs = [Segment(0, 2, "开场"), Segment(10, 12, "间隙里的话")]
    turns = [(0, 3, "A")]
    out = assign_speakers(segs, turns)
    assert out[1].text == "[S1] 间隙里的话"


def test_no_turns_passthrough():
    segs = [Segment(0, 1, "x")]
    out = assign_speakers(segs, [])
    assert out[0].text == "x"
