# -*- coding: utf-8 -*-
"""人脸搜索页签：选一张照片 → 点选目标脸 → 在指定目录里找同一个人的所有照片。

实现：查询脸取 InsightFace 512 维向量；对目录做一次扫脸（复用 cluster.scan_faces，
带进度），按余弦相似度过滤排序。也可直接对比人物库，秒出该脸最像谁。
"""
import os
import sys
import subprocess
import traceback
import numpy as np
from PySide6.QtCore import QThread, Signal, Qt, QSize
from PySide6.QtGui import QPixmap, QImage, QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QLineEdit, QFileDialog, QDoubleSpinBox, QProgressBar,
                               QMessageBox, QListWidget, QListWidgetItem, QListView,
                               QDialog, QApplication)
from ..models import DEFAULT_EXCLUDE
from ..gallery import Gallery
from .gallery_tab import FaceSelectDialog, np_to_pixmap
from .widgets import page_layout, primary


class ScanWorker(QThread):
    sig_prog = Signal(int, int, int)
    sig_done = Signal(object)              # [(path, score)]
    sig_err = Signal(str)

    def __init__(self, folder, query_emb, threshold, device):
        super().__init__()
        self.folder = folder
        self.q = np.asarray(query_emb, dtype=np.float32)
        self.threshold = float(threshold)
        self.device = device

    def run(self):
        try:
            from ..face_engine import FaceEngine
            from .. import cluster as C
            fe = FaceEngine(self.device)
            fe.load()
            items = C.scan_faces([self.folder], fe, exclude=DEFAULT_EXCLUDE,
                                 progress=lambda d, t, f: self.sig_prog.emit(d, t, f))
            best = {}                                  # path -> 最高相似度
            for it in items:
                s = float(np.dot(it.emb, self.q))
                if s >= self.threshold and s > best.get(it.path, -1.0):
                    best[it.path] = s
            out = sorted(best.items(), key=lambda kv: -kv[1])
            self.sig_done.emit(out)
        except Exception:
            self.sig_err.emit(traceback.format_exc())


class FaceSearchTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.fe = None
        self.query_emb = None
        self.worker = None
        self.results = []
        self._build()

    def _build(self):
        v, self.header = page_layout(
            self, "人脸搜索",
            "选一张含目标人脸的照片：先告诉你 TA 最像人物库里的谁，再在目录里找出所有同一个人的照片。")

        from PySide6.QtWidgets import QFrame
        cardf = QFrame(); cardf.setObjectName("card")
        ch = QHBoxLayout(cardf); ch.setContentsMargins(16, 14, 16, 14); ch.setSpacing(14)
        self.lbl_face = QLabel("未选择")
        self.lbl_face.setFixedSize(88, 88)
        self.lbl_face.setObjectName("preview")
        self.lbl_face.setAlignment(Qt.AlignCenter)
        ch.addWidget(self.lbl_face)
        col = QVBoxLayout(); col.setSpacing(8)
        r1 = QHBoxLayout()
        b_pick = primary(QPushButton("① 选择照片…"))
        b_pick.clicked.connect(self._pick_photo)
        r1.addWidget(b_pick)
        self.lbl_who = QLabel("还没有选择目标人脸")
        self.lbl_who.setObjectName("hint")
        self.lbl_who.setWordWrap(True)
        r1.addWidget(self.lbl_who, 1)
        col.addLayout(r1)
        r2 = QHBoxLayout(); r2.setSpacing(8)
        r2.addWidget(QLabel("② 搜索目录"))
        self.ed_dir = QLineEdit(self.state.cfg.output or "")
        r2.addWidget(self.ed_dir, 1)
        b_br = QPushButton("浏览…"); b_br.clicked.connect(self._browse); r2.addWidget(b_br)
        r2.addWidget(QLabel("相似度 ≥"))
        self.spin = QDoubleSpinBox(); self.spin.setRange(0.1, 0.9)
        self.spin.setSingleStep(0.05); self.spin.setValue(0.35)
        r2.addWidget(self.spin)
        self.b_go = primary(QPushButton("③ 开始搜索")); self.b_go.clicked.connect(self._start)
        r2.addWidget(self.b_go)
        col.addLayout(r2)
        ch.addLayout(col, 1)
        v.addWidget(cardf)

        self.pbar = QProgressBar(); self.pbar.setTextVisible(False); self.pbar.setFixedHeight(6)
        v.addWidget(self.pbar)
        self.lbl = QLabel("目录大时较慢，建议对已整理的输出目录搜索。")
        self.lbl.setObjectName("hint"); self.lbl.setWordWrap(True); v.addWidget(self.lbl)

        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(160, 160))
        self.grid.setGridSize(QSize(184, 200))
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setSpacing(8)
        self.grid.setWordWrap(True)
        self.grid.itemDoubleClicked.connect(self._open_item)
        v.addWidget(self.grid, 1)

    # ---------- 选脸 ----------
    def _ensure_fe(self):
        if self.fe is None:
            from ..face_engine import FaceEngine
            self.fe = FaceEngine(self.state.cfg.device)
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self.fe.load()
            finally:
                QApplication.restoreOverrideCursor()
        return self.fe

    def _pick_photo(self):
        fp, _ = QFileDialog.getOpenFileName(self, "选择照片", "",
                                            "图片 (*.jpg *.jpeg *.png *.bmp *.webp *.heic *.heif)")
        if not fp:
            return
        try:
            from ..decoder import open_image
            fe = self._ensure_fe()
            faces, rgb = fe.detect_for_preview(open_image(fp))
        except Exception as e:
            QMessageBox.warning(self, "读取失败", str(e)[:300]); return
        if not faces:
            QMessageBox.information(self, "没有脸", "这张图里没检测到人脸。"); return
        if len(faces) == 1:
            bbox, emb, _s = faces[0]
        else:
            dlg = FaceSelectDialog(rgb, faces, self)
            if dlg.exec() != QDialog.Accepted or dlg.chosen is None:
                return
            emb = dlg.chosen
            bbox = next(b for b, e, _sc in faces if e is dlg.chosen)
        self.query_emb = np.asarray(emb, dtype=np.float32)
        # 缩略图
        x1, y1, x2, y2 = [int(t) for t in bbox]
        x1 = max(0, x1); y1 = max(0, y1)
        x2 = min(rgb.shape[1], x2); y2 = min(rgb.shape[0], y2)
        crop = rgb[y1:y2, x1:x2]
        if crop.size:
            self.lbl_face.setPixmap(np_to_pixmap(np.ascontiguousarray(crop)).scaled(
                72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        # 与人物库比对
        g = Gallery(self.state.gallery_root)
        name, score = g.best_match(self.query_emb)
        if name:
            self.lbl_who.setText("人物库比对：最像「%s」（相似度 %.2f%s）"
                                 % (name, score,
                                    "，高于其阈值" if score >= g.threshold_of(name) else "，低于阈值"))
        else:
            self.lbl_who.setText("人物库为空，仅做目录搜索。")

    # ---------- 搜索 ----------
    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "选择搜索目录")
        if d:
            self.ed_dir.setText(d)

    def _start(self):
        if self.query_emb is None:
            QMessageBox.information(self, "先选脸", "请先选择照片并确定目标人脸。"); return
        folder = self.ed_dir.text().strip()
        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(self, "目录无效", "请选择一个存在的目录。"); return
        self.b_go.setEnabled(False)
        self.pbar.setRange(0, 0)
        self.grid.clear()
        self.worker = ScanWorker(folder, self.query_emb, self.spin.value(),
                                 self.state.cfg.device)
        self.worker.sig_prog.connect(self._on_prog)
        self.worker.sig_done.connect(self._on_done)
        self.worker.sig_err.connect(self._on_err)
        self.worker.start()

    def _on_prog(self, done, total, faces):
        if total > 0:
            if self.pbar.maximum() != total:
                self.pbar.setRange(0, total)
            self.pbar.setValue(done)
            self.lbl.setText("扫描 %d/%d 张图，检出 %d 张脸…" % (done, total, faces))

    def _on_done(self, results):
        self.b_go.setEnabled(True)
        self.pbar.setRange(0, 1); self.pbar.setValue(1)
        self.results = results
        if not results:
            self.lbl.setText("没有找到相似度达标的照片。可把阈值调低（如 0.30）再试。"); return
        from PySide6.QtGui import QImageReader
        for path, score in results[:200]:
            it = QListWidgetItem("%.2f  %s" % (score, os.path.basename(path)[:20]))
            rd = QImageReader(path); rd.setAutoTransform(True)
            sz = rd.size()
            if sz.isValid() and sz.width() > 0:
                k = min(144 / sz.width(), 144 / sz.height(), 1.0)
                rd.setScaledSize(QSize(max(1, int(sz.width() * k)), max(1, int(sz.height() * k))))
            img = rd.read()
            if not img.isNull():
                it.setIcon(QIcon(QPixmap.fromImage(img)))
            it.setToolTip(path)
            it.setData(Qt.UserRole, path)
            self.grid.addItem(it)
        self.lbl.setText("找到 %d 张（按相似度降序，显示前 200）。双击打开。" % len(results))

    def _on_err(self, msg):
        self.b_go.setEnabled(True)
        self.pbar.setRange(0, 1); self.pbar.setValue(0)
        QMessageBox.critical(self, "搜索出错", msg[-1500:])

    def _open_item(self, item):
        path = item.data(Qt.UserRole)
        if path and os.path.exists(path):
            try:
                if sys.platform.startswith('win'):
                    os.startfile(path)      # noqa
                elif sys.platform == 'darwin':
                    subprocess.Popen(['open', path])
                else:
                    subprocess.Popen(['xdg-open', path])
            except Exception:
                pass
