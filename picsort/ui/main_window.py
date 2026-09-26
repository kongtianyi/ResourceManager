# -*- coding: utf-8 -*-
"""主窗口：单一分组侧边栏导航（照片/检索/音频/文档） + 应用状态 + 预设读写。"""
import os
import json
from dataclasses import asdict
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
                               QLabel, QListWidget, QStackedWidget, QListWidgetItem)
from PySide6.QtCore import Qt, QSize
from ..models import RunConfig, AudioConfig, OCRConfig, DocsConfig
from ..config import load_config, save_config
from .gallery_tab import GalleryTab
from .cluster_tab import ClusterTab
from .config_tab import ConfigTab
from .run_tab import RunTab
from .result_tab import ResultTab
from .ocr_tab import OCRTab
from .review_tab import ReviewTab
from .docs_tab import DocsTab
from .semantic_tab import SemanticTab
from .face_search_tab import FaceSearchTab
from .audio.transcribe_tab import TranscribeTab
from .search_global import GlobalSearchTab

APP_NAME = "资源管家"
APP_SUBTITLE = "个人资源管理工具"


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
        self.docs_preset_path = os.path.join(self.data_dir, "last_docs_config.json")
        self.audio_cfg = self._load_cfg(self.audio_preset_path, AudioConfig)
        self.ocr_cfg = self._load_cfg(self.ocr_preset_path, OCRConfig)
        self.docs_cfg = self._load_cfg(self.docs_preset_path, DocsConfig)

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

    def save_docs_cfg(self):
        self._save_cfg(self.docs_cfg, self.docs_preset_path)


class MainWindow(QMainWindow):
    """左侧一条分组侧边栏，右侧 QStackedWidget。

    分组：照片（人物库→聚类标注→任务配置→运行→结果→抽查纠错→文字识别）、
    检索（全局搜索/语义找图/人脸搜索）、音频、文档。
    """

    def __init__(self):
        super().__init__()
        self.setWindowTitle("%s —— %s" % (APP_NAME, APP_SUBTITLE))
        self.state = AppState()

        # ---- 功能页 ----
        self.tab_gallery = GalleryTab(self.state)
        self.tab_cluster = ClusterTab(self.state)
        self.tab_config = ConfigTab(self.state)
        self.tab_run = RunTab(self.state, self)
        self.tab_result = ResultTab(self.state)
        self.tab_review = ReviewTab(self.state)
        self.tab_ocr = OCRTab(self.state)
        self.tab_search = GlobalSearchTab(self.state)
        self.tab_semantic = SemanticTab(self.state)
        self.tab_face_search = FaceSearchTab(self.state)
        self.tab_transcribe = TranscribeTab(self.state)
        self.tab_docs = DocsTab(self.state)

        # ---- 右侧内容堆叠 ----
        self.stack = QStackedWidget()
        self.stack.setObjectName("contentArea")

        # ---- 左侧分组侧边栏 ----
        self.nav = QListWidget()
        self.nav.setObjectName("sideNav")
        self._add_group("照片", [
            ("🖼", "人物库", self.tab_gallery),
            ("🏷️", "聚类标注", self.tab_cluster),
            ("⚙️", "任务配置", self.tab_config),
            ("▶️", "运行整理", self.tab_run),
            ("📊", "整理结果", self.tab_result),
            ("✅", "抽查纠错", self.tab_review),
            ("🔤", "文字识别", self.tab_ocr),
        ])
        self._add_group("检索", [
            ("🔎", "全局搜索", self.tab_search),
            ("🧠", "语义找图", self.tab_semantic),
            ("👤", "人脸搜索", self.tab_face_search),
        ])
        self._add_group("音频", [
            ("🎧", "转写与索引", self.tab_transcribe),
        ])
        self._add_group("文档", [
            ("📄", "抽取与索引", self.tab_docs),
        ])
        self.nav.currentItemChanged.connect(self._on_nav)

        side = QWidget()
        side.setObjectName("sidePanel")
        side.setFixedWidth(180)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(10, 12, 10, 8)
        sv.setSpacing(2)
        t = QLabel(APP_NAME); t.setObjectName("appTitle")
        s = QLabel(APP_SUBTITLE); s.setObjectName("appSubtitle")
        sv.addWidget(t); sv.addWidget(s); sv.addWidget(self.nav, 1)

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(side)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self._select_widget(self.tab_gallery)

    # ---------- 侧边栏构建 ----------
    def _add_group(self, title, items):
        head = QListWidgetItem(title)
        head.setFlags(Qt.NoItemFlags)          # 分组标题：不可选中
        self.nav.addItem(head)
        for icon, text, widget in items:
            self.stack.addWidget(widget)
            it = QListWidgetItem("%s  %s" % (icon, text))
            it.setData(Qt.UserRole, self.stack.indexOf(widget))
            it.setSizeHint(QSize(0, 34))
            self.nav.addItem(it)

    def _select_widget(self, widget):
        idx = self.stack.indexOf(widget)
        for i in range(self.nav.count()):
            if self.nav.item(i).data(Qt.UserRole) == idx:
                self.nav.setCurrentRow(i)
                return

    def _on_nav(self, cur, _prev=None):
        if cur is None:
            return
        idx = cur.data(Qt.UserRole)
        if idx is None:
            return
        self.stack.setCurrentIndex(idx)
        if self.stack.widget(idx) is self.tab_search:   # 进入全局搜索时刷新索引统计
            try:
                self.tab_search.refresh_index()
            except Exception:
                pass

    # ---------- 对外 ----------
    def show_result(self, summary):
        self.tab_result.show_summary(summary)
        self._select_widget(self.tab_result)

    def _running_workers(self):
        """收集所有仍在运行的后台任务线程。"""
        out = []
        for tab in (self.tab_run, self.tab_ocr, self.tab_transcribe, self.tab_cluster,
                    self.tab_docs, self.tab_semantic, self.tab_face_search):
            w = getattr(tab, 'worker', None)
            if w is not None and w.isRunning():
                out.append(w)
        return out

    def closeEvent(self, e):
        running = self._running_workers()
        if running:
            from PySide6.QtWidgets import QMessageBox
            if QMessageBox.question(
                    self, "任务运行中",
                    "还有 %d 个任务正在运行，退出会中止它们（已完成部分不受影响，下次可增量续跑）。确定退出？"
                    % len(running)) != QMessageBox.Yes:
                e.ignore(); return
            for w in running:
                for m in ('cancel', 'stop'):
                    try:
                        getattr(w, m)(); break
                    except AttributeError:
                        continue
            for w in running:
                w.wait(5000)               # 给 5 秒优雅退出（释放锁/落库）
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
