# -*- coding: utf-8 -*-
"""主窗口：顶层模块切换(照片管理/音频管理) + 应用状态 + 预设读写。"""
import os
import json
from dataclasses import asdict
from PySide6.QtWidgets import (QMainWindow, QTabWidget, QWidget, QHBoxLayout,
                               QListWidget, QStackedWidget, QListWidgetItem)
from PySide6.QtCore import Qt, QSize
from ..models import RunConfig, AudioConfig, OCRConfig
from ..config import load_config, save_config
from .gallery_tab import GalleryTab
from .cluster_tab import ClusterTab
from .config_tab import ConfigTab
from .run_tab import RunTab
from .result_tab import ResultTab
from .ocr_tab import OCRTab
from .audio.transcribe_tab import TranscribeTab
from .search_global import GlobalSearchTab

APP_NAME = "资源管家"
APP_SUBTITLE = "个人资源管理工具 · 照片 / 音频"


class AppState:
    def __init__(self):
        self.data_dir = os.path.join(os.path.expanduser("~"), ".picsort")
        os.makedirs(self.data_dir, exist_ok=True)
        self.gallery_root = os.path.join(self.data_dir, "gallery")
        os.makedirs(self.gallery_root, exist_ok=True)
        self.preset_path = os.path.join(self.data_dir, "last_config.json")
        if os.path.exists(self.preset_path):
            try:
                self.cfg = load_config(self.preset_path)
            except Exception:
                self.cfg = RunConfig()
        else:
            self.cfg = RunConfig()
        # ---- 统一资源索引（音频转写 + 图片OCR 共用一个库）----
        self.index_db = os.path.join(self.data_dir, "resource_index.db")
        self.audio_db = self.index_db          # 向后兼容旧引用
        self.asr_model_dir = os.path.join(self.data_dir, "asr_models")
        os.makedirs(self.asr_model_dir, exist_ok=True)
        self.audio_preset_path = os.path.join(self.data_dir, "last_audio_config.json")
        self.ocr_preset_path = os.path.join(self.data_dir, "last_ocr_config.json")
        self.audio_cfg = self._load_cfg(self.audio_preset_path, AudioConfig)
        self.ocr_cfg = self._load_cfg(self.ocr_preset_path, OCRConfig)

    @staticmethod
    def _load_cfg(path, cls):
        if os.path.exists(path):
            try:
                data = json.load(open(path, encoding='utf-8'))
                cfg = cls()
                for k, v in data.items():
                    if hasattr(cfg, k):
                        setattr(cfg, k, v)
                return cfg
            except Exception:
                pass
        return cls()

    def _save_cfg(self, cfg, path):
        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(asdict(cfg), f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def save_audio_cfg(self):
        self._save_cfg(self.audio_cfg, self.audio_preset_path)

    def save_ocr_cfg(self):
        self._save_cfg(self.ocr_cfg, self.ocr_preset_path)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("%s —— %s" % (APP_NAME, APP_SUBTITLE))
        self.state = AppState()

        # ---- 照片管理模块（原有 5 页签 + 文字识别）----
        self.photo_tabs = QTabWidget()
        self.tab_gallery = GalleryTab(self.state)
        self.tab_cluster = ClusterTab(self.state)
        self.tab_config = ConfigTab(self.state)
        self.tab_run = RunTab(self.state, self)
        self.tab_result = ResultTab(self.state)
        self.tab_ocr = OCRTab(self.state)
        self.photo_tabs.addTab(self.tab_gallery, "人物库")
        self.photo_tabs.addTab(self.tab_cluster, "人脸聚类标注")
        self.photo_tabs.addTab(self.tab_config, "任务配置")
        self.photo_tabs.addTab(self.tab_run, "运行")
        self.photo_tabs.addTab(self.tab_result, "结果")
        self.photo_tabs.addTab(self.tab_ocr, "文字识别(OCR)")

        # ---- 音频管理模块 ----
        self.audio_tabs = QTabWidget()
        self.tab_transcribe = TranscribeTab(self.state)
        self.audio_tabs.addTab(self.tab_transcribe, "转写与索引")

        # ---- 全局搜索模块（跨音频+图片）----
        self.tab_search = GlobalSearchTab(self.state)

        # ---- 顶层：左侧模块栏 + 右侧堆叠 ----
        self.stack = QStackedWidget()
        self.stack.addWidget(self.photo_tabs)
        self.stack.addWidget(self.audio_tabs)
        self.stack.addWidget(self.tab_search)

        self.nav = QListWidget()
        self.nav.setFixedWidth(150)
        self.nav.setIconSize(QSize(20, 20))
        for text in ("🖼  照片管理", "🎧  音频管理", "🔎  全局搜索"):
            it = QListWidgetItem(text)
            it.setSizeHint(QSize(140, 44))
            self.nav.addItem(it)
        self.nav.setStyleSheet(
            "QListWidget{font-size:14px;border:none;background:#f4f5f7;}"
            "QListWidget::item{padding:8px;}"
            "QListWidget::item:selected{background:#dfe6f3;color:#1a3b7a;}")
        self.nav.currentRowChanged.connect(self._on_nav)
        self.nav.setCurrentRow(0)

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.nav)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)

    def _on_nav(self, row):
        self.stack.setCurrentIndex(row)
        if row == 2:                      # 进入全局搜索时刷新索引统计
            try:
                self.tab_search.refresh_index()
            except Exception:
                pass

    def show_result(self, summary):
        self.tab_result.show_summary(summary)
        self.nav.setCurrentRow(0)
        self.photo_tabs.setCurrentWidget(self.tab_result)

    def closeEvent(self, e):
        try:
            save_config(self.state.cfg, self.state.preset_path)
        except Exception:
            pass
        try:
            self.state.save_audio_cfg()
        except Exception:
            pass
        try:
            self.state.save_ocr_cfg()
        except Exception:
            pass
        super().closeEvent(e)
