# -*- coding: utf-8 -*-
"""人物库页签：人物列表 + 该人物的人脸预览（可打开原图/逐张删除纠错）+ 新建/删除/重命名合并/设为本人/加样例。"""
import os
import sys
import subprocess
import numpy as np
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QListWidget, QPushButton,
                               QLabel, QFileDialog, QInputDialog, QMessageBox, QDialog,
                               QGridLayout, QDoubleSpinBox, QFormLayout, QApplication,
                               QScrollArea, QFrame, QSizePolicy)
from PySide6.QtGui import QImage, QPixmap, QIcon
from PySide6.QtCore import Qt, QSize
from ..gallery import Gallery
from ..face_engine import FaceEngine
from ..decoder import open_image
from .widgets import page_layout, primary, danger, FlowLayout, clear_layout, EmptyState, open_path, reveal_path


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
        if self.lst.currentRow() < 0 and self.lst.count():
            self.lst.setCurrentRow(0)
        else:
            self._on_select()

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
        root, self.header = page_layout(
            self, "人物库",
            "录入本人、家人和朋友的样例人脸作为识别底库。整理照片时按这里的人物和阈值识别。")
        b_cal = QPushButton("🎯 阈值校准"); b_cal.setToolTip("用现有样本做留一验证，自动建议每人的识别阈值")
        b_cal.clicked.connect(self.calibrate)
        self.header.add_action(b_cal)
        b_new = primary(QPushButton("＋ 新建人物")); b_new.clicked.connect(self.new_person)
        self.header.add_action(b_new)

        from PySide6.QtWidgets import QSplitter, QLineEdit
        split = QSplitter(Qt.Horizontal); split.setChildrenCollapsible(False)

        # 左：人物列表（可过滤）
        left = QFrame(); left.setObjectName("card")
        lv = QVBoxLayout(left); lv.setContentsMargins(12, 12, 12, 12); lv.setSpacing(8)
        self.ed_filter = QLineEdit(); self.ed_filter.setPlaceholderText("筛选人物…")
        self.ed_filter.setClearButtonEnabled(True)
        self.ed_filter.textChanged.connect(self._apply_filter)
        lv.addWidget(self.ed_filter)
        self.lst = QListWidget()
        self.lst.setObjectName("personList")
        self.lst.currentRowChanged.connect(lambda _: self._on_select())
        lv.addWidget(self.lst, 1)
        self.lbl_total = QLabel(""); self.lbl_total.setObjectName("hint")
        lv.addWidget(self.lbl_total)
        left.setMinimumWidth(200); left.setMaximumWidth(320)
        split.addWidget(left)

        # 右：人物详情
        right = QFrame(); right.setObjectName("card")
        rv = QVBoxLayout(right); rv.setContentsMargins(16, 14, 16, 14); rv.setSpacing(10)
        head = QHBoxLayout(); head.setSpacing(8)
        self.lbl_name = QLabel("（未选择人物）"); self.lbl_name.setObjectName("pageTitle")
        self.lbl_name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_name.setMinimumWidth(80)
        head.addWidget(self.lbl_name, 1)
        self.lbl_count = QLabel("0"); self.lbl_count.setObjectName("hint")
        self.lbl_count.setVisible(False)          # 数量并入标题显示，保留字段供兼容
        self.b_rename = QPushButton("重命名 / 合并"); self.b_rename.clicked.connect(self.rename_person)
        self.b_self = QPushButton("设为本人"); self.b_self.clicked.connect(self.set_self)
        self.b_remove = danger(QPushButton("删除")); self.b_remove.clicked.connect(self.remove_person)
        for b in (self.b_rename, self.b_self, self.b_remove):
            head.addWidget(b)
        rv.addLayout(head)

        bar = QHBoxLayout(); bar.setSpacing(8)
        bar.addWidget(QLabel("识别阈值"))
        self.spin = QDoubleSpinBox(); self.spin.setRange(0.0, 1.0); self.spin.setSingleStep(0.01)
        self.spin.setValue(0.30); self.spin.valueChanged.connect(self._on_threshold)
        self.spin.setToolTip("相似度高于该值才认为是此人；越高越严格。")
        bar.addWidget(self.spin)
        hint = QLabel("点缩略图放大，标错的点「删除」；名字标错用「重命名 / 合并」")
        hint.setObjectName("hint"); hint.setWordWrap(True)
        hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bar.addWidget(hint, 1)
        self.b_add = primary(QPushButton("＋ 添加样例图")); self.b_add.clicked.connect(self.add_samples)
        self.b_add.setToolTip("选择照片，自动框脸；多张脸时让你点选")
        bar.addWidget(self.b_add)
        rv.addLayout(bar)

        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.holder = QWidget(); self.holder.setObjectName("thumbHolder")
        self.pgrid = FlowLayout(self.holder, spacing=10)
        self.scroll.setWidget(self.holder)
        rv.addWidget(self.scroll, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 0); split.setStretchFactor(1, 1)
        split.setSizes([260, 1000])
        root.addWidget(split, 1)
        self._set_detail_enabled(False)

    def _set_detail_enabled(self, on):
        for w in (self.b_rename, self.b_self, self.b_remove, self.spin, self.b_add):
            w.setEnabled(on)

    def _apply_filter(self, text):
        t = text.strip().lower()
        for i in range(self.lst.count()):
            name = self._names[i] if i < len(getattr(self, "_names", [])) else ""
            self.lst.item(i).setHidden(bool(t) and t not in name.lower())

    # ---------- 数据 ----------
    def _refresh(self):
        cur = self._current_name()
        self.lst.clear()
        for p in self.gallery.persons.values():
            tag = "（本人）" if p.is_self else ""
            self.lst.addItem("%s%s  [%d]" % (p.name, tag, self.gallery.sample_count(p.name)))
        self._names = list(self.gallery.persons.keys())
        total = sum(self.gallery.sample_count(n) for n in self._names)
        self.lbl_total.setText("%d 人 · %d 个人脸样本" % (len(self._names), total))
        if cur in self._names:
            self.lst.setCurrentRow(self._names.index(cur))
        self._apply_filter(self.ed_filter.text())

    def _current_name(self):
        i = self.lst.currentRow()
        if 0 <= i < len(getattr(self, "_names", [])):
            return self._names[i]
        return None

    def _clear_grid(self):
        clear_layout(self.pgrid)

    def _on_select(self):
        name = self._current_name()
        self._clear_grid()
        if not name:
            self.lbl_name.setText("选择左侧人物查看样例"); self.lbl_count.setText("")
            self._set_detail_enabled(False); return
        self._set_detail_enabled(True)
        p = self.gallery.persons[name]
        import html as _html
        self.lbl_count.setText("%d 个人脸样本" % self.gallery.sample_count(name))
        self.lbl_name.setText('%s%s&nbsp;&nbsp;<span style="font-size:13px;font-weight:400;color:#8a90a0;">%s</span>'
                              % (_html.escape(name), "&nbsp;·&nbsp;本人" if p.is_self else "",
                                 self.lbl_count.text()))
        self.spin.blockSignals(True); self.spin.setValue(p.threshold); self.spin.blockSignals(False)
        # 预览缩略图
        samples = self.gallery.sample_paths(name)
        if not samples:
            e = QLabel("暂无预览图。用「＋ 添加样例图」，或在「聚类标注」里给此人打标后会自动存代表脸。")
            e.setObjectName("hint"); e.setWordWrap(True); e.setFixedWidth(420)
            self.pgrid.addWidget(e)
            return
        for i, (fn, path) in enumerate(samples):
            card = QFrame(); card.setObjectName("thumbCard"); card.setFixedWidth(176)
            cv = QVBoxLayout(card); cv.setContentsMargins(6, 6, 6, 6); cv.setSpacing(6)
            btn = QPushButton(); btn.setObjectName("thumbBtn"); btn.setFixedSize(162, 162)
            pix = QPixmap(path)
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
            x = danger(QPushButton("删除")); x.clicked.connect(lambda _=False, n=name, f=fn: self._del_sample(n, f))
            brow.addWidget(x)
            cv.addLayout(brow)
            self.pgrid.addWidget(card)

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
