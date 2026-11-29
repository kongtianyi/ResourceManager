# -*- coding: utf-8 -*-
"""找回原图：按裁剪像素精确比对人脸样例、按内容哈希比对整图样例（假人脸引擎，无需模型）。"""
import os
import shutil

import numpy as np
from PIL import Image

from picsort.gallery import Gallery
from picsort.cluster import crop_from
from picsort.decoder import open_image, to_bgr
from picsort.source_recover import recover_sources, pending_samples


class _Face:
    def __init__(self, bbox):
        self.bbox = np.array(bbox, dtype=np.float32)
        self.det_score = 0.99


class FakeEngine:
    """每张图都"检测"到两个固定位置的人脸。"""

    class app:
        @staticmethod
        def get(bgr):
            return [_Face((40, 30, 100, 110)), _Face((150, 60, 210, 140))]


def _photo(path, seed):
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 255, (240, 320, 3), dtype=np.uint8)
    Image.fromarray(arr).save(path)


def test_recovers_face_crops_and_whole_images(tmp_path):
    photos = tmp_path / "photos"; (photos / "sub").mkdir(parents=True)
    for i in range(6):
        _photo(str(photos / ("p%d.png" % i)), i)
    _photo(str(photos / "sub" / "whole.png"), 99)

    g = Gallery(str(tmp_path / "gal"))
    # 旧版录入：从 p3 的第二张脸裁出样例，但没记录来源
    rgb = to_bgr(open_image(str(photos / "p3.png")))[:, :, ::-1]
    crop = crop_from(rgb, (150, 60, 210, 140))
    g.add_face("小明", np.ones(512, np.float32) / np.sqrt(512), rgb=crop)
    # 旧版录入：整张复制进来的样例
    g.add_person("小红")
    d = os.path.join(g.samples_dir, "小红"); os.makedirs(d, exist_ok=True)
    shutil.copy2(str(photos / "sub" / "whole.png"), os.path.join(d, "whole.png"))
    assert len(pending_samples(g, ["小明", "小红"])) == 2

    st = recover_sources(g, ["小明", "小红"], [str(photos)], FakeEngine())
    assert st["found"] == 2 and st["left"] == 0
    assert os.path.samefile(g.source_of("小明", "face_1.png"), str(photos / "p3.png"))
    assert os.path.samefile(g.source_of("小红", "whole.png"), str(photos / "sub" / "whole.png"))
    # 已持久化
    g2 = Gallery(str(tmp_path / "gal"))
    assert pending_samples(g2, ["小明", "小红"]) == []


def test_does_not_match_other_photos(tmp_path):
    photos = tmp_path / "photos"; photos.mkdir()
    for i in range(4):
        _photo(str(photos / ("p%d.png" % i)), i)
    g = Gallery(str(tmp_path / "gal"))
    # 样例来自一张不在目录里的照片
    other = tmp_path / "elsewhere.png"; _photo(str(other), 123)
    rgb = to_bgr(open_image(str(other)))[:, :, ::-1]
    g.add_face("小明", np.ones(512, np.float32) / np.sqrt(512), rgb=crop_from(rgb, (40, 30, 100, 110)))
    st = recover_sources(g, ["小明"], [str(photos)], FakeEngine())
    assert st["found"] == 0 and st["left"] == 1
    assert g.source_of("小明", "face_1.png") == ""
