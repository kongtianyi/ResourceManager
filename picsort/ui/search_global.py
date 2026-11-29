# -*- coding: utf-8 -*-
"""全局搜索：在统一资源索引里按关键字跨模态搜索（音频转写 + 图片OCR）。

结果按文件返回；定位符随模态显示：音视频=时间戳，图片=区域坐标。
选中图片行时右侧给出缩略图预览。双击/按钮可打开文件或所在文件夹。
"""
import os
import re
import sys
import html
import subprocess
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
                               QLabel, QTableWidget, QTableWidgetItem, QHeaderView,
                               QMessageBox, QAbstractItemView, QApplication, QComboBox,
                               QSplitter, QStyledItemDelegate, QStyleOptionViewItem, QStyle,
                               QCheckBox)
from PySide6.QtGui import (QPixmap, QPainter, QPen, QColor, QTextDocument,
                           QAbstractTextDocumentLayout)
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QStackedWidget, QGridLayout, QSizePolicy
from ..resindex import ResourceIndex, KIND_IMAGE, KIND_AUDIO, KIND_VIDEO, KIND_DOC, SRC_OCR, SRC_ASR
from .widgets import page_layout, primary, EmptyState


def _fmt_time(sec):
    sec = int(float(sec or 0))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%02d:%02d" % (m, s))


_KIND_LABEL = {KIND_AUDIO: "🎧 音频", KIND_VIDEO: "🎬 视频", KIND_IMAGE: "🖼 图片",
               KIND_DOC: "📄 文档"}


def _kind_label(r):
    """视频区分命中来源：语音转写 / 画面文字。"""
    k = r.get('kind')
    if k == KIND_VIDEO and r.get('source') in (SRC_OCR, SRC_ASR):
        return "🎬 视频·" + ("画面" if r.get('source') == SRC_OCR else "语音")
    return _KIND_LABEL.get(k, k or '')


def _video_frame(path, t):
    """取视频 t 秒处的一帧（QImage）；失败返回 None。"""
    try:
        import cv2
        from PySide6.QtGui import QImage
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, float(t)) * 1000.0)
        ok, fr = cap.read()
        cap.release()
        if not ok or fr is None:
            return None
        rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        return QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    except Exception:
        return None


def _mark_html(text, terms):
    """把命中的关键词用高亮 span 包起来；无命中返回 None。"""
    if not text or not terms:
        return None
    pat = "|".join(re.escape(t) for t in sorted(set(terms), key=len, reverse=True) if t)
    if not pat:
        return None
    rx = re.compile(pat, re.IGNORECASE)
    out, last, hit = [], 0, False
    for m in rx.finditer(text):
        hit = True
        out.append(html.escape(text[last:m.start()]))
        out.append('<span style="background:#ffe08a;color:#000;">%s</span>'
                   % html.escape(m.group(0)))
        last = m.end()
    if not hit:
        return None
    out.append(html.escape(text[last:]))
    return "".join(out)


class HighlightDelegate(QStyledItemDelegate):
    """在表格单元格内高亮搜索关键词。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.terms = []

    def paint(self, painter, option, index):
        marked = _mark_html(str(index.data() or ""), self.terms)
        if marked is None:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        doc = QTextDocument()
        doc.setDefaultFont(opt.font)
        doc.setHtml(marked)
        rect = style.subElementRect(QStyle.SE_ItemViewItemText, opt, opt.widget)
        painter.save()
        painter.translate(rect.topLeft())
        painter.setClipRect(rect.translated(-rect.topLeft()))
        ctx = QAbstractTextDocumentLayout.PaintContext()
        doc.documentLayout().draw(painter, ctx)
        painter.restore()


class GlobalSearchTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.index = None
        self.rows = []
        self._build()

    def _build(self):
        v, self.header = page_layout(self, "全局搜索", "")
        self.b_refresh = QPushButton("刷新索引"); self.b_refresh.clicked.connect(self.refresh_index)
        self.b_manage = QPushButton("索引管理"); self.b_manage.clicked.connect(self._manage_index)
        self.header.add_action(self.b_refresh); self.header.add_action(self.b_manage)

        # 搜索条：大输入框 + 筛选
        top = QHBoxLayout(); top.setSpacing(8)
        self.ed = QLineEdit()
        self.ed.setObjectName("searchBox")
        self.ed.setClearButtonEnabled(True)
        self.ed.setPlaceholderText("搜索音频转写、图片文字、文档内容和文件名…（多个词用空格分隔，Ctrl+K 随时回到这里）")
        self.ed.returnPressed.connect(self.search)
        self.cmb_kind = QComboBox()
        self.cmb_kind.addItem("全部类型", None)
        self.cmb_kind.addItem("音频 / 视频", [KIND_AUDIO, KIND_VIDEO])
        self.cmb_kind.addItem("图片", [KIND_IMAGE])
        self.cmb_kind.addItem("文档", [KIND_DOC])
        self.cmb_kind.currentIndexChanged.connect(lambda _=0: self.search())
        self.cmb_limit = QComboBox()
        for n in (100, 400, 1000):
            self.cmb_limit.addItem("最多 %d 条" % n, n)
        self.cmb_limit.setCurrentIndex(1)
        self.chk_group = QCheckBox("按文件聚合")
        self.chk_group.stateChanged.connect(lambda _=0: self.search())
        self.b_search = primary(QPushButton("搜索")); self.b_search.clicked.connect(self.search)
        top.addWidget(self.ed, 1); top.addWidget(self.cmb_kind)
        top.addWidget(self.cmb_limit); top.addWidget(self.chk_group); top.addWidget(self.b_search)
        v.addLayout(top)

        self.lbl = QLabel(""); self.lbl.setObjectName("hint"); self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["文件", "类型", "位置", "命中内容"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setColumnWidth(0, 220)
        self.table.doubleClicked.connect(lambda _=None: self._open_file())
        self.table.currentCellChanged.connect(lambda *a: self._on_select())
        self.hl = HighlightDelegate(self.table)
        self.table.setItemDelegateForColumn(0, self.hl)
        self.table.setItemDelegateForColumn(3, self.hl)
        self.empty = EmptyState("输入关键字开始搜索\n\n"
                                "先在「建立索引」里跑一遍画面文字 / 音频转写 / 文档抽取，内容才能被搜到")
        self.results_stack = QStackedWidget()
        self.results_stack.addWidget(self.empty)
        self.results_stack.addWidget(self.table)
        split.addWidget(self.results_stack)

        # 右侧：预览 + 针对选中项的操作（随选中类型启用/禁用）
        side = QWidget(); sv = QVBoxLayout(side); sv.setContentsMargins(0, 0, 0, 0); sv.setSpacing(8)
        self.preview = QLabel("选中一条结果查看预览")
        self.preview.setObjectName("preview")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumWidth(280)
        self.preview.setWordWrap(True)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        sv.addWidget(self.preview, 1)
        grid = QGridLayout(); grid.setSpacing(6)
        self.b_open = primary(QPushButton("打开文件")); self.b_open.clicked.connect(self._open_file)
        self.b_play = QPushButton("▶ 跳转播放"); self.b_play.clicked.connect(self._play_at)
        self.b_folder = QPushButton("在文件夹中显示"); self.b_folder.clicked.connect(self._open_folder)
        self.b_copy = QPushButton("复制路径"); self.b_copy.clicked.connect(self._copy_path)
        self.b_ts = QPushButton("复制时间戳"); self.b_ts.clicked.connect(self._copy_ts)
        grid.addWidget(self.b_open, 0, 0); grid.addWidget(self.b_play, 0, 1)
        grid.addWidget(self.b_folder, 1, 0); grid.addWidget(self.b_copy, 1, 1)
        grid.addWidget(self.b_ts, 2, 0, 1, 2)
        sv.addLayout(grid)
        split.addWidget(side)
        split.setStretchFactor(0, 3); split.setStretchFactor(1, 1)
        split.setSizes([900, 340])
        v.addWidget(split, 1)
        self._sync_actions(None)

        self.refresh_index()

    def _sync_actions(self, r):
        has = r is not None
        av = has and r.get('kind') in (KIND_AUDIO, KIND_VIDEO) and r.get('t_start') is not None
        for b in (self.b_open, self.b_folder, self.b_copy):
            b.setEnabled(has)
        self.b_play.setEnabled(bool(av)); self.b_ts.setEnabled(bool(av))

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
            self.header.set_subtitle("索引为空：请先到「建立索引」里的画面文字 / 音频转写 / 文档抽取建立索引。")
            return
        s = idx.stats()
        self.header.set_subtitle(
            "已索引 %d 个文件（图片 %d · 视频画面 %d · 音视频语音 %d · 文档 %d），%d 个文本片段 · 引擎 %s"
            % (s['assets'], s['image'], s.get('video_ocr', 0), s.get('asr', s['audio']),
               s.get('doc', 0), s['units'], "FTS5" if s['fts'] else "LIKE"))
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
            self.rows = idx.search(q, kinds=kinds, limit=self.cmb_limit.currentData() or 400)
        except Exception as e:
            QMessageBox.critical(self, "搜索出错", str(e)); return
        if self.chk_group.isChecked():                   # 按文件聚合：每文件一行
            grouped, order = {}, []
            for r in self.rows:
                p = r['path']
                if p not in grouped:
                    grouped[p] = dict(r); grouped[p]['_hits'] = 0; order.append(p)
                grouped[p]['_hits'] += 1
            for p in order:
                g = grouped[p]
                if g['_hits'] > 1:
                    g['text'] = "共 %d 处命中 · %s" % (g['_hits'], (g.get('text') or ''))
            self.rows = [grouped[p] for p in order]
        self.hl.terms = [t for t in q.split() if t]      # 高亮关键词
        self.table.setRowCount(0)
        self.results_stack.setCurrentWidget(self.table if self.rows else self.empty)
        if not self.rows:
            self.empty.setText("没有找到「%s」\n\n换个关键字，或检查类型筛选" % q)
        self._sync_actions(None)
        self.preview.setPixmap(QPixmap()); self.preview.setText("选中一条结果查看预览")
        for r in self.rows:
            row = self.table.rowCount(); self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(r.get('name', '')))
            self.table.setItem(row, 1, QTableWidgetItem(_kind_label(r)))
            self.table.setItem(row, 2, QTableWidgetItem(self._locator(r)))
            self.table.setItem(row, 3, QTableWidgetItem(r.get('text', '')))
        n_files = len({r['path'] for r in self.rows})
        self.lbl.setText("命中 %d 处，分布在 %d 个文件 · 双击打开" % (len(self.rows), n_files)
                         if self.rows else "")

    @staticmethod
    def _locator(r):
        if r.get('name_hit'):
            return "文件名"
        if r.get('kind') == KIND_IMAGE:
            if r.get('x') is not None:
                return "区域(%d,%d)" % (int(r['x']), int(r['y']))
            return "—"
        if r.get('kind') == KIND_DOC:
            return ("第 %d 页" % int(r['t_start'])) if r.get('t_start') else "—"
        if r.get('t_start') is None:
            return "—"
        return "%s–%s" % (_fmt_time(r.get('t_start')), _fmt_time(r.get('t_end')))

    # ---------- 选中/预览/打开 ----------
    def _sel(self):
        r = self.table.currentRow()
        return self.rows[r] if 0 <= r < len(self.rows) else None

    def _on_select(self):
        r = self._sel()
        self._sync_actions(r)
        if not r:
            return
        is_vframe = (r.get('kind') == KIND_VIDEO and r.get('source') == SRC_OCR
                     and r.get('t_start') is not None)
        if (r.get('kind') == KIND_IMAGE or is_vframe) and os.path.exists(r['path']):
            if is_vframe:                                  # 视频画面命中：取命中时刻那一帧
                qimg = _video_frame(r['path'], (float(r['t_start']) + float(r.get('t_end') or r['t_start'])) / 2)
                pix = QPixmap.fromImage(qimg) if qimg is not None else QPixmap()
            else:
                pix = QPixmap(r['path'])
            if not pix.isNull():
                scaled = pix.scaled(self.preview.width(), self.preview.height(),
                                    Qt.KeepAspectRatio, Qt.SmoothTransformation)
                if r.get('x') is not None and pix.width() > 0 and pix.height() > 0:
                    # 在预览图上框出 OCR 命中区域
                    sx = scaled.width() / pix.width()
                    sy = scaled.height() / pix.height()
                    p = QPainter(scaled)
                    p.setPen(QPen(QColor(230, 57, 70), 2))
                    p.drawRect(int(r['x'] * sx), int(r['y'] * sy),
                               max(3, int((r.get('w') or 0) * sx)),
                               max(3, int((r.get('h') or 0) * sy)))
                    p.end()
                self.preview.setPixmap(scaled)
                return
        lines = ["%s　%s" % (_kind_label(r), os.path.basename(r['path']))]
        if r.get('kind') == KIND_DOC:
            if r.get('t_start'):
                lines.append("第 %d 页" % int(r['t_start']))
        elif r.get('t_start') is not None:
            lines.append("时间 %s – %s" % (_fmt_time(r.get('t_start')), _fmt_time(r.get('t_end'))))
        txt = (r.get('text') or '').strip()
        if txt:
            lines.append("")
            lines.append(txt if len(txt) <= 600 else txt[:600] + "…")
        self.preview.setPixmap(QPixmap())
        self.preview.setText("\n".join(lines))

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

    def _copy_ts(self):
        r = self._sel()
        if not r:
            return
        if r.get('t_start') is None or r.get('kind') not in (KIND_AUDIO, KIND_VIDEO):
            self.lbl.setText("该行不是音视频命中，没有时间戳。"); return
        ts = _fmt_time(r['t_start'])
        QApplication.clipboard().setText(ts)
        self.lbl.setText("已复制时间戳 %s（在播放器里跳转到该时刻即可听到命中内容）。" % ts)

    # ---------- 跳转播放 ----------
    @staticmethod
    def _find_player():
        """探测本机播放器：优先 VLC（支持 --start-time），其次 PotPlayer。"""
        import shutil as _sh
        p = _sh.which('vlc') or _sh.which('vlc.exe')
        if p:
            return p
        cands = [r'C:\Program Files\VideoLAN\VLC\vlc.exe',
                 r'C:\Program Files (x86)\VideoLAN\VLC\vlc.exe',
                 os.path.expandvars(r'%LOCALAPPDATA%\Programs\VideoLAN\VLC\vlc.exe'),
                 r'C:\Program Files\DAUM\PotPlayer\PotPlayerMini64.exe',
                 r'C:\Program Files (x86)\DAUM\PotPlayer\PotPlayerMini.exe']
        for c in cands:
            if os.path.exists(c):
                return c
        return None

    def _play_at(self):
        r = self._sel()
        if not r:
            return
        if r.get('t_start') is None or r.get('kind') not in (KIND_AUDIO, KIND_VIDEO):
            self._open_file(); return                     # 非音视频命中：普通打开
        if not os.path.exists(r['path']):
            QMessageBox.warning(self, "文件不存在", r['path']); return
        t = int(float(r['t_start']))
        player = self._find_player()
        if not player:
            QMessageBox.information(
                self, "未找到播放器",
                "没有检测到 VLC/PotPlayer。已复制时间戳 %s，可手动打开文件后跳转。" % _fmt_time(t))
            QApplication.clipboard().setText(_fmt_time(t))
            self._open_file(); return
        name = os.path.basename(player).lower()
        try:
            if 'vlc' in name:
                subprocess.Popen([player, '--start-time=%d' % t, r['path']])
            elif 'potplayer' in name:
                hh = "%d:%02d:%02d" % (t // 3600, (t % 3600) // 60, t % 60)
                subprocess.Popen([player, r['path'], '/seek=%s' % hh])
            else:
                subprocess.Popen([player, r['path']])
            self.lbl.setText("已用 %s 打开并跳转到 %s。" % (os.path.basename(player), _fmt_time(t)))
        except Exception as e:
            QMessageBox.warning(self, "启动播放器失败", str(e))

    # ---------- 索引管理 ----------
    def _manage_index(self):
        idx = self._ensure_index()
        if not idx:
            QMessageBox.information(self, "无索引", "还没有索引数据。"); return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            missing = idx.missing_paths()
            failed = idx.failed_paths()
        finally:
            QApplication.restoreOverrideCursor()
        box = QMessageBox(self)
        box.setWindowTitle("索引管理")
        box.setText("失效路径（源文件已不存在）：%d 个\n失败/无内容记录：%d 个"
                    % (len(missing), len(failed)))
        b_purge = box.addButton("清理失效路径", QMessageBox.ActionRole) if missing else None
        b_retry = box.addButton("清除失败记录(下次重试)", QMessageBox.ActionRole) if failed else None
        box.addButton("关闭", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if b_purge and clicked is b_purge:
            n = idx.purge_paths(missing)
            self.refresh_index()
            self.lbl.setText("已清理 %d 条失效索引。" % n)
        elif b_retry and clicked is b_retry:
            n = idx.reset_failed()
            self.refresh_index()
            self.lbl.setText("已清除 %d 条失败记录，下次运行 OCR/转写/文档抽取会重新处理。" % n)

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
