# -*- coding: utf-8 -*-
"""内置图片查看器：自适应窗口缩放、EXIF 方向、HEIC 兜底；带「用系统查看器打开」「打开文件位置」。"""
import os

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QPixmap, QImage, QImageReader
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy)

from .widgets import open_path, reveal_path, primary


def load_qimage(path):
    """读图为 QImage：优先 Qt（支持 EXIF 自动旋转），失败用 PIL 兜底（HEIC / 伪扩展名）。"""
    try:
        rd = QImageReader(path)
        rd.setAutoTransform(True)
        img = rd.read()
        if not img.isNull():
            return img
    except Exception:
        pass
    try:
        import numpy as np
        from ..decoder import open_image
        im = open_image(path).convert("RGB")
        arr = np.ascontiguousarray(np.asarray(im))
        h, w = arr.shape[:2]
        return QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    except Exception:
        return QImage()


class ImageViewer(QDialog):
    """path：要显示的图片；note：顶部附加说明（如"这是样例裁剪，未找到原图"）；
    actions_enabled=False 时禁用打开/定位按钮。"""

    def __init__(self, path, parent=None, title=None, note="", actions_enabled=True):
        super().__init__(parent)
        self.path = path
        self.setWindowTitle(title or os.path.basename(path))
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(8)

        self.img = load_qimage(path)
        info = QLabel()
        info.setObjectName("hint")
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dims = ("%d × %d　·　" % (self.img.width(), self.img.height())) if not self.img.isNull() else ""
        info.setText((note + "\n" if note else "") + dims + path)
        v.addWidget(info)

        self.lbl = QLabel()
        self.lbl.setAlignment(Qt.AlignCenter)
        self.lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.lbl.setMinimumSize(320, 240)
        self.lbl.setObjectName("viewerCanvas")
        if self.img.isNull():
            self.lbl.setText("无法显示该图片（可能已被移动或格式不支持）")
        v.addWidget(self.lbl, 1)

        bar = QHBoxLayout(); bar.setSpacing(8)
        self.b_sys = primary(QPushButton("用系统查看器打开"))
        self.b_sys.clicked.connect(lambda: open_path(self.path))
        self.b_loc = QPushButton("打开文件位置")
        self.b_loc.clicked.connect(lambda: reveal_path(self.path))
        exists = os.path.exists(path)
        for b in (self.b_sys, self.b_loc):
            b.setEnabled(actions_enabled and exists)
        bar.addWidget(self.b_sys); bar.addWidget(self.b_loc); bar.addStretch(1)
        b_close = QPushButton("关闭"); b_close.clicked.connect(self.accept)
        self.b_loc.setAutoDefault(False); b_close.setAutoDefault(False)
        bar.addWidget(b_close)
        v.addLayout(bar)

        # 初始大小：按图片比例，最多占屏幕 80%
        scr = self.screen().availableGeometry() if self.screen() else None
        mw, mh = (int(scr.width() * 0.8), int(scr.height() * 0.8)) if scr else (1100, 800)
        if not self.img.isNull():
            s = min(mw / max(1, self.img.width()), (mh - 120) / max(1, self.img.height()), 1.0)
            self.resize(max(520, int(self.img.width() * s) + 32), max(420, int(self.img.height() * s) + 120))
        else:
            self.resize(560, 420)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self.img.isNull():
            if getattr(self, "_pix", None) is None:
                self._pix = QPixmap.fromImage(self.img)
            self.lbl.setPixmap(self._pix.scaled(self.lbl.size(), Qt.KeepAspectRatio,
                                                Qt.SmoothTransformation))
