# -*- coding: utf-8 -*-
"""任务配置面板回归测试：加载配置时不得用控件默认值覆盖用户设置。"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from picsort.models import RunConfig  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class _State:
    def __init__(self, cfg):
        self.cfg = cfg


def test_load_keeps_user_settings(app):
    from picsort.ui.config_tab import ConfigTab
    cfg = RunConfig()
    cfg.inputs = ["D:/in"]
    cfg.output = "D:/out"
    cfg.mode = "overwrite"
    cfg.copy_mode = "move"
    cfg.year_split = True
    cfg.include_videos = True
    cfg.device = "cpu"
    cfg.self_threshold = 0.42
    cfg.categories = dict(cfg.categories, meme=False)
    tab = ConfigTab(_State(cfg))
    assert cfg.self_threshold == pytest.approx(0.42)
    assert cfg.mode == "overwrite" and cfg.copy_mode == "move"
    assert cfg.year_split and cfg.include_videos and cfg.device == "cpu"
    assert cfg.categories["self"] is True and cfg.categories["meme"] is False
    assert tab.spin_th.value() == pytest.approx(0.42)
    assert not tab.cat_checks["meme"].isChecked()


def test_edit_writes_back(app):
    from picsort.ui.config_tab import ConfigTab
    cfg = RunConfig()
    tab = ConfigTab(_State(cfg))
    tab.spin_th.setValue(0.55)
    tab.cat_checks["chat"].setChecked(False)
    tab.box_in.add_dirs(["D:/photos"])
    assert cfg.self_threshold == pytest.approx(0.55)
    assert cfg.categories["chat"] is False
    assert cfg.inputs == ["D:/photos"]
    assert cfg.output.endswith("PicSort_Output")
