# -*- coding: utf-8 -*-
"""共用 UI 组件：页头、目录列表卡片、任务面板（进度+日志）、流式布局、小工具函数。

各页签此前各自复制了一份"目录列表 / 开始停止 / 进度条 / 日志"代码，这里统一成组件，
保证视觉一致，也让后续改样式只需改一处。
"""
import os
import sys
import subprocess
from PySide6.QtCore import Qt, QRect, QSize, QPoint, Signal
from PySide6.QtWidgets import (QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QListWidget, QProgressBar, QPlainTextEdit, QFileDialog,
                               QLayout, QSizePolicy, QToolButton, QScrollArea)


# ---------------------------------------------------------------- 小工具
def fmt_eta(sec):
    sec = int(sec)
    if sec >= 3600:
        return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)
    return "%02d:%02d" % (sec // 60, sec % 60)


def short_path(p, n=44):
    p = p or ""
    return p if len(p) <= n else "…" + p[-n:]


def open_path(path):
    """用系统默认程序打开文件/目录。"""
    if not path or not os.path.exists(path):
        return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return True
    except Exception:
        return False


def reveal_path(path):
    """在文件管理器中定位文件。"""
    if not path:
        return
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            open_path(os.path.dirname(path))
    except Exception:
        pass


def primary(btn):
    """把按钮标记为主操作（主题里蓝底白字）。"""
    btn.setProperty("variant", "primary")
    return btn


def danger(btn):
    btn.setProperty("variant", "danger")
    return btn


def card(title=None, hint=None):
    """返回 (frame, body_layout)：白底圆角卡片，可带标题与灰色说明。"""
    f = QFrame()
    f.setObjectName("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(16, 14, 16, 14)
    v.setSpacing(10)
    if title:
        t = QLabel(title)
        t.setObjectName("cardTitle")
        v.addWidget(t)
    if hint:
        h = QLabel(hint)
        h.setObjectName("hint")
        h.setWordWrap(True)
        v.addWidget(h)
    return f, v


def scroll_wrap(widget):
    """把内容放进无边框滚动区（窗口变矮时设置区可滚动而不是被压扁）。"""
    sa = QScrollArea()
    sa.setObjectName("plainScroll")
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setWidget(widget)
    return sa


def two_pane(left, right, left_width=460):
    """左设置 / 右运行 的可拖拽分栏。左侧放进滚动区，窗口矮时可滚动。"""
    from PySide6.QtWidgets import QSplitter
    sp = QSplitter(Qt.Horizontal)
    sp.setObjectName("twoPane")
    sp.setChildrenCollapsible(False)
    sl = scroll_wrap(left)
    sl.setMinimumWidth(360)
    sp.addWidget(sl)
    sp.addWidget(right)
    right.setMinimumWidth(360)
    sp.setStretchFactor(0, 0); sp.setStretchFactor(1, 1)
    sp.setSizes([left_width, 10000])
    return sp


# ---------------------------------------------------------------- 页头
class PageHeader(QWidget):
    """页面标题 + 一行说明 + 右侧操作按钮。所有页面统一顶部样式。"""

    def __init__(self, title, subtitle="", parent=None):
        super().__init__(parent)
        self.setObjectName("pageHeader")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 4)
        h.setSpacing(8)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("pageTitle")
        self.lbl_sub = QLabel(subtitle)
        self.lbl_sub.setObjectName("pageSubtitle")
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setVisible(bool(subtitle))
        col.addWidget(self.lbl_title)
        col.addWidget(self.lbl_sub)
        h.addLayout(col, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        h.addLayout(self.actions)

    def set_subtitle(self, text):
        self.lbl_sub.setText(text)
        self.lbl_sub.setVisible(bool(text))

    def add_action(self, w):
        self.actions.addWidget(w, 0, Qt.AlignVCenter)
        return w


def page_layout(widget, title, subtitle=""):
    """给页面套统一外边距并放置页头，返回 (root_layout, header)。"""
    root = QVBoxLayout(widget)
    root.setContentsMargins(24, 18, 24, 18)
    root.setSpacing(12)
    hdr = PageHeader(title, subtitle)
    root.addWidget(hdr)
    return root, hdr


# ---------------------------------------------------------------- 目录列表
class _DropList(QListWidget):
    """支持把文件夹从资源管理器拖进来。"""
    sig_dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.ExtendedSelection)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            dirs = [u.toLocalFile() for u in e.mimeData().urls()]
            dirs = [d for d in dirs if d and os.path.isdir(d)]
            if dirs:
                self.sig_dropped.emit(dirs)
            e.acceptProposedAction()
        else:
            super().dropEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 0:                      # 空状态提示
            from PySide6.QtGui import QPainter, QColor
            p = QPainter(self.viewport())
            p.setPen(QColor("#9aa0ae"))
            p.drawText(self.viewport().rect(), Qt.AlignCenter,
                       "点击「添加目录」或把文件夹拖到这里")
            p.end()


class DirListBox(QFrame):
    """目录列表卡片：去重、拖放、添加/移除。`changed` 在列表变化后发出。"""
    changed = Signal()

    def __init__(self, title="扫描目录", hint="递归扫描，可添加多个", max_height=150, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        head = QHBoxLayout()
        t = QLabel(title); t.setObjectName("cardTitle")
        head.addWidget(t)
        if hint:
            hl = QLabel(hint); hl.setObjectName("hint")
            head.addWidget(hl)
        head.addStretch(1)
        self.b_add = QPushButton("＋ 添加目录"); self.b_add.clicked.connect(self.add_dialog)
        self.b_del = QPushButton("移除"); self.b_del.clicked.connect(self.remove_selected)
        self.b_del.setEnabled(False)
        head.addWidget(self.b_add); head.addWidget(self.b_del)
        v.addLayout(head)
        self.lst = _DropList()
        self.lst.setMinimumHeight(72)
        if max_height:
            self.lst.setMaximumHeight(max_height)
        self.lst.sig_dropped.connect(self.add_dirs)
        self.lst.itemSelectionChanged.connect(
            lambda: self.b_del.setEnabled(bool(self.lst.selectedItems())))
        v.addWidget(self.lst)

    # ---- API ----
    def dirs(self):
        return [self.lst.item(i).text() for i in range(self.lst.count())]

    def set_dirs(self, dirs):
        self.lst.clear()
        self.add_dirs(dirs or [], emit=False)

    def add_dirs(self, dirs, emit=True):
        have = set(os.path.normcase(os.path.normpath(d)) for d in self.dirs())
        added = False
        for d in dirs:
            k = os.path.normcase(os.path.normpath(d))
            if d and k not in have:
                self.lst.addItem(d); have.add(k); added = True
        if added and emit:
            self.changed.emit()
        self.lst.viewport().update()

    def add_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if d:
            self.add_dirs([d])

    def remove_selected(self):
        items = self.lst.selectedItems()
        for it in items:
            self.lst.takeItem(self.lst.row(it))
        if items:
            self.changed.emit()
        self.lst.viewport().update()


# ---------------------------------------------------------------- 任务面板
class TaskPanel(QFrame):
    """统一的"运行"卡片：主按钮 / 停止 / 阶段 / 进度条 / 统计行 / 可折叠日志。

    外部直接使用 b_start / b_stop / lbl_phase / pbar / lbl_stat / log 这些属性，
    与旧页签的字段名保持一致，迁移时业务逻辑无需改动。
    """

    def __init__(self, start_text="▶ 开始", stop_text="■ 停止", extra_buttons=(), parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        bar = QHBoxLayout(); bar.setSpacing(8)
        self.b_start = primary(QPushButton(start_text))
        self.b_start.setMinimumHeight(34)
        bar.addWidget(self.b_start)
        for b in extra_buttons:
            bar.addWidget(b)
        self.b_stop = QPushButton(stop_text); self.b_stop.setEnabled(False)
        bar.addWidget(self.b_stop)
        bar.addStretch(1)
        self.lbl_phase = QLabel("就绪"); self.lbl_phase.setObjectName("phase")
        bar.addWidget(self.lbl_phase)
        v.addLayout(bar)

        self.pbar = QProgressBar(); self.pbar.setTextVisible(False); self.pbar.setFixedHeight(8)
        v.addWidget(self.pbar)
        self.lbl_stat = QLabel(""); self.lbl_stat.setObjectName("hint"); self.lbl_stat.setWordWrap(True)
        v.addWidget(self.lbl_stat)

        self.extra = QVBoxLayout(); self.extra.setSpacing(6)   # 页面可塞额外信息（如分类计数）
        v.addLayout(self.extra)

        lh = QHBoxLayout()
        self.b_log = QToolButton(); self.b_log.setObjectName("disclosure")
        self.b_log.setText("▾ 运行日志"); self.b_log.setCheckable(True); self.b_log.setChecked(True)
        self.b_log.toggled.connect(self._toggle_log)
        lh.addWidget(self.b_log); lh.addStretch(1)
        b_clear = QToolButton(); b_clear.setObjectName("link"); b_clear.setText("清空")
        b_clear.clicked.connect(lambda: self.log.clear())
        lh.addWidget(b_clear)
        v.addLayout(lh)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(5000)
        self.log.setObjectName("log")
        self.log.setPlaceholderText("任务开始后，这里显示实时日志。")
        v.addWidget(self.log, 1)

    def _toggle_log(self, on):
        self.log.setVisible(on)
        self.b_log.setText(("▾" if on else "▸") + " 运行日志")

    def append(self, level, msg):
        self.log.appendPlainText("[%s] %s" % (level, msg))

    def set_running(self, running):
        self.b_start.setEnabled(not running)
        self.b_stop.setEnabled(running)

    def finish_bar(self, ok=True):
        if not ok:
            self.pbar.setRange(0, 1); self.pbar.setValue(0)
        elif self.pbar.maximum() == 0:
            self.pbar.setRange(0, 1); self.pbar.setValue(1)
        else:
            self.pbar.setValue(self.pbar.maximum())


# ---------------------------------------------------------------- 流式布局
class FlowLayout(QLayout):
    """按可用宽度自动换行的布局（缩略图卡片墙用；替代固定 4 列网格）。"""

    def __init__(self, parent=None, spacing=10):
        super().__init__(parent)
        self._items = []
        self._sp = spacing
        self.setContentsMargins(4, 4, 4, 4)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do(self, rect, test):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = r.x(), r.y(), 0
        for it in self._items:
            hint = it.sizeHint()
            nx = x + hint.width() + self._sp
            if nx - self._sp > r.right() and line_h > 0:
                x = r.x(); y += line_h + self._sp
                nx = x + hint.width() + self._sp; line_h = 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x = nx
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


def clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget() if it else None
        if w:
            w.deleteLater()


class EmptyState(QLabel):
    """居中灰字空状态。"""

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setObjectName("emptyState")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
