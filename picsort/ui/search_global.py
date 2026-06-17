# -*- coding: utf-8 -*-
"""全局搜索：在统一资源索引里按关键字跨模态搜索（音频转写 + 图片OCR）。

结果按文件返回；定位符随模态显示：音视频=时间戳，图片=区域坐标。
选中图片行时右侧给出缩略图预览。双击/按钮可打开文件或所在文件夹。
"""
import os
import sys
import subprocess
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
                               QLabel, QTableWidget, QTableWidgetItem, QHeaderView,
                               QMessageBox, QAbstractItemView, QApplication, QComboBox,
                               QSplitter)
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt
from ..resindex import ResourceIndex, KIND_IMAGE, KIND_AUDIO, KIND_VIDEO


def _fmt_time(sec):
    sec = int(float(sec or 0))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%02d:%02d" % (m, s))


_KIND_LABEL = {KIND_AUDIO: "🎧 音频", KIND_VIDEO: "🎬 视频", KIND_IMAGE: "🖼 图片"}


class GlobalSearchTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.index = None
        self.rows = []
        self._build()

    def _build(self):
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.ed = QLineEdit()
        self.ed.setPlaceholderText("输入关键字（多词空格=同时包含）。中英不限、自动忽略大小写/全角半角")
        self.ed.returnPressed.connect(self.search)
        self.cmb_kind = QComboBox()
        self.cmb_kind.addItem("全部", None)
        self.cmb_kind.addItem("仅音频/视频", [KIND_AUDIO, KIND_VIDEO])
        self.cmb_kind.addItem("仅图片", [KIND_IMAGE])
        self.cmb_kind.currentIndexChanged.connect(lambda _=0: self.search())
        self.b_search = QPushButton("🔍 搜索"); self.b_search.clicked.connect(self.search)
        self.b_refresh = QPushButton("刷新索引"); self.b_refresh.clicked.connect(self.refresh_index)
        top.addWidget(self.ed, 1); top.addWidget(self.cmb_kind)
        top.addWidget(self.b_search); top.addWidget(self.b_refresh)
        v.addLayout(top)

        self.lbl = QLabel(""); self.lbl.setWordWrap(True); v.addWidget(self.lbl)

        split = QSplitter(Qt.Horizontal)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["文件", "类型", "位置", "命中内容"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 200)
        self.table.doubleClicked.connect(lambda _=None: self._open_file())
        self.table.currentCellChanged.connect(lambda *a: self._on_select())
        split.addWidget(self.table)

        self.preview = QLabel("选中一行查看预览")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumWidth(260)
        self.preview.setStyleSheet("color:#888;border:1px solid #ddd;background:#fafafa;")
        split.addWidget(self.preview)
        split.setStretchFactor(0, 3); split.setStretchFactor(1, 1)
        v.addWidget(split, 1)

        bar = QHBoxLayout()
        b_open = QPushButton("打开文件"); b_open.clicked.connect(self._open_file)
        b_folder = QPushButton("打开所在文件夹"); b_folder.clicked.connect(self._open_folder)
        b_copy = QPushButton("复制路径"); b_copy.clicked.connect(self._copy_path)
        bar.addWidget(b_open); bar.addWidget(b_folder); bar.addWidget(b_copy); bar.addStretch(1)
        v.addLayout(bar)

        self.refresh_index()

    # ---------- 索引 ----------
    def _ensure_index(self):
        if self.index is None and os.path.exists(self.state.index_db):
            self.index = ResourceIndex(self.state.index_db)
        return self.index

    def refresh_index(self):
        if self.index is not None:
            self.index.close(); self.index = None
        idx = self._ensure_index()
        if not idx:
            self.lbl.setText("索引为空。请先到「文字识别(OCR)」或「音频·转写与索引」建立索引。")
            return
        s = idx.stats()
        self.lbl.setText("索引：%d 个资产（图片 %d / 音视频 %d）/ %d 个文本单元　引擎：%s"
                         % (s['assets'], s['image'], s['audio'], s['units'],
                            "FTS5(快)" if s['fts'] else "LIKE"))
        if self.ed.text().strip():
            self.search()

    # ---------- 搜索 ----------
    def search(self):
        q = self.ed.text().strip()
        idx = self._ensure_index()
        if not idx:
            QMessageBox.information(self, "无索引", "还没有可搜索的内容。请先建立索引。"); return
        if not q:
            return
        kinds = self.cmb_kind.currentData()
        try:
            self.rows = idx.search(q, kinds=kinds, limit=400)
        except Exception as e:
            QMessageBox.critical(self, "搜索出错", str(e)); return
        self.table.setRowCount(0)
        for r in self.rows:
            row = self.table.rowCount(); self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(r.get('name', '')))
            self.table.setItem(row, 1, QTableWidgetItem(_KIND_LABEL.get(r.get('kind'), r.get('kind', ''))))
            self.table.setItem(row, 2, QTableWidgetItem(self._locator(r)))
            self.table.setItem(row, 3, QTableWidgetItem(r.get('text', '')))
        n_files = len({r['path'] for r in self.rows})
        self.lbl.setText("命中 %d 处，分布在 %d 个文件。双击某行打开对应文件。" % (len(self.rows), n_files)
                         if self.rows else "没有命中。换个关键字试试。")

    @staticmethod
    def _locator(r):
        if r.get('kind') == KIND_IMAGE:
            if r.get('x') is not None:
                return "区域(%d,%d)" % (int(r['x']), int(r['y']))
            return "—"
        return "%s–%s" % (_fmt_time(r.get('t_start')), _fmt_time(r.get('t_end')))

    # ---------- 选中/预览/打开 ----------
    def _sel(self):
        r = self.table.currentRow()
        return self.rows[r] if 0 <= r < len(self.rows) else None

    def _on_select(self):
        r = self._sel()
        if not r:
            return
        if r.get('kind') == KIND_IMAGE and os.path.exists(r['path']):
            pix = QPixmap(r['path'])
            if not pix.isNull():
                self.preview.setPixmap(pix.scaled(self.preview.width(), self.preview.height(),
                                                  Qt.KeepAspectRatio, Qt.SmoothTransformation))
                return
        self.preview.setText("%s\n\n%s" % (_KIND_LABEL.get(r.get('kind'), ''), os.path.basename(r['path'])))
        self.preview.setPixmap(QPixmap())

    def _open_file(self):
        r = self._sel()
        if not r:
            return
        if not os.path.exists(r['path']):
            QMessageBox.warning(self, "文件不存在", "源文件可能已被移动或删除：\n" + r['path']); return
        self._os_open(r['path'])

    def _open_folder(self):
        r = self._sel()
        if not r:
            return
        path = r['path']
        if sys.platform.startswith('win'):
            subprocess.Popen(['explorer', '/select,', os.path.normpath(path)])
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', '-R', path])
        else:
            self._os_open(os.path.dirname(path))

    def _copy_path(self):
        r = self._sel()
        if r:
            QApplication.clipboard().setText(r['path'])
            self.lbl.setText("已复制路径：" + r['path'])

    @staticmethod
    def _os_open(path):
        try:
            if sys.platform.startswith('win'):
                os.startfile(path)            # noqa
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', path])
            else:
                subprocess.Popen(['xdg-open', path])
        except Exception:
            pass
