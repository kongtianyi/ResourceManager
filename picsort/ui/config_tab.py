# -*- coding: utf-8 -*-
"""任务配置页签：输入目录、输出目录、模式与规则。直接写回 state.cfg。"""
import os
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QListWidget, QPushButton,
                               QLabel, QFileDialog, QLineEdit, QComboBox, QCheckBox,
                               QDoubleSpinBox, QFormLayout, QGroupBox, QGridLayout)

# 可开关的分类（"other" 为兜底，不提供开关）
_CAT_TOGGLES = [("self", "自己"), ("group", "合照"), ("person", "人物"),
                ("others", "其他人"), ("scenery", "风景"), ("chat", "聊天记录"),
                ("screenshot", "屏幕截图"), ("meme", "表情包")]


class ConfigTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.cfg = state.cfg
        self._build()
        self._load_from_cfg()

    def _build(self):
        root = QVBoxLayout(self)

        # 输入目录
        gin = QGroupBox("输入目录（可多选，递归扫描）")
        v = QVBoxLayout(gin)
        self.lst_in = QListWidget()
        v.addWidget(self.lst_in)
        h = QHBoxLayout()
        b_add = QPushButton("添加目录"); b_add.clicked.connect(self.add_input)
        b_rm = QPushButton("移除所选"); b_rm.clicked.connect(self.remove_input)
        h.addWidget(b_add); h.addWidget(b_rm); h.addStretch(1)
        v.addLayout(h)
        root.addWidget(gin)

        # 输出
        gout = QGroupBox("输出目录")
        h2 = QHBoxLayout(gout)
        self.ed_out = QLineEdit(); self.ed_out.textChanged.connect(self._apply)
        b_br = QPushButton("浏览"); b_br.clicked.connect(self.browse_output)
        h2.addWidget(self.ed_out, 1); h2.addWidget(b_br)
        root.addWidget(gout)

        # 规则
        grule = QGroupBox("规则")
        form = QFormLayout(grule)
        self.cmb_mode = QComboBox(); self.cmb_mode.addItems(["增量（只加新文件）", "完全覆盖（全部重分类）"])
        self.cmb_mode.currentIndexChanged.connect(self._apply)
        form.addRow("运行模式：", self.cmb_mode)
        self.cmb_copy = QComboBox(); self.cmb_copy.addItems(["仅复制（不动源文件）", "移动"])
        self.cmb_copy.currentIndexChanged.connect(self._apply)
        form.addRow("文件操作：", self.cmb_copy)
        self.chk_year = QCheckBox("所有类别都按年份分子文件夹")
        self.chk_year.stateChanged.connect(self._apply)
        form.addRow("", self.chk_year)
        self.chk_video = QCheckBox("同时包含视频（默认仅照片）")
        self.chk_video.stateChanged.connect(self._apply)
        form.addRow("", self.chk_video)
        self.cmb_dev = QComboBox(); self.cmb_dev.addItems(["自动", "GPU (cuda)", "CPU"])
        self.cmb_dev.currentIndexChanged.connect(self._apply)
        form.addRow("算力：", self.cmb_dev)
        self.spin_th = QDoubleSpinBox(); self.spin_th.setRange(0.0, 1.0); self.spin_th.setSingleStep(0.01)
        self.spin_th.valueChanged.connect(self._apply)
        form.addRow("默认识别阈值：", self.spin_th)
        self.chk_archive = QCheckBox("整理后把已整理的原文件移入“已整理”文件夹（仅复制模式，移动可逆）")
        self.chk_archive.stateChanged.connect(self._apply)
        form.addRow("", self.chk_archive)
        harch = QHBoxLayout()
        self.ed_arch = QLineEdit(); self.ed_arch.setPlaceholderText("留空 = 输出目录同级的 _PicSort_已整理")
        self.ed_arch.textChanged.connect(self._apply)
        b_arch = QPushButton("浏览"); b_arch.clicked.connect(self.browse_archive)
        harch.addWidget(self.ed_arch, 1); harch.addWidget(b_arch)
        form.addRow("归档目录：", harch)
        root.addWidget(grule)

        # 分类开关
        gcat = QGroupBox("启用的分类（取消勾选的分类将归入「其他」）")
        grid = QGridLayout(gcat)
        self.cat_checks = {}
        for i, (key, label) in enumerate(_CAT_TOGGLES):
            chk = QCheckBox(label)
            chk.stateChanged.connect(self._apply)
            self.cat_checks[key] = chk
            grid.addWidget(chk, i // 4, i % 4)
        root.addWidget(gcat)
        root.addStretch(1)

    # ---------- 绑定 ----------
    def _load_from_cfg(self):
        c = self.cfg
        self.lst_in.clear(); self.lst_in.addItems(c.inputs)
        self.ed_out.setText(c.output)
        self.cmb_mode.setCurrentIndex(0 if c.mode == "incremental" else 1)
        self.cmb_copy.setCurrentIndex(0 if c.copy_mode == "copy" else 1)
        self.chk_year.setChecked(bool(c.year_split))
        self.chk_video.setChecked(bool(c.include_videos))
        self.cmb_dev.setCurrentIndex({"auto": 0, "cuda": 1, "cpu": 2}.get(c.device, 0))
        self.spin_th.setValue(c.self_threshold)
        self.chk_archive.setChecked(bool(c.archive_originals))
        self.ed_arch.setText(c.archive_dir)
        for key, chk in self.cat_checks.items():
            chk.blockSignals(True)
            chk.setChecked((c.categories or {}).get(key, True))
            chk.blockSignals(False)

    def _apply(self, *a):
        c = self.cfg
        c.inputs = [self.lst_in.item(i).text() for i in range(self.lst_in.count())]
        c.output = self.ed_out.text().strip()
        c.mode = "incremental" if self.cmb_mode.currentIndex() == 0 else "overwrite"
        c.copy_mode = "copy" if self.cmb_copy.currentIndex() == 0 else "move"
        c.year_split = self.chk_year.isChecked()
        c.include_videos = self.chk_video.isChecked()
        c.device = {0: "auto", 1: "cuda", 2: "cpu"}[self.cmb_dev.currentIndex()]
        c.self_threshold = float(self.spin_th.value())
        c.archive_originals = self.chk_archive.isChecked()
        c.archive_dir = self.ed_arch.text().strip()
        if not isinstance(c.categories, dict):
            c.categories = {}
        for key, chk in self.cat_checks.items():
            c.categories[key] = chk.isChecked()
        c.categories.setdefault('other', True)

    def add_input(self):
        d = QFileDialog.getExistingDirectory(self, "选择输入目录")
        if d:
            self.lst_in.addItem(d)
            if not self.ed_out.text().strip():
                self.ed_out.setText(os.path.join(d, "PicSort_Output"))
            self._apply()

    def remove_input(self):
        for it in self.lst_in.selectedItems():
            self.lst_in.takeItem(self.lst_in.row(it))
        self._apply()

    def browse_output(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if d:
            self.ed_out.setText(d)

    def browse_archive(self):
        d = QFileDialog.getExistingDirectory(self, "选择归档目录")
        if d:
            self.ed_arch.setText(d)
