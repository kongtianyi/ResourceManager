# -*- coding: utf-8 -*-
"""任务配置面板：输入目录、输出目录、模式与规则。直接写回 state.cfg。

嵌在「整理任务」页左侧（右侧是运行面板）。
"""
import os
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                               QFileDialog, QLineEdit, QComboBox, QCheckBox,
                               QDoubleSpinBox, QFormLayout, QGridLayout)
from .widgets import DirListBox, card

# 可开关的分类（"other" 为兜底，不提供开关）
_CAT_TOGGLES = [("self", "自己"), ("group", "合照"), ("person", "人物"),
                ("others", "其他人"), ("scenery", "风景"), ("chat", "聊天记录"),
                ("screenshot", "屏幕截图"), ("meme", "表情包")]


class ConfigTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.cfg = state.cfg
        self._loading = False
        self._build()
        self._load_from_cfg()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        # 输入目录
        self.box_in = DirListBox("输入目录", "递归扫描，可添加多个 / 拖入文件夹", max_height=130)
        self.box_in.changed.connect(self._on_inputs_changed)
        self.lst_in = self.box_in.lst                  # 兼容旧字段名
        root.addWidget(self.box_in)

        # 输出
        fout, vout = card("输出目录", "整理结果、台账、报告都写在这里")
        h2 = QHBoxLayout()
        self.ed_out = QLineEdit(); self.ed_out.textChanged.connect(self._apply)
        self.ed_out.setPlaceholderText("选择或粘贴一个目录")
        b_br = QPushButton("浏览…"); b_br.clicked.connect(self.browse_output)
        h2.addWidget(self.ed_out, 1); h2.addWidget(b_br)
        vout.addLayout(h2)
        root.addWidget(fout)

        # 规则
        frule, vrule = card("规则")
        form = QFormLayout(); form.setHorizontalSpacing(14); form.setVerticalSpacing(8)
        self.cmb_mode = QComboBox(); self.cmb_mode.addItems(["增量（只加新文件）", "完全覆盖（全部重分类）"])
        self.cmb_mode.currentIndexChanged.connect(self._apply)
        form.addRow("运行模式", self.cmb_mode)
        self.cmb_copy = QComboBox(); self.cmb_copy.addItems(["仅复制（不动源文件）", "移动"])
        self.cmb_copy.currentIndexChanged.connect(self._apply)
        form.addRow("文件操作", self.cmb_copy)
        self.cmb_dev = QComboBox(); self.cmb_dev.addItems(["自动", "GPU (cuda)", "CPU"])
        self.cmb_dev.currentIndexChanged.connect(self._apply)
        form.addRow("算力", self.cmb_dev)
        self.spin_th = QDoubleSpinBox(); self.spin_th.setRange(0.0, 1.0); self.spin_th.setSingleStep(0.01)
        self.spin_th.setToolTip("人物库里没有单独设阈值的人物使用该值；越高越严格。")
        self.spin_th.valueChanged.connect(self._apply)
        form.addRow("默认识别阈值", self.spin_th)
        vrule.addLayout(form)

        self.chk_year = QCheckBox("所有类别都按年份分子文件夹")
        self.chk_year.stateChanged.connect(self._apply)
        self.chk_video = QCheckBox("同时包含视频（默认仅照片）")
        self.chk_video.stateChanged.connect(self._apply)
        self.chk_archive = QCheckBox("整理后把原文件移入“已整理”文件夹（仅复制模式，可逆）")
        self.chk_archive.stateChanged.connect(self._apply)
        self.chk_archive.stateChanged.connect(self._sync_archive)
        for c in (self.chk_year, self.chk_video, self.chk_archive):
            vrule.addWidget(c)
        harch = QHBoxLayout()
        self.ed_arch = QLineEdit(); self.ed_arch.setPlaceholderText("留空 = 输出目录同级的 _PicSort_已整理")
        self.ed_arch.textChanged.connect(self._apply)
        self.b_arch = QPushButton("浏览…"); self.b_arch.clicked.connect(self.browse_archive)
        harch.addSpacing(24); harch.addWidget(self.ed_arch, 1); harch.addWidget(self.b_arch)
        vrule.addLayout(harch)
        root.addWidget(frule)

        # 分类开关
        fcat, vcat = card("启用的分类", "取消勾选的分类会归入「其他」")
        grid = QGridLayout(); grid.setHorizontalSpacing(12); grid.setVerticalSpacing(6)
        self.cat_checks = {}
        for i, (key, label) in enumerate(_CAT_TOGGLES):
            chk = QCheckBox(label)
            chk.stateChanged.connect(self._apply)
            self.cat_checks[key] = chk
            grid.addWidget(chk, i // 4, i % 4)
        vcat.addLayout(grid)
        root.addWidget(fcat)
        root.addStretch(1)

    # ---------- 绑定 ----------
    def _load_from_cfg(self):
        """把 cfg 填进控件。期间屏蔽 _apply：否则第一个控件触发信号时，
        其余尚未赋值的控件默认值（阈值 0、分类全关……）会被写回 cfg 覆盖掉用户设置。"""
        c = self.cfg
        self._loading = True
        try:
            self.box_in.set_dirs(c.inputs)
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
                chk.setChecked((c.categories or {}).get(key, True))
        finally:
            self._loading = False
        self._sync_archive()

    def _sync_archive(self, *a):
        on = self.chk_archive.isChecked()
        self.ed_arch.setEnabled(on); self.b_arch.setEnabled(on)

    def _apply(self, *a):
        if self._loading:
            return
        c = self.cfg
        c.inputs = self.box_in.dirs()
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

    def _on_inputs_changed(self):
        dirs = self.box_in.dirs()
        if dirs and not self.ed_out.text().strip():
            self.ed_out.setText(os.path.join(dirs[0], "PicSort_Output"))
        self._apply()

    def add_input(self):
        self.box_in.add_dialog()

    def remove_input(self):
        self.box_in.remove_selected()

    def browse_output(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if d:
            self.ed_out.setText(d)

    def browse_archive(self):
        d = QFileDialog.getExistingDirectory(self, "选择归档目录")
        if d:
            self.ed_arch.setText(d)
