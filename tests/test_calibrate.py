# -*- coding: utf-8 -*-
"""calibrate：阈值建议的分离/重叠两种情形。"""
import numpy as np
from picsort.calibrate import suggest_thresholds


def _norm(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def test_separable_clusters():
    a = _norm(np.array([[1, 0, 0, 0], [0.98, 0.02, 0, 0], [0.97, 0, 0.03, 0]]))
    b = _norm(np.array([[0, 1, 0, 0], [0.02, 0.98, 0, 0]]))
    sug = suggest_thresholds({"A": a, "B": b})
    sa = sug["A"]
    assert sa["separable"] is True
    assert sa["impostor_max"] < sa["suggest"] < sa["genuine_min"]
    assert 0.20 <= sa["suggest"] <= 0.60


def test_overlapping_clusters_flagged():
    a = _norm(np.array([[1, 0, 0, 0], [0.9, 0.1, 0, 0]]))
    b = _norm(np.array([[0.95, 0.05, 0, 0]]))          # 和 A 几乎一样
    sug = suggest_thresholds({"A": a, "B": b})
    assert sug["A"]["separable"] is False


def test_single_person_no_impostor():
    a = _norm(np.array([[1, 0, 0, 0], [0.9, 0.1, 0, 0]]))
    sug = suggest_thresholds({"A": a})
    assert sug["A"]["impostor_max"] is None
    assert 0.20 <= sug["A"]["suggest"] <= 0.60


def test_empty():
    assert suggest_thresholds({}) == {}
    assert suggest_thresholds(None) == {}
