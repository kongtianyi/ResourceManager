# -*- coding: utf-8 -*-
"""运行页签：进度条、ETA、实时计数、实时日志、开始/暂停/取消。"""
import time
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                               QProgressBar, QPlainTextEdit, QMessageBox)
from .worker import Worker


class RunTab(QWidget):
    def __init__(self, state, main):
        super().__init__()
        self.state = state
        self.main = main
        self.worker = None
        self.start_ts = 0.0
        self._build()

    def _build(self):
        v = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.b_start = QPushButton("▶ 开始"); self.b_start.clicked.connect(self.start)
        self.b_pause = QPushButton("⏸ 暂停"); self.b_pause.clicked.connect(self.toggle_pause); self.b_pause.setEnabled(False)
        self.b_cancel = QPushButton("■ 取消"); self.b_cancel.clicked.connect(self.cancel); self.b_cancel.setEnabled(False)
        bar.addWidget(self.b_start); bar.addWidget(self.b_pause); bar.addWidget(self.b_cancel); bar.addStretch(1)
        v.addLayout(bar)

        self.lbl_phase = QLabel("就绪"); v.addWidget(self.lbl_phase)
        self.pbar = QProgressBar(); v.addWidget(self.pbar)
        self.lbl_stat = QLabel(""); v.addWidget(self.lbl_stat)
        self.lbl_counts = QLabel(""); self.lbl_counts.setWordWrap(True); v.addWidget(self.lbl_counts)
        v.addWidget(QLabel("日志："))
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(5000)
        v.addWidget(self.log, 1)

    # ---------- 控制 ----------
    def start(self):
        cfg = self.state.cfg
        if not cfg.inputs:
            QMessageBox.warning(self, "缺少输入", "请先在「任务配置」里添加输入目录。"); return
        if not cfg.output:
            QMessageBox.warning(self, "缺少输出", "请先设置输出目录。"); return
        if cfg.mode == "overwrite":
            if QMessageBox.question(self, "完全覆盖", "完全覆盖模式会忽略历史台账、重新分类全部文件到输出目录。继续？") != QMessageBox.Yes:
                return
        self.log.clear()
        self.pbar.setRange(0, 0)  # busy 直到第一次进度
        self.b_start.setEnabled(False); self.b_pause.setEnabled(True); self.b_cancel.setEnabled(True)
        self.start_ts = time.time()
        self.worker = Worker(cfg, self.state.gallery_root)
        self.worker.sig_phase.connect(self.on_phase)
        self.worker.sig_progress.connect(self.on_progress)
        self.worker.sig_counts.connect(self.on_counts)
        self.worker.sig_log.connect(self.on_log)
        self.worker.sig_finished.connect(self.on_finished)
        self.worker.start()

    def toggle_pause(self):
        if not self.worker:
            return
        if self.b_pause.text().startswith("⏸"):
            self.worker.pause(); self.b_pause.setText("▶ 继续")
        else:
            self.worker.resume(); self.b_pause.setText("⏸ 暂停")

    def cancel(self):
        if self.worker:
            self.worker.cancel(); self.lbl_phase.setText("正在取消…")

    # ---------- 信号 ----------
    def on_phase(self, p):
        self.lbl_phase.setText("阶段：" + p)

    def on_progress(self, done, total, current):
        if total > 0:
            if self.pbar.maximum() != total:
                self.pbar.setRange(0, total)
            self.pbar.setValue(done)
            el = max(1e-6, time.time() - self.start_ts)
            rate = done / el
            eta = (total - done) / rate if rate > 0 else 0
            self.lbl_stat.setText("进度 %d/%d  速率 %.1f/s  预计剩余 %s  当前：%s"
                                  % (done, total, rate, self._fmt(eta), _short(current)))

    def on_counts(self, counts):
        s = "  ".join("%s:%d" % (k, v) for k, v in sorted(counts.items()))
        self.lbl_counts.setText(s)

    def on_log(self, level, msg):
        self.log.appendPlainText("[%s] %s" % (level, msg))

    def on_finished(self, summary):
        self.b_start.setEnabled(True); self.b_pause.setEnabled(False); self.b_cancel.setEnabled(False)
        self.b_pause.setText("⏸ 暂停")
        if self.pbar.maximum() == 0:
            self.pbar.setRange(0, 1); self.pbar.setValue(1)
        else:
            self.pbar.setValue(self.pbar.maximum())
        if "error" in summary:
            self.lbl_phase.setText("出错：" + str(summary.get("error")))
        else:
            self.lbl_phase.setText("完成")
        self.main.show_result(summary)

    @staticmethod
    def _fmt(sec):
        sec = int(sec)
        if sec >= 3600:
            return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)
        return "%02d:%02d" % (sec // 60, sec % 60)


def _short(p, n=48):
    return p if len(p) <= n else "…" + p[-n:]
