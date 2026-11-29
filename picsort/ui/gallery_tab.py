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
from PySide6.QtCore import Qt, QSize, QThread, Signal
from ..gallery import Gallery
from ..face_engine import FaceEngine
from ..decoder import open_image
from .widgets import page_layout, primary, danger, FlowLayout, clear_layout, EmptyState, open_path, reveal_path
from .viewer import ImageViewer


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
        self.b_recover = QPushButton("🔗 找回原图")
        self.b_recover.setToolTip("旧版本录入的样例没有记录原图路径。\n"
                                  "在照片目录里重新比对，把样例和原始照片对应起来。")
        self.b_recover.clicked.connect(self.recover_sources)
        self.header.add_action(self.b_recover)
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
        miss = self._missing_count([name])
        self.lbl_count.setText("%d 个人脸样本%s" % (self.gallery.sample_count(name),
                                                   (" · %d 张未记录原图" % miss) if miss else ""))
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
            cv = QVBoxLayout(card); cv.setContentsMargins(6, 6, 6, 6); cv.setSpacing(4)
            btn = QPushButton(); btn.setObjectName("thumbBtn"); btn.setFixedSize(162, 162)
            pix = QPixmap(path)
            if not pix.isNull():
                btn.setIcon(QIcon(pix)); btn.setIconSize(QSize(150, 150))
            src = self.gallery.source_of(name, fn)
            has_src = bool(src) and os.path.exists(src)
            btn.setToolTip(("点击查看原图\n" + src) if has_src else
                           ("记录的原图已不存在：\n" + src + "\n点击查看样例") if src else
                           "点击查看样例（未记录原图，可用右上角「找回原图」）")
            btn.clicked.connect(lambda _=False, n=name, f=fn, p=path: self._view(n, f, p))
            cv.addWidget(btn)
            cap = QLabel(os.path.basename(src) if has_src else ("原图已移动" if src else "未记录原图"))
            cap.setObjectName("thumbCaption" if has_src else "thumbCaptionWarn")
            cap.setAlignment(Qt.AlignCenter)
            cap.setToolTip(src or "")
            cap.setMaximumWidth(162)
            cv.addWidget(cap)
            brow = QHBoxLayout(); brow.setSpacing(4)
            b_open = QPushButton("打开"); b_open.setObjectName("mini")
            b_open.setToolTip("用系统图片查看器打开原图")
            b_open.clicked.connect(lambda _=False, sp=src: open_path(sp))
            b_loc = QPushButton("位置"); b_loc.setObjectName("mini")
            b_loc.setToolTip("在资源管理器中定位原图")
            b_loc.clicked.connect(lambda _=False, sp=src: reveal_path(sp))
            for b in (b_open, b_loc):
                b.setEnabled(has_src)
            x = danger(QPushButton("删除")); x.setObjectName("mini")
            x.setToolTip("从人物库删除这张样例（同时删除对应的人脸特征）")
            x.clicked.connect(lambda _=False, n=name, f=fn: self._del_sample(n, f))
            brow.addWidget(b_open); brow.addWidget(b_loc); brow.addWidget(x)
            cv.addLayout(brow)
            self.pgrid.addWidget(card)

    def _del_sample(self, name, fn):
        self.gallery.remove_sample(name, fn)
        self._on_select()

    def _view(self, name, fn, sample_path):
        """内置查看器：有原图看原图，否则看样例裁剪并说明。"""
        src = self.gallery.source_of(name, fn)
        if src and os.path.exists(src):
            ImageViewer(src, self, title="%s · 原图" % name).exec()
        else:
            note = ("记录的原图已不存在（可能被移动），这里显示的是样例裁剪：" + src) if src else \
                   "这张样例没有记录原图，这里显示的是样例裁剪。可用右上角「🔗 找回原图」自动查找。"
            ImageViewer(sample_path, self, title="%s · 样例" % name, note=note,
                        actions_enabled=False).exec()

    def _missing_count(self, names):
        from ..source_recover import pending_samples
        return len(pending_samples(self.gallery, names))

    def recover_sources(self):
        # 默认查原始照片所在的输入目录（输出目录只是整理后的副本）
        cands = [d for d in (self.state.cfg.inputs or []) if os.path.isdir(d)]
        default = cands[0] if cands else (self.state.cfg.output or "")
        dlg = RecoverDialog(self.gallery, self._current_name(), default,
                            self.state.cfg.device, self)
        dlg.exec()
        if dlg.found:
            self._refresh(); self._on_select()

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


class RecoverWorker(QThread):
    sig_prog = Signal(int, int, int, int)
    sig_log = Signal(str)
    sig_done = Signal(object)
    sig_err = Signal(str)

    def __init__(self, gallery, names, dirs, device):
        super().__init__()
        self.gallery, self.names, self.dirs, self.device = gallery, names, dirs, device
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        import traceback
        from ..source_recover import recover_sources
        w = self

        class _L:
            def info(self, m): w.sig_log.emit(m)
            warn = error = info
        try:
            self.sig_log.emit("加载人脸模型…")
            fe = FaceEngine(self.device, logger=_L()); fe.load()
            st = recover_sources(self.gallery, self.names, self.dirs, fe,
                                 progress=lambda d, t, f, l: self.sig_prog.emit(d, t, f, l),
                                 should_stop=lambda: self._stop, logger=_L())
            self.sig_done.emit(st)
        except Exception:
            self.sig_err.emit(traceback.format_exc())


class RecoverDialog(QDialog):
    """找回原图：选目录与范围 → 后台比对 → 写回人物库来源记录。"""

    def __init__(self, gallery, current, default_dir, device, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import (QLineEdit, QRadioButton, QProgressBar, QPlainTextEdit)
        from ..source_recover import pending_samples
        self.gallery, self.current, self.device = gallery, current, device
        self.worker = None
        self.found = 0
        self.setWindowTitle("找回原图")
        self.resize(620, 460)
        v = QVBoxLayout(self); v.setContentsMargins(18, 16, 18, 16); v.setSpacing(10)
        tip = QLabel("旧版本录入的样例没有记录来自哪张照片。这里会在你指定的照片目录里重新检测人脸，"
                     "按「裁剪位置与像素完全一致」比对，所以只会对上当年裁出这张样例的那张照片，"
                     "不会把同一个人的其他照片误认成原图。整张复制进来的样例按文件内容比对。")
        tip.setWordWrap(True); tip.setObjectName("hint")
        v.addWidget(tip)

        row = QHBoxLayout(); row.setSpacing(8)
        row.addWidget(QLabel("照片目录"))
        self.ed_dir = QLineEdit(default_dir)
        self.ed_dir.setPlaceholderText("当年做聚类标注 / 添加样例时用的照片所在目录")
        row.addWidget(self.ed_dir, 1)
        b_br = QPushButton("浏览…"); b_br.setAutoDefault(False)
        b_br.clicked.connect(self._browse); row.addWidget(b_br)
        v.addLayout(row)

        allnames = list(gallery.persons.keys())
        n_all = len(pending_samples(gallery, allnames))
        n_cur = len(pending_samples(gallery, [current])) if current else 0
        r2 = QHBoxLayout()
        self.rb_cur = QRadioButton("当前人物「%s」（%d 张未记录）" % (current or "—", n_cur))
        self.rb_all = QRadioButton("全部人物（%d 张未记录）" % n_all)
        self.rb_cur.setEnabled(bool(current) and n_cur > 0)
        (self.rb_cur if (current and n_cur) else self.rb_all).setChecked(True)
        r2.addWidget(self.rb_cur); r2.addWidget(self.rb_all); r2.addStretch(1)
        v.addLayout(r2)

        self.pbar = QProgressBar(); self.pbar.setTextVisible(False); self.pbar.setFixedHeight(8)
        v.addWidget(self.pbar)
        self.lbl = QLabel("先比对整理台账里归到该人物的照片，再扫目录其余照片；全部找到即提前结束。")
        self.lbl.setObjectName("hint"); self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setObjectName("log")
        v.addWidget(self.log, 1)

        bar = QHBoxLayout()
        bar.addStretch(1)
        self.b_start = primary(QPushButton("开始找回")); self.b_start.clicked.connect(self._start)
        self.b_start.setEnabled(n_all > 0)
        self.b_stop = QPushButton("停止"); self.b_stop.setEnabled(False); self.b_stop.clicked.connect(self._stop)
        b_close = QPushButton("关闭"); b_close.clicked.connect(self.reject)
        for b in (self.b_stop, b_close):
            b.setAutoDefault(False)
        self.b_start.setDefault(True)
        bar.addWidget(self.b_start); bar.addWidget(self.b_stop); bar.addWidget(b_close)
        v.addLayout(bar)
        if n_all == 0:
            self.lbl.setText("所有样例都已有原图记录，无需找回。")

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "选择照片目录", self.ed_dir.text())
        if d:
            self.ed_dir.setText(d)

    def _start(self):
        d = self.ed_dir.text().strip()
        if not d or not os.path.isdir(d):
            QMessageBox.warning(self, "目录无效", "请选择一个存在的照片目录。"); return
        names = [self.current] if self.rb_cur.isChecked() else list(self.gallery.persons.keys())
        self.log.clear(); self.pbar.setRange(0, 0)
        self.b_start.setEnabled(False); self.b_stop.setEnabled(True)
        self.worker = RecoverWorker(self.gallery, names, [d], self.device)
        self.worker.sig_log.connect(self.log.appendPlainText)
        self.worker.sig_prog.connect(self._on_prog)
        self.worker.sig_done.connect(self._on_done)
        self.worker.sig_err.connect(self._on_err)
        self.worker.start()

    def _stop(self):
        if self.worker:
            self.worker.stop(); self.lbl.setText("正在停止…")

    def _on_prog(self, done, total, found, left):
        if total:
            self.pbar.setRange(0, total); self.pbar.setValue(done)
        self.lbl.setText("已比对 %d / %d 张照片 · 找回 %d 张 · 还差 %d 张" % (done, total, found, left))

    def _on_done(self, st):
        self.b_start.setEnabled(True); self.b_stop.setEnabled(False)
        self.pbar.setRange(0, 1); self.pbar.setValue(1)
        self.found = st.get("found", 0)
        left = st.get("left", st.get("pending", 0) - self.found)
        msg = "找回 %d 张样例的原图" % self.found
        if left:
            msg += "；还有 %d 张没找到——可能当年的照片不在这个目录，换个目录再试。" % left
        if st.get("stopped"):
            msg += "（已手动停止，找到的部分已保存）"
        self.lbl.setText(msg + "。")

    def _on_err(self, msg):
        self.b_start.setEnabled(True); self.b_stop.setEnabled(False)
        self.pbar.setRange(0, 1); self.pbar.setValue(0)
        QMessageBox.critical(self, "出错", msg[-1500:])

    def reject(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop(); self.worker.wait(5000)
        super().reject()
