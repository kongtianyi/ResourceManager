# -*- coding: utf-8 -*-
"""视频画面 OCR：按来源分存、旧库迁移、片段合并、端到端流水线（假 OCR 引擎，无需模型）。"""
import os
import sqlite3

import numpy as np
import pytest

from picsort.resindex import (ResourceIndex, Unit, KIND_VIDEO, KIND_IMAGE, KIND_AUDIO,
                              SRC_ASR, SRC_OCR)
from picsort.ocr.video import SegmentMerger, is_static, _signature


# ---------------------------------------------------------------- 索引：来源分存
def test_sources_do_not_overwrite_each_other(tmp_path):
    db = str(tmp_path / "i.db")
    asr = ResourceIndex(db, source=SRC_ASR)
    asr.upsert_asset("/v/a.mp4", "a.mp4", 10, 1.0, "h", KIND_VIDEO,
                     [Unit.from_time(1, 3, "大家好欢迎收看")], duration=60)
    ocr = ResourceIndex(db, source=SRC_OCR)
    # OCR 视角：该视频还没识别过（不能因为 ASR 做过就跳过）
    assert ocr.needs_process("/v/a.mp4", 10, 1.0) == (True, "new")
    ocr.upsert_asset("/v/a.mp4", "a.mp4", 10, 1.0, "h", KIND_VIDEO,
                     [Unit("第三季度预算", t_start=4, t_end=8, x=1, y=2, w=3, h=4)])
    assert ocr.needs_process("/v/a.mp4", 10, 1.0)[0] is False
    assert asr.needs_process("/v/a.mp4", 10, 1.0)[0] is False
    # 两份文本都能搜到，并带来源
    r = ocr.search("欢迎收看") + ocr.search("季度预算")
    assert {x["source"] for x in r if not x.get("name_hit")} == {SRC_ASR, SRC_OCR}
    s = ocr.stats()
    assert s["assets"] == 1 and s["video_ocr"] == 1 and s["asr"] == 1
    # 一方失败不影响另一方的成功记录
    ocr.mark_status("/v/a.mp4", "a.mp4", 10, 1.0, "h", KIND_VIDEO, "fail", "x")
    assert asr.get_asset("/v/a.mp4")["status"] == "done"
    assert ocr.reset_failed() == 1
    assert asr.get_asset("/v/a.mp4") is not None
    # 文件名命中只出一行
    assert len([x for x in ocr.search("a.mp4") if x.get("name_hit")]) == 1
    asr.close(); ocr.close()


def test_migrates_old_schema(tmp_path):
    db = str(tmp_path / "old.db")
    c = sqlite3.connect(db)
    c.executescript("""
    CREATE TABLE assets(id INTEGER PRIMARY KEY, path TEXT UNIQUE, name TEXT, kind TEXT,
        size INTEGER, mtime REAL, hash TEXT, duration REAL, width INTEGER, height INTEGER,
        language TEXT, status TEXT, n_units INTEGER, transcript TEXT, updated_at TEXT);
    CREATE TABLE units(id INTEGER PRIMARY KEY, asset_id INTEGER, idx INTEGER, t_start REAL,
        t_end REAL, x REAL, y REAL, w REAL, h REAL, text TEXT, ntext TEXT, score REAL);
    INSERT INTO assets VALUES(7,'/p/1.png','1.png','image',1,1.0,'h1',0,10,10,'','done',1,'','');
    INSERT INTO assets VALUES(8,'/p/2.mp3','2.mp3','audio',1,1.0,'h2',5,0,0,'','done',1,'','');
    INSERT INTO units VALUES(1,7,0,NULL,NULL,1,1,1,1,'旧图片文字','旧图片文字',1);
    """)
    c.commit(); c.close()
    ix = ResourceIndex(db)
    assert ix.get_asset("/p/1.png")["source"] == SRC_OCR
    assert ix.get_asset("/p/2.mp3")["source"] == SRC_ASR
    assert ix.get_asset("/p/1.png")["id"] == 7               # id 保留，units 关联不断
    assert ResourceIndex(db, source=SRC_OCR).needs_process("/p/1.png", 1, 1.0)[0] is False
    assert any(x["path"] == "/p/1.png" for x in ix.search("图片文字", include_names=False))
    ix.close()


# ---------------------------------------------------------------- 片段合并
def test_merger_joins_consecutive_and_tolerates_jitter():
    m = SegmentMerger(interval=2.0)
    box = (10, 600, 300, 40)
    m.feed(0, [("今天讨论预算", box, 0.9), ("项目周会", (0, 0, 1, 1), 0.9)])
    m.feed(2, [("今天讨论预箅", box, 0.8), ("项目周会", (0, 0, 1, 1), 0.9)])   # OCR 认错一个字
    m.feed(4, [("今天讨论预算", box, 0.9), ("项目周会", (0, 0, 1, 1), 0.9)])
    m.feed(6, [("下周提交方案", box, 0.95), ("项目周会", (0, 0, 1, 1), 0.9), ("x", box, 1.0)])
    units = m.finish(duration=8.0)
    got = [(u.text, u.t_start, u.t_end) for u in units]
    assert ("今天讨论预算", 0, 6.0) in got                     # 漏一帧仍连成一段
    assert all("预箅" not in t for t, _a, _b in got)          # 认错字碎片被剔除
    assert ("项目周会", 0, 8.0) in got
    assert ("下周提交方案", 6, 8.0) in got
    assert all(t != "x" for t, _a, _b in got)                 # 单字噪声丢弃
    assert units[0].x is not None                             # 保留画面坐标


def test_merger_keeps_different_lines_differing_by_one_char():
    m = SegmentMerger(interval=1.0)
    for t in range(3):
        m.feed(t, [("第一段字幕内容", (0, 0, 1, 1), 0.9)])
    for t in range(3, 6):
        m.feed(t, [("第二段字幕内容", (0, 0, 1, 1), 0.9)])
    got = [(u.text, u.t_start, u.t_end) for u in m.finish()]
    assert got == [("第一段字幕内容", 0, 3.0), ("第二段字幕内容", 3, 6.0)]


def test_merger_allows_one_missed_sample():
    m = SegmentMerger(interval=1.0)
    m.feed(0, [("一句字幕", (0, 0, 1, 1), 0.9)])
    m.feed(1, [])                                           # 漏识别一帧
    m.feed(2, [("一句字幕", (0, 0, 1, 1), 0.9)])
    m.feed(3, []); m.feed(4, [])
    m.feed(5, [("一句字幕", (0, 0, 1, 1), 0.9)])               # 断开太久 → 新片段
    units = m.finish()
    assert [(u.t_start, u.t_end) for u in units] == [(0, 3.0), (5, 6.0)]


def test_static_detection_sees_small_subtitle_change():
    a = np.full((720, 1280, 3), 80, np.uint8)
    b = a.copy()
    b[620:660, 400:880] = 255                                # 只有底部一小条字幕变化
    noise = np.clip(a.astype(int) + np.random.default_rng(0).integers(-3, 4, a.shape), 0, 255).astype(np.uint8)
    assert is_static(_signature(a), _signature(noise))       # 压缩噪声不算变化
    assert not is_static(_signature(a), _signature(b))


# ---------------------------------------------------------------- 端到端（假引擎）
class _Box:
    def __init__(self, text):
        self.text, self.x, self.y, self.w, self.h, self.score = text, 10, 20, 100, 30, 0.9


class FakeEngine:
    """按画面亮度"识别"出不同字幕，模拟字幕切换。"""
    calls = 0

    def recognize_array(self, bgr):
        FakeEngine.calls += 1
        v = int(bgr.mean())
        text = "第一段字幕内容" if v < 100 else "第二段字幕内容"
        return [_Box(text)], (bgr.shape[1], bgr.shape[0])

    def recognize(self, path):
        return [], (0, 0)


def _write_video(path, seconds=8, fps=5):
    cv2 = pytest.importorskip("cv2")
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (320, 240))
    if not vw.isOpened():
        pytest.skip("OpenCV 无法写 mp4")
    for i in range(seconds * fps):
        val = 50 if i / fps < 4 else 200                     # 第 4 秒切换"字幕"
        vw.write(np.full((240, 320, 3), val, np.uint8))
    vw.release()


def test_pipeline_indexes_video_with_timestamps(tmp_path):
    from picsort.models import OCRConfig
    from picsort.ocr import runner as R
    vdir = tmp_path / "v"; vdir.mkdir()
    _write_video(str(vdir / "demo.mp4"))
    cfg = OCRConfig(inputs=[str(vdir)], include_videos=True, video_interval=1.0)
    ix = ResourceIndex(str(tmp_path / "i.db"), source=SRC_OCR)
    FakeEngine.calls = 0
    summary = R.run(cfg, ix, FakeEngine())
    assert summary["counts"]["video"] == 1
    assert FakeEngine.calls <= 3                             # 静止画面不重复识别
    hits = ix.search("第二段字幕", include_names=False)
    assert hits and hits[0]["kind"] == KIND_VIDEO and hits[0]["source"] == SRC_OCR
    assert hits[0]["t_start"] == pytest.approx(4.0, abs=0.01)
    first = ix.search("第一段字幕", include_names=False)[0]
    assert first["t_start"] == 0 and first["t_end"] == pytest.approx(4.0, abs=0.01)
    # 再跑一次：增量跳过
    again = R.run(cfg, ix, FakeEngine())
    assert again["counts"]["skip"] == 1 and again["counts"]["video"] == 0
    # 不勾选视频时完全不扫视频
    cfg.include_videos = False
    assert R.run(cfg, ix, FakeEngine())["total"] == 0
    ix.close()
