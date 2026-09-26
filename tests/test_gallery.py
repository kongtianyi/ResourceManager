# -*- coding: utf-8 -*-
"""gallery：向量-样例绑定、删除同步、合并、旧格式兼容。"""
import os
import json
import numpy as np
import pytest
from picsort.gallery import Gallery

E1 = np.ones(4, dtype=np.float32) / 2.0
E2 = np.array([1, 0, 0, 0], dtype=np.float32)


@pytest.fixture()
def root(tmp_path):
    return str(tmp_path / "gallery")


def test_add_and_remove_binding(root):
    g = Gallery(root)
    rgb = (np.random.rand(16, 16, 3) * 255).astype("uint8")
    g.add_face("张三", E1, rgb=rgb)
    g.add_face("张三", E2, rgb=None)
    assert g.sample_count("张三") == 2
    assert g.embfiles["张三"] == ["face_1.png", ""]
    g.remove_sample("张三", "face_1.png")           # 删图必须同步删向量
    assert g.sample_count("张三") == 1
    assert np.allclose(g.embeds["张三"][0], E2)


def test_persist_roundtrip(root):
    g = Gallery(root)
    g.add_face("张三", E1)
    g.save()
    g2 = Gallery(root)
    assert g2.sample_count("张三") == 1


def test_legacy_format(root):
    g = Gallery(root)
    g.add_person("旧人")
    np.save(os.path.join(root, "index.npy"),
            {"旧人": np.ones((3, 4), dtype=np.float32)}, allow_pickle=True)
    g2 = Gallery(root)
    assert g2.sample_count("旧人") == 3
    assert g2.embfiles["旧人"] == ["", "", ""]


def test_merge(root):
    g = Gallery(root)
    g.add_face("旧名", E1)
    g.add_face("新名", E2)
    g.rename_person("旧名", "新名")
    assert g.sample_count("新名") == 2
    assert "旧名" not in g.persons and "旧名" not in g.embeds


def test_meta_unknown_fields_tolerated(root):
    g = Gallery(root)
    g.add_person("张三")
    meta_p = os.path.join(root, "meta.json")
    meta = json.load(open(meta_p, encoding="utf-8"))
    meta[0]["future_field"] = {"x": 1}
    json.dump(meta, open(meta_p, "w", encoding="utf-8"))
    g2 = Gallery(root)
    assert "张三" in g2.persons


def test_best_match(root):
    g = Gallery(root)
    g.add_face("A", E2)
    name, score = g.best_match(E2)
    assert name == "A" and score > 0.99


def test_source_recording(root, tmp_path):
    src = tmp_path / "IMG_原图.jpg"
    src.write_bytes(b"fake")
    g = Gallery(root)
    rgb = (np.random.rand(8, 8, 3) * 255).astype("uint8")
    g.add_face("张三", E1, rgb=rgb, src_path=str(src))
    fn = g.embfiles["张三"][0]
    assert g.source_of("张三", fn) == os.path.abspath(str(src))
    # 持久化 round-trip
    g2 = Gallery(root)
    assert g2.source_of("张三", fn) == os.path.abspath(str(src))
    # add_sample 也记录来源
    g2.add_sample("李四", str(src), E2)
    fn2 = g2.embfiles["李四"][0]
    assert g2.source_of("李四", fn2) == os.path.abspath(str(src))
    # 合并后来源跟随（含重名改名映射）
    g2.rename_person("李四", "张三")
    assert g2.source_of("张三", fn) and any(
        v == os.path.abspath(str(src)) for v in g2.sources["张三"].values())
    # 删除样例清除来源
    g2.remove_sample("张三", fn)
    assert g2.source_of("张三", fn) == ""
    # 旧数据无记录 -> 空串
    assert g2.source_of("张三", "不存在.png") == ""
