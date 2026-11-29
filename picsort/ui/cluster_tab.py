# -*- coding: utf-8 -*-
"""人脸聚类标注页签：一键扫脸→聚类→每个聚类给代表脸→打标谁是谁→写入人物库。"""
import os, traceback
import numpy as np
from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QLineEdit, QFileDialog, QScrollArea, QGridLayout, QCheckBox,
                               QFrame, QMessageBox, QProgressBar)
from ..gallery import Gallery
from ..face_engine import FaceEngine
from ..models import DEFAULT_EXCLUDE
from .. import cluster as C
from .widgets import page_layout, primary, FlowLayout, clear_layout


def np_to_pix(arr, size=120):
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    qi = QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888)
    return QPixmap.fromImage(qi.copy()).scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


class ClusterWorker(QThread):
    sig_phase = Signal(str)
    sig_prog = Signal(int, int, int)      # done, total, faces
    sig_done = Signal(object)             # list of card dicts
    sig_err = Signal(str)

    def __init__(self, folder, device='auto'):
        super().__init__()
        self.folder = folder
        self.device = device
        self.items = []
        self.cards = []

    def run(self):
        try:
            self.sig_phase.emit("加载模型…")
            fe = FaceEngine(self.device); fe.load()
            self.sig_phase.emit("扫描人脸…")
            items = C.scan_faces([self.folder], fe, exclude=DEFAULT_EXCLUDE,
                                 progress=lambda d, t, f: self.sig_prog.emit(d, t, f))
            self.sig_phase.emit("聚类中…")
            clusters = C.cluster_faces(items)
            cards = []
            for idxs in clusters[:60]:
                rep = C.representative(items, idxs)
                cards.append({'idxs': idxs, 'count': len(idxs), 'rgb': C.crop_face(items[rep]), 'rep': rep})
            self.items = items
            self.cards = cards
            self.sig_done.emit(cards)
        except Exception:
            self.sig_err.emit(traceback.format_exc())


class ClusterTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.worker = None
        self.card_widgets = []     # [(card_dict, name_edit, self_chk)]
        self._build()

    def _build(self):
        v, self.header = page_layout(
            self, "聚类标注",
            "对目录里所有照片检测人脸并把同一个人聚成一组；给认识的组填上名字，保存后写入人物库。")
        self.b_save = primary(QPushButton("② 保存标注到人物库")); self.b_save.clicked.connect(self._save)
        self.b_save.setEnabled(False)
        self.header.add_action(self.b_save)

        top = QHBoxLayout(); top.setSpacing(8)
        top.addWidget(QLabel("扫描目录"))
        self.ed_dir = QLineEdit(self.state.cfg.output or "")
        self.ed_dir.setPlaceholderText("默认填你的输出目录（已整理好的照片）")
        top.addWidget(self.ed_dir, 1)
        b_br = QPushButton("浏览…"); b_br.clicked.connect(self._browse); top.addWidget(b_br)
        self.b_scan = primary(QPushButton("① 扫脸并聚类")); self.b_scan.clicked.connect(self._scan)
        top.addWidget(self.b_scan)
        v.addLayout(top)

        self.pbar = QProgressBar(); self.pbar.setTextVisible(False); self.pbar.setFixedHeight(6)
        v.addWidget(self.pbar)
        self.lbl = QLabel("点「① 扫脸并聚类」开始；每组给出一张代表脸，填上是谁即可（留空 = 忽略该组）。")
        self.lbl.setObjectName("hint"); self.lbl.setWordWrap(True); v.addWidget(self.lbl)

        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.holder = QWidget(); self.holder.setObjectName("thumbHolder")
        self.grid = FlowLayout(self.holder, spacing=12)
        self.scroll.setWidget(self.holder)
        v.addWidget(self.scroll, 1)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "选择要扫描的目录")
        if d:
            self.ed_dir.setText(d)

    def _scan(self):
        folder = self.ed_dir.text().strip()
        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(self, "目录无效", "请选择一个存在的目录。"); return
        self.b_scan.setEnabled(False); self.b_save.setEnabled(False)
        self.pbar.setRange(0, 0)
        self._clear_grid()
        self.worker = ClusterWorker(folder, self.state.cfg.device)
        self.worker.sig_phase.connect(lambda s: self.lbl.setText("阶段：" + s))
        self.worker.sig_prog.connect(self._on_prog)
        self.worker.sig_done.connect(self._on_done)
        self.worker.sig_err.connect(self._on_err)
        self.worker.start()

    def _on_prog(self, done, total, faces):
        if total > 0:
            if self.pbar.maximum() != total:
                self.pbar.setRange(0, total)
            self.pbar.setValue(done)
            self.lbl.setText("扫描人脸：%d/%d 张图，已找到 %d 张脸" % (done, total, faces))

    def _clear_grid(self):
        clear_layout(self.grid)
        self.card_widgets = []

    def _on_done(self, cards):
        self.pbar.setRange(0, 1); self.pbar.setValue(1)
        self.b_scan.setEnabled(True)
        if not cards:
            self.lbl.setText("没聚出人物组（可能照片太少或人脸太小）。"); return
        self.lbl.setText("共 %d 组。给认识的填上姓名（“自己”请勾选），留空=忽略，然后点②保存。" % len(cards))
        for i, card in enumerate(cards):
            frame = QFrame(); frame.setObjectName("thumbCard"); frame.setFixedWidth(170)
            cv = QVBoxLayout(frame); cv.setContentsMargins(8, 8, 8, 8); cv.setSpacing(6)
            thumb = QLabel(); thumb.setPixmap(np_to_pix(card['rgb'], 120)); thumb.setAlignment(Qt.AlignCenter)
            cv.addWidget(thumb)
            cnt = QLabel("%d 张" % card['count'], alignment=Qt.AlignCenter); cnt.setObjectName("thumbCaption")
            cv.addWidget(cnt)
            name = QLineEdit(); name.setPlaceholderText("这是谁？")
            cv.addWidget(name)
            chk = QCheckBox("自己")
            cv.addWidget(chk, alignment=Qt.AlignCenter)
            self.grid.addWidget(frame)
            self.card_widgets.append((card, name, chk))
        self.b_save.setEnabled(True)

    def _on_err(self, msg):
        self.b_scan.setEnabled(True); self.pbar.setRange(0, 1); self.pbar.setValue(0)
        self.lbl.setText("出错了。")
        QMessageBox.critical(self, "扫描出错", msg[-1500:])

    def _save(self):
        if not self.worker or not self.worker.items:
            return
        items = self.worker.items
        g = Gallery(self.state.gallery_root)
        saved = 0
        for card, name_edit, chk in self.card_widgets:
            name = name_edit.text().strip()
            if not name:
                continue
            idxs = card['idxs']
            # 向量与代表脸缩略图一一绑定加入（之后删缩略图会同步删向量）；同一张原图只解码一次
            from ..decoder import open_image, to_bgr
            first = True
            last_path, last_rgb = None, None
            for j in sorted(idxs, key=lambda k: items[k].path):
                it = items[j]
                if it.path != last_path:
                    try:
                        last_rgb = to_bgr(open_image(it.path))[:, :, ::-1]
                    except Exception:
                        last_rgb = None
                    last_path = it.path
                crop = None
                if last_rgb is not None:
                    try:
                        crop = C.crop_from(last_rgb, it.bbox)
                    except Exception:
                        crop = None
                g.add_face(name, it.emb, rgb=crop,
                           is_self=(chk.isChecked() and first), do_save=False,
                           src_path=it.path)
                first = False
            g.save()
            saved += 1
        QMessageBox.information(self, "已保存",
                               "已把 %d 组写入人物库。之后整理时就会用它们识别这些人。" % saved)
