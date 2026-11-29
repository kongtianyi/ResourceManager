# -*- coding: utf-8 -*-
"""文档管理「抽取与索引」页签：选目录 → 抽取 PDF/Word/PPT/Excel/文本 → 写统一索引。"""
import time
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                               QListWidget, QComboBox, QProgressBar, QPlainTextEdit,
                               QFileDialog, QMessageBox, QFormLayout, QGroupBox)
from ..docs.worker import DocsWorker
from .widgets import page_layout, card, DirListBox, TaskPanel, two_pane, fmt_eta, short_path


class DocsTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.worker = None
        self.start_ts = 0.0
        self._build()
        self._load_cfg()

    def _build(self):
        root, self.header = page_layout(
            self, "文档抽取",
            "抽取 PDF / Word / PPT / Excel / 文本内容写入统一索引，完成后到「全局搜索」按内容找文档（命中显示页码）。")
        left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0); lv.setSpacing(12)
        self.box = DirListBox("扫描目录")
        self.lst = self.box.lst
        lv.addWidget(self.box)

        gb, gv = card("设置")
        form = QFormLayout(); form.setHorizontalSpacing(14)
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("增量(只处理新增/改动)", "incremental")
        self.cmb_mode.addItem("全量重建(忽略历史)", "overwrite")
        form.addRow("运行模式", self.cmb_mode)
        gv.addLayout(form)
        lv.addWidget(gb)

        tip, tv = card("支持的格式",
                       "pdf / docx / pptx / xlsx / txt / md / csv / log。"
                       "PDF 需要 pymupdf，Office 需要 python-docx / python-pptx / openpyxl；"
                       "缺哪个装哪个，不影响其他类型。")
        lv.addWidget(tip); lv.addStretch(1)

        self.task = TaskPanel("▶ 开始抽取并建索引")
        self.b_start, self.b_stop = self.task.b_start, self.task.b_stop
        self.lbl_phase, self.pbar, self.lbl_stat, self.log = (
            self.task.lbl_phase, self.task.pbar, self.task.lbl_stat, self.task.log)
        self.b_start.clicked.connect(self.start); self.b_stop.clicked.connect(self.stop)
        root.addWidget(two_pane(left, self.task), 1)

    def _add_dir(self):
        self.box.add_dialog()

    def _del_dir(self):
        self.box.remove_selected()

    def _load_cfg(self):
        c = self.state.docs_cfg
        self.box.set_dirs(c.inputs)
        for i in range(self.cmb_mode.count()):
            if self.cmb_mode.itemData(i) == c.mode:
                self.cmb_mode.setCurrentIndex(i)

    def _collect_cfg(self):
        c = self.state.docs_cfg
        c.inputs = self.box.dirs()
        c.mode = self.cmb_mode.currentData()
        self.state.save_docs_cfg()
        return c

    def start(self):
        cfg = self._collect_cfg()
        if not cfg.inputs:
            QMessageBox.warning(self, "缺少目录", "请先添加至少一个要扫描的目录。"); return
        self.log.clear(); self.pbar.setRange(0, 0)
        self.b_start.setEnabled(False); self.b_stop.setEnabled(True)
        self.start_ts = time.time()
        self.worker = DocsWorker(cfg, self.state.index_db)
        self.worker.sig_phase.connect(self.lbl_phase.setText)
        self.worker.sig_log.connect(lambda lv, m: self.log.appendPlainText("[%s] %s" % (lv, m)))
        self.worker.sig_prog.connect(self.on_prog)
        self.worker.sig_done.connect(self.on_done)
        self.worker.sig_err.connect(self.on_err)
        self.worker.start()

    def stop(self):
        if self.worker:
            self.worker.stop(); self.lbl_phase.setText("正在停止…")

    def on_prog(self, done, total, current, sub):
        if total > 0:
            if self.pbar.maximum() != total:
                self.pbar.setRange(0, total)
            self.pbar.setValue(done)
            el = max(1e-6, time.time() - self.start_ts)
            rate = done / el
            eta = (total - done) / rate if rate > 0 else 0
            self.lbl_stat.setText("文档 %d/%d  速率 %.1f/s  预计剩余 %s  当前：%s"
                                  % (done, total, rate, _fmt_eta(eta), _short(current)))

    def on_done(self, summary):
        self.b_start.setEnabled(True); self.b_stop.setEnabled(False)
        if self.pbar.maximum() == 0:
            self.pbar.setRange(0, 1); self.pbar.setValue(1)
        else:
            self.pbar.setValue(self.pbar.maximum())
        c = summary.get('counts', {}); s = summary.get('stats', {})
        self.lbl_phase.setText("完成")
        self.log.appendPlainText(
            "──────── 汇总 ────────\n"
            "本次：新增 %d  跳过 %d  移动复用 %d  无文本 %d  缺依赖 %d  失败 %d\n"
            "索引累计：%d 个文档 / 全库 %d 个文本单元"
            % (c.get('done', 0), c.get('skip', 0), c.get('moved', 0), c.get('empty', 0),
               c.get('nodep', 0), c.get('fail', 0), s.get('doc', 0), s.get('units', 0)))
        QMessageBox.information(self, "索引完成",
                               "新增 %d 个文档。到「全局搜索」即可按内容查找（命中显示页码）。"
                               % c.get('done', 0))

    def on_err(self, msg):
        self.b_start.setEnabled(True); self.b_stop.setEnabled(False)
        self.pbar.setRange(0, 1); self.pbar.setValue(0)
        self.lbl_phase.setText("出错")
        QMessageBox.critical(self, "索引出错", msg[-1800:])


def _short(p, n=44):
    return short_path(p, n)


_fmt_eta = fmt_eta
