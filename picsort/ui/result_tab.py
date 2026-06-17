# -*- coding: utf-8 -*-
"""结果页签：摘要 + 打开产物。"""
import os, sys, subprocess
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit)


def _open(path):
    if not path or not os.path.exists(path):
        return
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


class ResultTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        v = QVBoxLayout(self)
        v.addWidget(QLabel("结果摘要"))
        self.txt = QPlainTextEdit(); self.txt.setReadOnly(True)
        v.addWidget(self.txt, 1)
        h = QHBoxLayout()
        b1 = QPushButton("打开输出目录"); b1.clicked.connect(lambda: _open(self.state.cfg.output))
        b2 = QPushButton("打开 report.csv"); b2.clicked.connect(lambda: _open(os.path.join(self.state.cfg.output, "report.csv")))
        b3 = QPushButton("打开 unreadable.txt"); b3.clicked.connect(lambda: _open(os.path.join(self.state.cfg.output, "unreadable.txt")))
        h.addWidget(b1); h.addWidget(b2); h.addWidget(b3); h.addStretch(1)
        v.addLayout(h)

    def show_summary(self, summary: dict):
        lines = []
        if "error" in summary:
            lines.append("运行出错：%s" % summary["error"])
        for k, v in summary.items():
            if k == "error":
                continue
            lines.append("%s: %s" % (k, v))
        self.txt.setPlainText("\n".join(lines) if lines else "（无数据）")
