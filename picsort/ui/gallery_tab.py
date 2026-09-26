# -*- coding: utf-8 -*-
"""人物库页签：人物列表 + 该人物的人脸预览（可打开原图/逐张删除纠错）+ 新建/删除/重命名合并/设为本人/加样例。"""
import os
import sys
import subprocess
import numpy as np
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QListWidget, QPushButton,
                               QLabel, QFileDialog, QInputDialog, QMessageBox, QDialog,
                               QGridLayout, QDoubleSpinBox, QFormLayout, QApplication,
                               QScrollArea, QFrame)
from PySide6.QtGui import QImage, QPixmap, QIcon
from PySide6.QtCore import Qt, QSize
from ..gallery import Gallery
from ..face_engine import FaceEngine
from ..decoder import open_image


def np_to_pixmap(arr):
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    qimg = QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


class FaceSelectDialog(QDialog):
    def __init__(self, rgb, faces, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择目标人脸")
        self.chosen = None
        lay = QGridLayout(self)
        lay.addWidget(QLabel("检测到 %d 张脸，点选属于该人物的那张：" % len(faces)), 0, 0, 1, 4)
        for i, (bbox, emb, score) in enumerate(faces):
            x1, y1, x2, y2 = [int(v) for v in bbox]
            x1 = max(0, x1); y1 = max(0, y1); x2 = min(rgb.shape[1], x2); y2 = min(rgb.shape[0], y2)
            crop = rgb[y1:y2, x1:x2]
            btn = QPushButton()
            if crop.size:
                pm = np_to_pixmap(crop).scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                btn.setIcon(QIcon(pm)); btn.setIconSize(QSize(96, 96))
            btn.setText("脸%d" % (i + 1))
            btn.clicked.connect(lambda _=False, e=emb: self._pick(e))
            lay.addWidget(btn, 1 + i // 4, i % 4)

    def _pick(self, emb):
        self.chosen = emb; self.accept()


class ImagePreviewDialog(QDialog):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.setWindowTitle(os.path.basename(path))
        lay = QVBoxLayout(self)
        lbl = QLabel(); pix = QPixmap(path)
        if not pix.isNull():
            if max(pix.width(), pix.height()) > 760:
                pix = pix.scaled(760, 760, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            lbl.setPixmap(pix)
        lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(lbl)


class GalleryTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.gallery = Gallery(state.gallery_root)
        self.fe = None
        self._build()
        self._refresh()

    def _ensure_fe(self):
        if self.fe is None:
            self.fe = FaceEngine('auto')
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self.fe.load()
            finally:
                QApplication.restoreOverrideCursor()
        return self.fe

    def _build(self):
        root = QHBoxLayout(self)
        # 左：人物列表 + 操作
        left = QVBoxLayout()
        left.addWidget(QLabel("人物"))
        self.lst = QListWidget()
        self.lst.currentRowChanged.connect(lambda _: self._on_select())
        left.addWidget(self.lst, 1)
        row1 = QHBoxLayout()
        for txt, fn in (("新建", self.new_person), ("删除", self.remove_person)):
            b = QPushButton(txt); b.clicked.connect(fn); row1.addWidget(b)
        left.addLayout(row1)
        row2 = QHBoxLayout()
        for txt, fn in (("重命名/合并", self.rename_person), ("设为本人", self.set_self)):
            b = QPushButton(txt); b.clicked.connect(fn); row2.addWidget(b)
        left.addLayout(row2)
        b_cal = QPushButton("🎯 阈值校准（用现有样本自动建议）")
        b_cal.clicked.connect(self.calibrate)
        left.addWidget(b_cal)
        root.addLayout(left, 1)

        # 右：详情 + 人脸预览
        right = QVBoxLayout()
        self.lbl_name = QLabel("（未选择人物）")
        self.lbl_name.setStyleSheet("font-size:16px;font-weight:bold;")
        right.addWidget(self.lbl_name)
        form = QFormLayout()
        self.lbl_count = QLabel("0")
        form.addRow("人脸样本数：", self.lbl_count)
        self.spin = QDoubleSpinBox(); self.spin.setRange(0.0, 1.0); self.spin.setSingleStep(0.01)
        self.spin.setValue(0.30); self.spin.valueChanged.connect(self._on_threshold)
        form.addRow("识别阈值：", self.spin)
        right.addLayout(form)
        b_add = QPushButton("＋ 添加样例图（自动框脸）"); b_add.clicked.connect(self.add_samples)
        right.addWidget(b_add)
        right.addWidget(QLabel("这个人的代表人脸（点 × 删除标错的，名字标错就用左侧“重命名/合并”）："))
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.holder = QWidget(); self.pgrid = QGridLayout(self.holder)
        self.scroll.setWidget(self.holder)
        right.addWidget(self.scroll, 1)
        root.addLayout(right, 2)

    # ---------- 数据 ----------
    def _refresh(self):
        cur = self._current_name()
        self.lst.clear()
        for p in self.gallery.persons.values():
            tag = "（本人）" if p.is_self else ""
            self.lst.addItem("%s%s  [%d]" % (p.name, tag, self.gallery.sample_count(p.name)))
        self._names = list(self.gallery.persons.keys())
        if cur in self._names:
            self.lst.setCurrentRow(self._names.index(cur))

    def _current_name(self):
        i = self.lst.currentRow()
        if 0 <= i < len(getattr(self, "_names", [])):
            return self._names[i]
        return None

    def _clear_grid(self):
        while self.pgrid.count():
            it = self.pgrid.takeAt(0); w = it.widget()
            if w: w.deleteLater()

    def _on_select(self):
        name = self._current_name()
        self._clear_grid()
        if not name:
            self.lbl_name.setText("（未选择人物）"); self.lbl_count.setText("0"); return
        p = self.gallery.persons[name]
        self.lbl_name.setText(name + ("　（本人）" if p.is_self else ""))
        self.lbl_count.setText(str(self.gallery.sample_count(name)))
        self.spin.blockSignals(True); self.spin.setValue(p.threshold); self.spin.blockSignals(False)
        # 预览缩略图
        cols = 4
        samples = self.gallery.sample_paths(name)
        if not samples:
            self.pgrid.addWidget(QLabel("（暂无预览图。重新跑一次“人脸聚类标注”会给每人存代表脸。）"), 0, 0)
            return
        for i, (fn, path) in enumerate(samples):
            card = QFrame(); card.setFrameShape(QFrame.StyledPanel)
            cv = QVBoxLayout(card); cv.setContentsMargins(4, 4, 4, 4)
            btn = QPushButton(); pix = QPixmap(path)
            if not pix.isNull():
                btn.setIcon(QIcon(pix)); btn.setIconSize(QSize(150, 150))
            src = self.gallery.source_of(name, fn)
            btn.setToolTip("点击放大查看" + (("\n来源：" + src) if src else ""))
            btn.clicked.connect(lambda _=False, p=path: ImagePreviewDialog(p, self).exec())
            cv.addWidget(btn)
            brow = QHBoxLayout()
            b_src = QPushButton("原图")
            b_src.setToolTip(("打开原始照片：\n" + src) if src else
                             "该样例是旧版本添加的，没有原图记录")
            if not src:
                b_src.setEnabled(False)
            b_src.clicked.connect(lambda _=False, n=name, f=fn: self._open_source(n, f))
            brow.addWidget(b_src)
            x = QPushButton("× 删除"); x.clicked.connect(lambda _=False, n=name, f=fn: self._del_sample(n, f))
            brow.addWidget(x)
            cv.addLayout(brow)
            self.pgrid.addWidget(card, i // cols, i % cols)

    def _del_sample(self, name, fn):
        self.gallery.remove_sample(name, fn)
        self._on_select()

    def _open_source(self, name, fn):
        """用系统看图器打开该样例脸来自的原始照片。"""
        src = self.gallery.source_of(name, fn)
        if not src:
            QMessageBox.information(self, "无来源记录",
                                    "该样例是旧版本添加的，没有记录原图路径。\n"
                                    "重新跑一次「人脸聚类标注」或重新添加样例即可带上来源。")
            return
        if not os.path.exists(src):
            QMessageBox.warning(self, "原图不存在",
                                "记录的原图路径已失效（可能被移动/删除）：\n" + src)
            return
        try:
            if sys.platform.startswith('win'):
                os.startfile(src)          # noqa —— 用系统看图器打开原图
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', src])
            else:
                subprocess.Popen(['xdg-open', src])
        except Exception:
            try:                            # 兜底：在文件夹中定位
                if sys.platform.startswith('win'):
                    subprocess.Popen(['explorer', '/select,', os.path.normpath(src)])
            except Exception:
                pass

    def new_person(self):
        name, ok = QInputDialog.getText(self, "新建人物", "姓名（将作为文件夹名）：")
        if ok and name.strip():
            self.gallery.add_person(name.strip()); self._refresh()

    def remove_person(self):
        name = self._current_name()
        if name and QMessageBox.question(self, "删除", "确定删除人物「%s」及其样例？" % name) == QMessageBox.Yes:
            self.gallery.remove_person(name); self._refresh(); self._on_select()

    def rename_person(self):
        name = self._current_name()
        if not name:
            return
        new, ok = QInputDialog.getText(self, "重命名 / 合并",
                                       "新名字（若与已有人物同名，则把两组合并为一个人）：", text=name)
        if ok and new.strip():
            self.gallery.rename_person(name, new.strip()); self._refresh()

    def set_self(self):
        name = self._current_name()
        if name:
            self.gallery.set_self(name); self._refresh()

    def _on_threshold(self, v):
        name = self._current_name()
        if name:
            self.gallery.persons[name].threshold = float(v); self.gallery.save()

    def calibrate(self):
        """留一验证给每人建议阈值，用户确认后应用。"""
        from ..calibrate import suggest_thresholds
        from PySide6.QtWidgets import (QDialog, QVBoxLayout, QTableWidget, QTableWidgetItem,
                                       QHeaderView, QDialogButtonBox, QLabel as _QL)
        sug = suggest_thresholds(self.gallery.embeds)
        if not sug:
            QMessageBox.information(self, "无数据", "人物库还没有人脸样本。"); return
        dlg = QDialog(self); dlg.setWindowTitle("阈值校准建议")
        lay = QVBoxLayout(dlg)
        tip = _QL("依据现有样本的组内/组间相似度给出建议。⚠ 表示该人与他人样本区分度不足，"
                  "建议补充更清晰的样例或清理混入的错脸。点「应用」写入建议阈值。")
        tip.setWordWrap(True); lay.addWidget(tip)
        tbl = QTableWidget(len(sug), 6)
        tbl.setHorizontalHeaderLabels(["人物", "样本数", "当前阈值", "建议阈值", "组内最小", "组间最大"])
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        for i, (name, s) in enumerate(sorted(sug.items())):
            cur = self.gallery.threshold_of(name)
            flag = "" if s["separable"] else " ⚠"
            vals = [name + flag, str(s["n"]), "%.2f" % cur, "%.2f" % s["suggest"],
                    "-" if s["genuine_min"] is None else "%.3f" % s["genuine_min"],
                    "-" if s["impostor_max"] is None else "%.3f" % s["impostor_max"]]
            for j, v in enumerate(vals):
                tbl.setItem(i, j, QTableWidgetItem(v))
        tbl.setEditTriggers(tbl.EditTrigger.NoEditTriggers)
        lay.addWidget(tbl)
        bb = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Apply).setText("应用建议阈值")
        bb.button(QDialogButtonBox.Apply).clicked.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.resize(560, 360)
        if dlg.exec() == QDialog.Accepted:
            n = 0
            for name, s in sug.items():
                if name in self.gallery.persons:
                    self.gallery.persons[name].threshold = float(s["suggest"]); n += 1
            self.gallery.save()
            self._refresh(); self._on_select()
            QMessageBox.information(self, "已应用", "已更新 %d 个人物的识别阈值。" % n)

    def add_samples(self):
        name = self._current_name()
        if not name:
            QMessageBox.information(self, "提示", "请先在左侧选择/新建一个人物。"); return
        files, _ = QFileDialog.getOpenFileNames(self, "选择样例图", "",
                                                "图片 (*.jpg *.jpeg *.png *.bmp *.webp *.heic *.heif)")
        if not files:
            return
        fe = self._ensure_fe()
        added = skipped = 0
        for fp in files:
            try:
                img = open_image(fp); faces, rgb = fe.detect_for_preview(img)
            except Exception:
                skipped += 1; continue
            if not faces:
                skipped += 1; continue
            if len(faces) == 1:
                self.gallery.add_sample(name, fp, faces[0][1]); added += 1
            else:
                dlg = FaceSelectDialog(rgb, faces, self)
                if dlg.exec() == QDialog.Accepted and dlg.chosen is not None:
                    self.gallery.add_sample(name, fp, dlg.chosen); added += 1
                else:
                    skipped += 1
        self._refresh(); self._on_select()
        QMessageBox.information(self, "完成", "已加入 %d 张样例，跳过 %d 张。" % (added, skipped))
