# -*- coding: utf-8 -*-
"""主窗口：按工作流分组的侧边栏（搜索 / 照片整理 / 建立索引） + 应用状态 + 预设读写。"""
import os
import json
from dataclasses import asdict
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
                               QLabel, QListWidget, QStackedWidget, QListWidgetItem)
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QShortcut, QKeySequence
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
from .widgets import page_layout, two_pane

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


class OrganizeTab(QWidget):
    """「整理任务」页：左侧任务配置，右侧运行面板——配好即可就地开始，不用来回切页。"""

    def __init__(self, config_tab, run_tab):
        super().__init__()
        root, self.header = page_layout(
            self, "整理任务",
            "按人脸与场景把照片分类到输出目录（源文件默认只复制不改动）。支持增量、暂停与断点续跑。")
        root.addWidget(two_pane(config_tab, run_tab, left_width=520), 1)


class MainWindow(QMainWindow):
    """左侧分组侧边栏，右侧 QStackedWidget。

    分组：搜索（全局/语义/人脸）、照片整理（人物库→聚类标注→整理任务→结果→抽查纠错）、
    建立索引（图片文字/音频转写/文档抽取）。默认打开全局搜索。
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

        self.tab_organize = OrganizeTab(self.tab_config, self.tab_run)

        # ---- 右侧内容堆叠 ----
        self.stack = QStackedWidget()
        self.stack.setObjectName("contentArea")

        # ---- 左侧分组侧边栏（按"找东西 → 整理照片 → 建索引"的使用频率排序）----
        self.nav = QListWidget()
        self.nav.setObjectName("sideNav")
        self._nav_items = {}                       # widget -> (QListWidgetItem, base_text)
        self._add_group("搜索", [
            ("🔎", "全局搜索", self.tab_search),
            ("🧠", "语义找图", self.tab_semantic),
            ("👤", "人脸搜索", self.tab_face_search),
        ])
        self._add_group("照片整理", [
            ("👥", "人物库", self.tab_gallery),
            ("🏷️", "聚类标注", self.tab_cluster),
            ("▶️", "整理任务", self.tab_organize),
            ("📊", "整理结果", self.tab_result),
            ("✅", "抽查纠错", self.tab_review),
        ])
        self._add_group("建立索引", [
            ("🔤", "图片文字", self.tab_ocr),
            ("🎧", "音频转写", self.tab_transcribe),
            ("📄", "文档抽取", self.tab_docs),
        ])
        self.nav.currentItemChanged.connect(self._on_nav)

        side = QWidget()
        side.setObjectName("sidePanel")
        side.setFixedWidth(196)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(10, 16, 10, 10)
        sv.setSpacing(2)
        t = QLabel(APP_NAME); t.setObjectName("appTitle")
        s = QLabel(APP_SUBTITLE); s.setObjectName("appSubtitle")
        sv.addWidget(t); sv.addWidget(s); sv.addWidget(self.nav, 1)
        self.lbl_status = QLabel("● 空闲"); self.lbl_status.setObjectName("statusDot")
        self.lbl_status.setToolTip("后台任务状态。各页任务可同时运行，切页不会中断。")
        sv.addWidget(self.lbl_status)

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(side)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # Ctrl+K / Ctrl+F：任意页面直达全局搜索
        for seq in ("Ctrl+K", "Ctrl+F"):
            QShortcut(QKeySequence(seq), self, activated=self.focus_search)

        # 后台任务指示：侧边栏底部状态 + 对应导航项加圆点
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_running)
        self._timer.start(800)

        self._select_widget(self.tab_search)

    # ---------- 侧边栏构建 ----------
    def _add_group(self, title, items):
        head = QListWidgetItem(title)
        head.setFlags(Qt.NoItemFlags)          # 分组标题：不可选中
        self.nav.addItem(head)
        for icon, text, widget in items:
            self.stack.addWidget(widget)
            base = "%s  %s" % (icon, text)
            it = QListWidgetItem(base)
            it.setData(Qt.UserRole, self.stack.indexOf(widget))
            it.setSizeHint(QSize(0, 34))
            self.nav.addItem(it)
            self._nav_items[widget] = (it, base)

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

    def focus_search(self):
        self._select_widget(self.tab_search)
        self.tab_search.ed.setFocus()
        self.tab_search.ed.selectAll()

    def _page_workers(self):
        """[(导航所属页面, 任务页签)]：任务页签可能嵌在组合页里。"""
        return [(self.tab_organize, self.tab_run), (self.tab_ocr, self.tab_ocr),
                (self.tab_transcribe, self.tab_transcribe), (self.tab_cluster, self.tab_cluster),
                (self.tab_docs, self.tab_docs), (self.tab_semantic, self.tab_semantic),
                (self.tab_face_search, self.tab_face_search)]

    def _refresh_running(self):
        n = 0
        for page, tab in self._page_workers():
            w = getattr(tab, 'worker', None)
            busy = w is not None and w.isRunning()
            n += busy
            it, base = self._nav_items[page]
            want = base + ("  ●" if busy else "")
            if it.text() != want:
                it.setText(want)
        txt = ("● %d 个任务运行中" % n) if n else "● 空闲"
        if self.lbl_status.text() != txt:
            self.lbl_status.setText(txt)
            self.lbl_status.setProperty("busy", bool(n))
            self.lbl_status.style().unpolish(self.lbl_status)
            self.lbl_status.style().polish(self.lbl_status)

    # ---------- 对外 ----------
    def show_result(self, summary):
        self.tab_result.show_summary(summary)
        self._select_widget(self.tab_result)

    def _running_workers(self):
        """收集所有仍在运行的后台任务线程。"""
        out = []
        for _page, tab in self._page_workers():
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
        try:
            self.state.save_docs_cfg()
        except Exception:
            pass
        super().closeEvent(e)
