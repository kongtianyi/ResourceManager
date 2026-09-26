# -*- coding: utf-8 -*-
"""resindex：归一化、跨模态搜索、文件名命中、索引维护。"""
import os
import pytest
from picsort.resindex import ResourceIndex, Unit, normalize_text, KIND_IMAGE, KIND_AUDIO


def test_normalize():
    assert normalize_text("ＡＢＣ　Def") == "abc def"
    assert normalize_text("  多  空 白 ") == "多 空 白"
    assert normalize_text(None) == ""


@pytest.fixture()
def idx(tmp_path):
    ix = ResourceIndex(str(tmp_path / "idx.db"))
    ix.upsert_asset("/a/预算表ＡＢＣ.png", "预算表ＡＢＣ.png", 10, 1.0, "h1", KIND_IMAGE,
                    [Unit.from_bbox(10, 20, 30, 40, "２０２４年度预算说明")], width=100, height=200)
    ix.upsert_asset("/a/rec.mp3", "rec.mp3", 10, 1.0, "h2", KIND_AUDIO,
                    [Unit.from_time(5, 9, "关于预算的讨论 hello WORLD")], duration=60)
    yield ix
    ix.close()


def test_search_short_and_fullwidth(idx):
    r = idx.search("预算")
    assert {x["path"] for x in r} >= {"/a/预算表ＡＢＣ.png", "/a/rec.mp3"}
    assert any(x.get("name_hit") for x in idx.search("abc"))     # 全角文件名归一化命中


def test_search_fts_multiword_and_kind(idx):
    assert any(x["path"] == "/a/rec.mp3" for x in idx.search("hello world"))
    assert all(x["kind"] == "image" for x in idx.search("预算", kinds=[KIND_IMAGE]))


def test_incremental_and_relink(idx):
    need, why = idx.needs_process("/a/rec.mp3", 10, 1.0)
    assert not need and why == "unchanged"
    assert idx.relink_if_moved("/b/renamed.mp3", "renamed.mp3", 10, 2.0, "h2")
    assert idx.get_asset("/b/renamed.mp3") is not None
    assert idx.get_asset("/a/rec.mp3") is None


def test_maintenance(idx, tmp_path):
    # 两个路径都不存在于磁盘 -> 都算失效
    missing = idx.missing_paths()
    assert len(missing) == 2
    assert idx.purge_paths(missing) == 2
    assert idx.stats()["assets"] == 0
    # 失败记录清除
    idx.mark_status("/c/bad.png", "bad.png", 1, 1.0, "h3", KIND_IMAGE, "fail", "坏图")
    assert len(idx.failed_paths()) == 1
    assert idx.reset_failed() == 1
    assert idx.failed_paths() == []


def test_stats(idx):
    s = idx.stats()
    assert s["assets"] == 2 and s["units"] == 2 and s["image"] == 1 and s["audio"] == 1
