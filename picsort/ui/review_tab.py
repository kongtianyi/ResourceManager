# -*- coding: utf-8 -*-
"""抽查纠错页签：翻看已整理结果的缩略图，发现分错的就地更正——
移动文件到正确分类、回写台账，可选把人脸并入人物库（闭环学习）。"""
import os
import csv
import shutil
import datetime
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QLineEdit, QComboBox, QCheckBox, QFileDialog, QScrollArea,
                               QGridLayout, QFrame, QMessageBox, QApplication)
from PySide6.QtGui import QPixmap, QImage, QImageReader
from PySide6.QtCore import Qt, QSize, QThread, Signal
from ..ledger import Ledger
from ..models import (CAT_SELF, CAT_GROUP, CAT_PERSON, CAT_OTHERS, CAT_SCENERY,
                      CAT_CHAT, CAT_SCREENSHOT, CAT_MEME, CAT_OTHER, VIDEO_EXT)
from .. import organizer
from .widgets import page_layout, primary, FlowLayout, clear_layout

PAGE_SIZE = 24
_ALL_CATS = [CAT_SELF, CAT_GROUP, CAT_PERSON, CAT_OTHERS, CAT_SCENERY,
             CAT_CHAT, CAT_SCREENSHOT, CAT_MEME, CAT_OTHER]
_NEED_PERSON = (CAT_PERSON, CAT_GROUP)


def _thumb_qimage(path, size=150):
    """快速缩略图（QImage，可跨线程传递）。QImageReader 解不了时用 PIL 兜底（HEIC 等）。"""
    try:
        rd = QImageReader(path)
        rd.setAutoTransform(True)
        s = rd.size()
        if s.isValid() and s.width() > 0 and s.height() > 0:
            k = min(size / s.width(), size / s.height(), 1.0)
            rd.setScaledSize(QSize(max(1, int(s.width() * k)), max(1, int(s.height() * k))))
        img = rd.read()
        if not img.isNull():
            return img
    except Exception:
        pass
    try:                                    # PIL 兜底（HEIC / 伪扩展名）
        from ..decoder import open_image
        im = open_image(path).convert('RGB')
        im.thumbnail((size, size))
        import numpy as np
        arr = np.ascontiguousarray(np.asarray(im))
        h, w = arr.shape[:2]
        return QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    except Exception:
        return QImage()


class ThumbLoader(QThread):
    """后台线程逐张解码缩略图，避免翻页卡顿。"""
    sig_thumb = Signal(int, int, QImage)    # (generation, card_index, image)

    def __init__(self, gen, jobs):
        super().__init__()
        self.gen = gen
        self.jobs = jobs                    # [(card_index, path)]
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        for i, path in self.jobs:
            if self._stop:
                break
            self.sig_thumb.emit(self.gen, i, _thumb_qimage(path))


class ReviewTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.ledger = None
        self.page = 0
        self.total = 0
        self.cards = []            # [(row, QCheckBox)]
        self.thumb_labels = []     # 与 cards 对齐的 QLabel
        self.loader = None
        self._gen = 0              # 翻页代数：丢弃过期缩略图信号
        self._last_batch = []      # 撤销用：[(hash, old_cat, old_person, old_dst, new_dst)]
        self.fe = None
        self._build()

    # ---------- UI ----------
    def _build(self):
        v, self.header = page_layout(
            self, "抽查纠错",
            "翻看整理结果，勾选分错的照片后批量更正：会移动文件、回写台账，明细记在输出目录 corrections.csv。")

        top = QHBoxLayout(); top.setSpacing(8)
        top.addWidget(QLabel("输出目录"))
        self.ed_out = QLineEdit(self.state.cfg.output or "")
        top.addWidget(self.ed_out, 1)
        b_br = QPushButton("浏览…"); b_br.clicked.connect(self._browse); top.addWidget(b_br)
        b_load = primary(QPushButton("载入台账")); b_load.clicked.connect(self.reload); top.addWidget(b_load)
        v.addLayout(top)

        fl = QHBoxLayout(); fl.setSpacing(8)
        fl.addWidget(QLabel("筛选"))
        self.cmb_filter = QComboBox(); self.cmb_filter.setMinimumWidth(240)
        self.cmb_filter.currentIndexChanged.connect(lambda _=0: self._goto(0))
        fl.addWidget(self.cmb_filter)
        fl.addStretch(1)
        self.b_prev = QPushButton("‹ 上一页"); self.b_prev.clicked.connect(lambda: self._goto(self.page - 1))
        self.b_next = QPushButton("下一页 ›"); self.b_next.clicked.connect(lambda: self._goto(self.page + 1))
        self.lbl_page = QLabel(""); self.lbl_page.setObjectName("hint")
        fl.addWidget(self.lbl_page); fl.addWidget(self.b_prev); fl.addWidget(self.b_next)
        v.addLayout(fl)

        self.lbl_tip = QLabel("载入台账后在这里浏览缩略图；点卡片或勾选框选中分错的照片。")
        self.lbl_tip.setObjectName("hint"); self.lbl_tip.setWordWrap(True)
        v.addWidget(self.lbl_tip)

        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.holder = QWidget(); self.holder.setObjectName("thumbHolder")
        self.grid = FlowLayout(self.holder, spacing=10)
        self.scroll.setWidget(self.holder)
        v.addWidget(self.scroll, 1)

        # 底部批量操作条
        barf = QFrame(); barf.setObjectName("actionBar")
        bot = QHBoxLayout(barf); bot.setContentsMargins(12, 8, 12, 8); bot.setSpacing(8)
        b_all = QPushButton("全选本页"); b_all.clicked.connect(self._check_all); bot.addWidget(b_all)
        self.lbl_sel = QLabel("已选 0"); self.lbl_sel.setObjectName("hint"); bot.addWidget(self.lbl_sel)
        bot.addSpacing(12)
        bot.addWidget(QLabel("更正为"))
        self.cmb_cat = QComboBox(); self.cmb_cat.addItems(_ALL_CATS)
        self.cmb_cat.currentIndexChanged.connect(self._on_cat_change)
        bot.addWidget(self.cmb_cat)
        self.ed_person = QLineEdit(); self.ed_person.setPlaceholderText("人物姓名（合照填 甲&乙）")
        self.ed_person.setMaximumWidth(200); self.ed_person.setMinimumWidth(120); self.ed_person.setEnabled(False)
        bot.addWidget(self.ed_person)
        self.chk_learn = QCheckBox("学习人脸")
        self.chk_learn.setToolTip("把这张照片里的人脸加入该人物的样例（仅单脸图）")
        self.chk_learn.setEnabled(False)
        bot.addWidget(self.chk_learn)
        bot.addStretch(1)
        self.b_undo = QPushButton("↩ 撤销上次"); self.b_undo.clicked.connect(self.undo)
        self.b_undo.setEnabled(False)
        bot.addWidget(self.b_undo)
        self.b_apply = primary(QPushButton("✔ 应用更正")); self.b_apply.clicked.connect(self.apply)
        bot.addWidget(self.b_apply)
        v.addWidget(barf)

    def _update_sel(self, *a):
        n = sum(1 for _r, chk in self.cards if chk.isChecked())
        self.lbl_sel.setText("已选 %d" % n)
        for (_r, chk) in self.cards:
            f = chk.parentWidget()
            on = chk.isChecked()
            if f is not None and f.property("checked") != on:
                f.setProperty("checked", on)
                f.style().unpolish(f); f.style().polish(f)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if d:
            self.ed_out.setText(d)

    def _on_cat_change(self, _=0):
        cat = self.cmb_cat.currentText()
        self.ed_person.setEnabled(cat in _NEED_PERSON)
        self.chk_learn.setEnabled(cat in (CAT_PERSON, CAT_SELF))
        if cat not in (CAT_PERSON, CAT_SELF):
            self.chk_learn.setChecked(False)

    # ---------- 数据 ----------
    def _ledger_path(self):
        out = self.ed_out.text().strip()
        return os.path.join(out, '.picsort_ledger.db') if out else ""

    def reload(self):
        lp = self._ledger_path()
        if not lp or not os.path.exists(lp):
            QMessageBox.information(self, "没有台账",
                                    "该目录下没有 .picsort_ledger.db。请先跑一次整理任务。")
            return
        if self.ledger:
            self.ledger.close()
        self.ledger = Ledger(lp)
        cur = self.cmb_filter.currentData()
        self.cmb_filter.blockSignals(True)
        self.cmb_filter.clear()
        self.cmb_filter.addItem("全部", (None, None))
        for cat, person, cnt in self.ledger.categories():
            label = ("%s/%s" % (cat, person) if person else cat) + "  (%d)" % cnt
            self.cmb_filter.addItem(label, (cat, person or None))
        if cur is not None:
            for i in range(self.cmb_filter.count()):
                if self.cmb_filter.itemData(i) == cur:
                    self.cmb_filter.setCurrentIndex(i); break
        self.cmb_filter.blockSignals(False)
        self._goto(0)

    def _goto(self, page):
        if not self.ledger:
            return
        cat, person = self.cmb_filter.currentData() or (None, None)
        self.total = self.ledger.count_rows(cat, person)
        pages = max(1, (self.total + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = max(0, min(page, pages - 1))
        rows = self.ledger.rows(cat, person, limit=PAGE_SIZE, offset=self.page * PAGE_SIZE)
        self.lbl_page.setText("%d/%d 页 · 共 %d 项" % (self.page + 1, pages, self.total))
        self.b_prev.setEnabled(self.page > 0)
        self.b_next.setEnabled(self.page < pages - 1)
        self._fill(rows)

    def _fill(self, rows):
        if self.loader is not None:
            self.loader.stop()
        self._gen += 1
        clear_layout(self.grid)
        self.cards = []
        self.thumb_labels = []
        self.lbl_sel.setText("已选 0")
        jobs = []
        for i, row in enumerate(rows):
            # row: hash,src,size,mtime,category,person,year,dst,status,processed_at
            dst = row[7] or ""
            frame = QFrame(); frame.setObjectName("thumbCard"); frame.setFixedWidth(176)
            cv = QVBoxLayout(frame); cv.setContentsMargins(6, 6, 6, 6); cv.setSpacing(4)
            thumb = QLabel("加载中…"); thumb.setAlignment(Qt.AlignCenter)
            thumb.setFixedSize(162, 150)
            thumb.setObjectName("thumbCaption")
            thumb.setToolTip(dst)
            cv.addWidget(thumb)
            cur = row[4] + (("/" + row[5]) if row[5] else "")
            lab = QLabel("%s\n%s · %s" % (os.path.basename(dst)[:28], cur, row[6] or ""))
            lab.setObjectName("thumbCaption")
            cv.addWidget(lab)
            chk = QCheckBox("选中")
            chk.toggled.connect(self._update_sel)
            cv.addWidget(chk, alignment=Qt.AlignCenter)
            thumb.mousePressEvent = (lambda _e, c=chk: c.toggle())   # 点缩略图即可勾选
            self.grid.addWidget(frame)
            self.cards.append((row, chk))
            self.thumb_labels.append(thumb)
            if dst and os.path.exists(dst):
                jobs.append((i, dst))
            else:
                thumb.setText("（文件缺失）")
        if jobs:                                     # 缩略图异步解码，不卡翻页
            self.loader = ThumbLoader(self._gen, jobs)
            self.loader.sig_thumb.connect(self._on_thumb)
            self.loader.start()

    def _on_thumb(self, gen, i, qimg):
        if gen != self._gen or i >= len(self.thumb_labels):
            return                                   # 已翻页，丢弃过期结果
        lab = self.thumb_labels[i]
        if qimg.isNull():
            lab.setText("（无法预览）")
        else:
            lab.setPixmap(QPixmap.fromImage(qimg))

    def _check_all(self):
        val = not all(c.isChecked() for _r, c in self.cards) if self.cards else False
        for _r, c in self.cards:
            c.setChecked(val)

    # ---------- 更正 ----------
    def _learn_face(self, img_path, person):
        """把该图中的人脸并入人物库（仅当恰好检测到一张脸时，避免学错）。"""
        try:
            if self.fe is None:
                from ..face_engine import FaceEngine
                self.fe = FaceEngine(self.state.cfg.device)
                self.fe.load()
            from ..decoder import open_image
            from ..cluster import crop_from
            from ..gallery import Gallery
            faces, rgb = self.fe.detect_for_preview(open_image(img_path))
            if len(faces) != 1:
                return "skip(faces=%d)" % len(faces)
            bbox, emb, _score = faces[0]
            g = Gallery(self.state.gallery_root)
            g.add_face(person, emb, rgb=crop_from(rgb, bbox), do_save=True,
                       src_path=img_path)
            return "learned"
        except Exception as e:
            return "error:%s" % str(e)[:60]

    def apply(self):
        if not self.ledger:
            return
        picked = [(r, c) for r, c in self.cards if c.isChecked()]
        if not picked:
            QMessageBox.information(self, "没有勾选", "先勾选要更正的照片。"); return
        cat = self.cmb_cat.currentText()
        person = self.ed_person.text().strip() if cat in _NEED_PERSON else \
                 (self.ed_person.text().strip() if cat == CAT_SELF else "")
        if cat in _NEED_PERSON and not person:
            QMessageBox.warning(self, "缺少姓名", "更正为「%s」需要填写人物姓名。" % cat); return
        if QMessageBox.question(self, "确认更正",
                                "把 %d 个文件更正为「%s%s」？会移动文件并回写台账。"
                                % (len(picked), cat, ("/" + person) if person else "")) != QMessageBox.Yes:
            return
        out = self.ed_out.text().strip()
        learn = self.chk_learn.isChecked() and cat in (CAT_PERSON, CAT_SELF) and person
        ok = miss = 0
        batch = []
        log_path = os.path.join(out, "corrections.csv")
        new_log = not os.path.exists(log_path)
        with open(log_path, 'a', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            if new_log:
                w.writerow(["时间", "原分类", "原人物", "新分类", "新人物", "原路径", "新路径", "人脸学习"])
            for row, _c in picked:
                h, old_dst, year = row[0], row[7] or "", row[6] or ""
                if not old_dst or not os.path.exists(old_dst):
                    miss += 1
                    continue
                is_video = os.path.splitext(old_dst)[1].lower() in VIDEO_EXT
                d = organizer.dest_dir(out, cat, person, year,
                                       self.state.cfg.year_split, is_video=is_video)
                os.makedirs(d, exist_ok=True)
                name = os.path.basename(old_dst)
                new_dst = os.path.join(d, name)
                if os.path.abspath(new_dst) == os.path.abspath(old_dst):
                    continue
                if os.path.exists(new_dst):
                    b, e = os.path.splitext(name); i = 1
                    while os.path.exists(os.path.join(d, "%s_%d%s" % (b, i, e))):
                        i += 1
                    new_dst = os.path.join(d, "%s_%d%s" % (b, i, e))
                try:
                    shutil.move(old_dst, new_dst)
                except Exception:
                    miss += 1
                    continue
                self.ledger.update_class(h, cat, person, new_dst)
                batch.append((h, row[4], row[5], old_dst, new_dst))
                note = self._learn_face(new_dst, person) if (learn and not is_video) else ""
                w.writerow([datetime.datetime.now().isoformat(timespec='seconds'),
                            row[4], row[5], cat, person, old_dst, new_dst, note])
                ok += 1
        self._last_batch = batch
        self.b_undo.setEnabled(bool(batch))
        self.reload()
        QMessageBox.information(self, "更正完成",
                                "已更正 %d 个%s。明细见 corrections.csv，可点「↩ 撤销上次更正」回滚。"
                                % (ok, ("，跳过 %d 个（文件缺失/失败）" % miss) if miss else ""))

    def undo(self):
        """回滚最近一批更正：文件移回原位、台账恢复原分类。"""
        if not self._last_batch or not self.ledger:
            return
        if QMessageBox.question(self, "撤销",
                                "把上次更正的 %d 个文件移回原位并恢复台账？"
                                % len(self._last_batch)) != QMessageBox.Yes:
            return
        ok = miss = 0
        for h, old_cat, old_person, old_dst, new_dst in self._last_batch:
            if not os.path.exists(new_dst):
                miss += 1
                continue
            try:
                os.makedirs(os.path.dirname(old_dst), exist_ok=True)
                tgt = old_dst
                if os.path.exists(tgt):
                    b, e = os.path.splitext(tgt); i = 1
                    while os.path.exists("%s_%d%s" % (b, i, e)):
                        i += 1
                    tgt = "%s_%d%s" % (b, i, e)
                shutil.move(new_dst, tgt)
                self.ledger.update_class(h, old_cat, old_person, tgt)
                ok += 1
            except Exception:
                miss += 1
        self._last_batch = []
        self.b_undo.setEnabled(False)
        self.reload()
        QMessageBox.information(self, "已撤销",
                                "已回滚 %d 个%s。" % (ok, ("，失败 %d 个" % miss) if miss else ""))
