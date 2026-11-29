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
            self, "图片与视频文字识别",
            "用 RapidOCR 识别图片和视频画面里的文字（字幕、PPT、录屏、截图）写入统一索引；"
            "视频命中带时间戳，可直接跳转播放。")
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
        lv.addWidget(gb)

        gvid, vv = card("视频画面", "按间隔抽帧识别；画面没变化时不重复识别，连续出现的同一段文字合并为一个时间段")
        self.chk_video = QCheckBox("同时识别视频画面中的文字（mp4 / mov / mkv 等）")
        vv.addWidget(self.chk_video)
        vrow = QHBoxLayout(); vrow.setSpacing(8)
        vrow.addSpacing(24); vrow.addWidget(QLabel("抽帧间隔"))
        self.spin_iv = QDoubleSpinBox(); self.spin_iv.setRange(0.5, 30.0); self.spin_iv.setSingleStep(0.5)
        self.spin_iv.setSuffix(" 秒"); self.spin_iv.setValue(2.0)
        self.spin_iv.setToolTip("越小越不容易漏掉一闪而过的字幕，但越慢。字幕 / PPT 用 1~2 秒即可。")
        vrow.addWidget(self.spin_iv); vrow.addStretch(1)
        vv.addLayout(vrow)
        self.chk_video.toggled.connect(self.spin_iv.setEnabled)
        lv.addWidget(gvid)

        gout, gv = card("导出")
        self.chk_txt = QCheckBox("额外导出识别文本(.txt，视频带时间戳)")
        gv.addWidget(self.chk_txt)
        row_out = QHBoxLayout()
        self.ed_out = QLineEdit(); self.ed_out.setPlaceholderText("导出目录，留空 = 各目录下 _OCR文本")
        self.b_out = b_out = QPushButton("浏览…"); b_out.clicked.connect(self._pick_out)
        row_out.addSpacing(24); row_out.addWidget(self.ed_out, 1); row_out.addWidget(b_out)
        gv.addLayout(row_out)
        self.chk_txt.toggled.connect(self.ed_out.setEnabled); self.chk_txt.toggled.connect(b_out.setEnabled)
        lv.addWidget(gout); lv.addStretch(1)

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
        self.chk_video.setChecked(bool(getattr(c, "include_videos", False)))
        self.spin_iv.setValue(float(getattr(c, "video_interval", 2.0) or 2.0))
        self.spin_iv.setEnabled(self.chk_video.isChecked())

    def _collect_cfg(self):
        c = self.state.ocr_cfg
        c.inputs = self.box.dirs()
        c.device = self.cmb_dev.currentData()
        c.mode = self.cmb_mode.currentData()
        c.min_score = float(self.spin.value())
        c.write_txt = self.chk_txt.isChecked()
        c.output = self.ed_out.text().strip()
        c.include_videos = self.chk_video.isChecked()
        c.video_interval = float(self.spin_iv.value())
        self.state.save_ocr_cfg()
        return c

    def start(self):
        cfg = self._collect_cfg()
        if not cfg.inputs:
            QMessageBox.warning(self, "缺少目录", "请先添加至少一个要扫描的目录。"); return
        if cfg.mode == "overwrite" and QMessageBox.question(
                self, "全量重识别", "全量模式会重新识别全部图片%s，会比较久。继续？"
                % ("和视频" if cfg.include_videos else "")) != QMessageBox.Yes:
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
            cur = _short(current)
            if 0.0 < sub < 1.0:                          # 视频：显示当前文件内进度
                cur += "（%d%%）" % int(sub * 100)
            self.lbl_stat.setText("%d / %d　·　%.1f 个/秒　·　剩余 %s\n%s"
                                  % (done, total, rate, _fmt_eta(eta), cur))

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
            "本次：新识别 %d（其中视频 %d）  跳过 %d  移动复用 %d  无文字 %d  失败 %d\n"
            "索引累计：%d 个文件（图片 %d / 视频画面 %d / 音视频语音 %d）/ %d 个文本片段"
            % (c.get('done', 0), c.get('video', 0), c.get('skip', 0), c.get('moved', 0),
               c.get('empty', 0), c.get('fail', 0), s.get('assets', 0), s.get('image', 0),
               s.get('video_ocr', 0), s.get('asr', 0), s.get('units', 0)))
        QMessageBox.information(self, "识别完成",
                               "新识别 %d 个（其中视频 %d）。到「全局搜索」即可按文字内容查找。"
                               % (c.get('done', 0), c.get('video', 0)))

    def on_err(self, msg):
        self.b_start.setEnabled(True); self.b_stop.setEnabled(False)
        self.pbar.setRange(0, 1); self.pbar.setValue(0)
        self.lbl_phase.setText("出错")
        QMessageBox.critical(self, "识别出错", msg[-1800:])


def _short(p, n=44):
    return short_path(p, n)


_fmt_eta = fmt_eta
