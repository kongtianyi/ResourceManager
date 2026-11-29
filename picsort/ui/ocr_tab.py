# -*- coding: utf-8 -*-
"""照片模块「文字识别(OCR)与索引」页签：扫图片 → RapidOCR 识别 → 写统一资源索引。"""
import time
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                               QListWidget, QLineEdit, QComboBox, QCheckBox, QProgressBar,
                               QPlainTextEdit, QFileDialog, QMessageBox, QFormLayout,
                               QGroupBox, QDoubleSpinBox)
from ..ocr.worker import OCRWorker
from .widgets import page_layout, card, DirListBox, TaskPanel, two_pane, fmt_eta, short_path


class OCRTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.worker = None
        self.start_ts = 0.0
        self._build()
        self._load_cfg()

    def _build(self):
        root, self.header = page_layout(
            self, "图片文字识别",
            "用 RapidOCR 识别图片中的文字写入统一索引；无文字的图片自动跳过。完成后到「全局搜索」按文字找图。")
        left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0); lv.setSpacing(12)
        self.box = DirListBox("扫描目录")
        self.lst = self.box.lst
        lv.addWidget(self.box)

        gb, gv = card("识别设置")
        form = QFormLayout(); form.setHorizontalSpacing(14); form.setVerticalSpacing(8)
        self.cmb_dev = QComboBox()
        for code, name in [("auto", "自动(优先GPU)"), ("cuda", "强制GPU"), ("cpu", "CPU")]:
            self.cmb_dev.addItem(name, code)
        form.addRow("计算设备", self.cmb_dev)
        self.spin = QDoubleSpinBox(); self.spin.setRange(0.0, 1.0); self.spin.setSingleStep(0.05)
        self.spin.setValue(0.5)
        form.addRow("最低置信度", self.spin)
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("增量(只识别新增/改动)", "incremental")
        self.cmb_mode.addItem("全量重识别(忽略历史)", "overwrite")
        form.addRow("运行模式", self.cmb_mode)
        gv.addLayout(form)
        self.chk_txt = QCheckBox("额外导出每张图的识别文本(.txt)")
        gv.addWidget(self.chk_txt)
        row_out = QHBoxLayout()
        self.ed_out = QLineEdit(); self.ed_out.setPlaceholderText("导出目录，留空 = 各目录下 _OCR文本")
        self.b_out = b_out = QPushButton("浏览…"); b_out.clicked.connect(self._pick_out)
        row_out.addSpacing(24); row_out.addWidget(self.ed_out, 1); row_out.addWidget(b_out)
        gv.addLayout(row_out)
        self.chk_txt.toggled.connect(self.ed_out.setEnabled); self.chk_txt.toggled.connect(b_out.setEnabled)
        lv.addWidget(gb); lv.addStretch(1)

        self.task = TaskPanel("▶ 开始识别并建索引")
        self.b_start, self.b_stop = self.task.b_start, self.task.b_stop
        self.lbl_phase, self.pbar, self.lbl_stat, self.log = (
            self.task.lbl_phase, self.task.pbar, self.task.lbl_stat, self.task.log)
        self.b_start.clicked.connect(self.start); self.b_stop.clicked.connect(self.stop)
        root.addWidget(two_pane(left, self.task), 1)

    def _add_dir(self):
        self.box.add_dialog()

    def _del_dir(self):
        self.box.remove_selected()

    def _pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "选择文本导出目录")
        if d:
            self.ed_out.setText(d)

    def _load_cfg(self):
        c = self.state.ocr_cfg
        self.box.set_dirs(c.inputs)
        for i in range(self.cmb_dev.count()):
            if self.cmb_dev.itemData(i) == c.device:
                self.cmb_dev.setCurrentIndex(i)
        for i in range(self.cmb_mode.count()):
            if self.cmb_mode.itemData(i) == c.mode:
                self.cmb_mode.setCurrentIndex(i)
        self.spin.setValue(c.min_score)
        self.chk_txt.setChecked(c.write_txt)
        self.ed_out.setText(c.output)
        self.ed_out.setEnabled(c.write_txt); self.b_out.setEnabled(c.write_txt)

    def _collect_cfg(self):
        c = self.state.ocr_cfg
        c.inputs = self.box.dirs()
        c.device = self.cmb_dev.currentData()
        c.mode = self.cmb_mode.currentData()
        c.min_score = float(self.spin.value())
        c.write_txt = self.chk_txt.isChecked()
        c.output = self.ed_out.text().strip()
        self.state.save_ocr_cfg()
        return c

    def start(self):
        cfg = self._collect_cfg()
        if not cfg.inputs:
            QMessageBox.warning(self, "缺少目录", "请先添加至少一个要扫描的目录。"); return
        if cfg.mode == "overwrite" and QMessageBox.question(
                self, "全量重识别", "全量模式会重新识别全部图片，1.2 万张会比较久。继续？") != QMessageBox.Yes:
            return
        self.log.clear(); self.pbar.setRange(0, 0)
        self.b_start.setEnabled(False); self.b_stop.setEnabled(True)
        self.start_ts = time.time()
        self.worker = OCRWorker(cfg, self.state.index_db)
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
            self.lbl_stat.setText("图片 %d/%d  速率 %.1f/s  预计剩余 %s  当前：%s"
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
            "本次：新识别 %d  跳过 %d  移动复用 %d  无文字 %d  失败 %d\n"
            "索引累计：%d 个资产（图片 %d / 音视频 %d）/ %d 个文本单元"
            % (c.get('done', 0), c.get('skip', 0), c.get('moved', 0), c.get('empty', 0),
               c.get('fail', 0), s.get('assets', 0), s.get('image', 0), s.get('audio', 0),
               s.get('units', 0)))
        QMessageBox.information(self, "识别完成",
                               "新识别 %d 张。到「全局搜索」即可按文字内容找到图片。" % c.get('done', 0))

    def on_err(self, msg):
        self.b_start.setEnabled(True); self.b_stop.setEnabled(False)
        self.pbar.setRange(0, 1); self.pbar.setValue(0)
        self.lbl_phase.setText("出错")
        QMessageBox.critical(self, "识别出错", msg[-1800:])


def _short(p, n=44):
    return short_path(p, n)


_fmt_eta = fmt_eta
