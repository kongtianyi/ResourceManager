# -*- coding: utf-8 -*-
"""semantic：向量库增量与 top-K 余弦检索。"""
import numpy as np
from picsort.semantic import SemanticStore


def _v(*xs):
    a = np.asarray(xs, dtype=np.float32)
    return a / np.linalg.norm(a)


def test_upsert_search_topk(tmp_path):
    s = SemanticStore(str(tmp_path / "vec.db"))
    s.upsert("/a.jpg", 1, 1.0, _v(1, 0, 0, 0))
    s.upsert("/b.jpg", 1, 1.0, _v(0.7, 0.7, 0, 0))
    s.upsert("/c.jpg", 1, 1.0, _v(0, 0, 1, 0))
    r = s.search(_v(1, 0, 0, 0), top_k=2)
    assert [p for p, _ in r] == ["/a.jpg", "/b.jpg"]
    assert r[0][1] > 0.99 and 0.6 < r[1][1] < 0.8
    assert s.count() == 3
    s.close()


def test_incremental_needs(tmp_path):
    s = SemanticStore(str(tmp_path / "vec.db"))
    s.upsert("/a.jpg", 100, 5.0, _v(1, 0))
    assert not s.needs("/a.jpg", 100, 5.0)
    assert s.needs("/a.jpg", 101, 5.0)          # 变了要重算
    assert s.needs("/new.jpg", 1, 1.0)
    s.close()


def test_remove_missing_and_dim_guard(tmp_path):
    s = SemanticStore(str(tmp_path / "vec.db"))
    s.upsert("/gone.jpg", 1, 1.0, _v(1, 0))     # 磁盘上不存在
    assert s.remove_missing() == 1 and s.count() == 0
    s.upsert("/d2.jpg", 1, 1.0, _v(1, 0))
    assert s.search(_v(1, 0, 0), top_k=5) == []  # 维度不匹配安全返回空
    s.close()
