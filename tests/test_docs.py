# -*- coding: utf-8 -*-
"""docs：文本抽取分块 + 索引流水线（用 txt/md 免依赖验证）。"""
import os
import pytest
from picsort.docs.extract import extract, _chunks, _read_text, DocUnavailable
from picsort.docs import runner as R
from picsort.resindex import ResourceIndex, KIND_DOC


def test_chunks_merge_and_split():
    paras = ["a" * 300, "b" * 300, "", "c" * 50]
    out = _chunks(paras, page=2)
    assert all(pg == 2 for pg, _t in out)
    assert len(out) == 2                        # 300+300 超 400 分块，300+50 合并
    assert out[1][1].startswith("b" * 300)


def test_extract_txt(tmp_path):
    p = tmp_path / "笔记.txt"
    p.write_text("第一段：预算说明\n\n第二段：其他内容", encoding="utf-8")
    units, meta = extract(str(p))
    assert meta["pages"] == 0
    assert any("预算说明" in t for _pg, t in units)


def test_read_text_gbk(tmp_path):
    p = tmp_path / "gbk.txt"
    p.write_bytes("中文GBK内容".encode("gb18030"))
    assert "中文GBK内容" in _read_text(str(p))


def test_extract_unknown_ext(tmp_path):
    p = tmp_path / "x.xyz"
    p.write_text("hi")
    with pytest.raises(DocUnavailable):
        extract(str(p))


class _Cfg:
    def __init__(self, inputs):
        self.inputs = inputs
        self.exclude_dirs = []
        self.mode = "incremental"


def test_runner_pipeline(tmp_path):
    d = tmp_path / "docs"; d.mkdir()
    (d / "会议纪要.md").write_text("# 纪要\n讨论了预算和排期", encoding="utf-8")
    (d / "空文件.txt").write_text("", encoding="utf-8")
    idx = ResourceIndex(str(tmp_path / "idx.db"))
    s = R.run(_Cfg([str(d)]), idx)
    assert s["counts"]["done"] == 1 and s["counts"]["empty"] == 1
    hits = idx.search("预算")
    assert any(h["kind"] == KIND_DOC for h in hits)
    # 增量：第二次全跳过
    s2 = R.run(_Cfg([str(d)]), idx)
    assert s2["counts"]["skip"] >= 1 and s2["counts"]["done"] == 0
    assert idx.stats()["doc"] == 1
    idx.close()
