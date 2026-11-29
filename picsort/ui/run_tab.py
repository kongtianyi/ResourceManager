# -*- coding: utf-8 -*-
"""运行面板：进度条、ETA、实时计数、实时日志、开始/暂停/取消。

嵌在「整理任务」页右侧。
"""
import time
from PySide6.QtWidgets import QWidget, QVBoxLayout, QPushButton, QLabel, QMessageBox
from .worker import Worker
from .widgets import TaskPanel, fmt_eta, short_path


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
        v.setContentsMargins(0, 0, 0, 0)
        self.b_pause = QPushButton("⏸ 暂停"); self.b_pause.setEnabled(False)
        self.task = TaskPanel("▶ 开始整理", "■ 取消", extra_buttons=[self.b_pause])
        self.b_start, self.b_cancel = self.task.b_start, self.task.b_stop
        self.lbl_phase, self.pbar, self.lbl_stat, self.log = (
            self.task.lbl_phase, self.task.pbar, self.task.lbl_stat, self.task.log)
        self.b_start.clicked.connect(self.start)
        self.b_pause.clicked.connect(self.toggle_pause)
        self.b_cancel.clicked.connect(self.cancel)
        self.lbl_counts = QLabel(""); self.lbl_counts.setObjectName("counts")
        self.lbl_counts.setWordWrap(True); self.lbl_counts.setVisible(False)
        self.task.extra.addWidget(self.lbl_counts)
        v.addWidget(self.task, 1)

    # ---------- 控制 ----------
    def start(self):
        cfg = self.state.cfg
        if not cfg.inputs:
            QMessageBox.warning(self, "缺少输入", "请先在左侧添加输入目录。"); return
        if not cfg.output:
            QMessageBox.warning(self, "缺少输出", "请先设置输出目录。"); return
        if cfg.mode == "overwrite":
            if QMessageBox.question(self, "完全覆盖", "完全覆盖模式会忽略历史台账、重新分类全部文件到输出目录。继续？") != QMessageBox.Yes:
                return
        self.log.clear()
        self.lbl_counts.clear(); self.lbl_counts.setVisible(False)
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
        self.lbl_phase.setText(p)

    def on_progress(self, done, total, current):
        if total > 0:
            if self.pbar.maximum() != total:
                self.pbar.setRange(0, total)
            self.pbar.setValue(done)
            el = max(1e-6, time.time() - self.start_ts)
            rate = done / el
            eta = (total - done) / rate if rate > 0 else 0
            self.lbl_stat.setText("%d / %d　·　%.1f 张/秒　·　剩余 %s\n%s"
                                  % (done, total, rate, self._fmt(eta), short_path(current, 60)))

    def on_counts(self, counts):
        s = "　".join("%s <b>%d</b>" % (k, v) for k, v in sorted(counts.items()))
        self.lbl_counts.setText(s)
        self.lbl_counts.setVisible(bool(s))

    def on_log(self, level, msg):
        self.log.appendPlainText("[%s] %s" % (level, msg))

    def on_finished(self, summary):
        self.b_start.setEnabled(True); self.b_pause.setEnabled(False); self.b_cancel.setEnabled(False)
        self.b_pause.setText("⏸ 暂停")
        self.task.finish_bar()
        if "error" in summary:
            self.lbl_phase.setText("出错：" + str(summary.get("error")))
        else:
            self.lbl_phase.setText("完成")
        self.main.show_result(summary)

    @staticmethod
    def _fmt(sec):
        return fmt_eta(sec)


def _short(p, n=48):
    return short_path(p, n)
