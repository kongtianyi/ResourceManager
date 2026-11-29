# -*- coding: utf-8 -*-
"""音频「转写与索引」页签：选目录/模型/语言/输出 → 后台转写 → 进度+日志+结果。"""
import time
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                               QListWidget, QLineEdit, QComboBox, QCheckBox, QProgressBar,
                               QPlainTextEdit, QFileDialog, QMessageBox, QFormLayout, QGroupBox)
from PySide6.QtCore import Qt
from ...models import AudioConfig
from ...audio.worker import TranscribeWorker
from ..widgets import page_layout, card, DirListBox, TaskPanel, two_pane, fmt_eta, short_path


class TranscribeTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.worker = None
        self.start_ts = 0.0
        self._build()
        self._load_cfg()

    # ---------- 布局 ----------
    def _build(self):
        root, self.header = page_layout(
            self, "音频转写",
            "用 faster-whisper 把音频（及视频音轨）批量转成带时间戳的文本并写入统一索引；搜索命中可直接跳到对应时刻播放。")
        left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0); lv.setSpacing(12)
        self.box = DirListBox("扫描目录")
        self.lst = self.box.lst
        lv.addWidget(self.box)

        gb_opt, gv = card("转写设置")
        form = QFormLayout(); form.setHorizontalSpacing(14); form.setVerticalSpacing(8)
        self.cmb_model = QComboBox()
        self.cmb_model.addItems(["large-v3", "large-v2", "medium", "small", "base"])
        self.cmb_model.setEditable(True)
        form.addRow("模型", self.cmb_model)
        self.cmb_lang = QComboBox()
        for code, name in [("auto", "自动检测"), ("zh", "中文"), ("en", "英语"),
                           ("ja", "日语"), ("ko", "韩语"), ("yue", "粤语")]:
            self.cmb_lang.addItem(name, code)
        form.addRow("语言", self.cmb_lang)
        self.cmb_dev = QComboBox()
        for code, name in [("auto", "自动(优先GPU)"), ("cuda", "强制GPU"), ("cpu", "CPU")]:
            self.cmb_dev.addItem(name, code)
        form.addRow("计算设备", self.cmb_dev)
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("增量(只转新增/改动)", "incremental")
        self.cmb_mode.addItem("全量重转(忽略历史)", "overwrite")
        form.addRow("运行模式", self.cmb_mode)
        gv.addLayout(form)
        self.chk_video = QCheckBox("同时转写视频文件里的音轨(mp4/mov 等)")
        self.chk_vad = QCheckBox("VAD 去静音(更快更干净)")
        self.chk_diar = QCheckBox("说话人分离(转写文本带 [S1]/[S2] 标签)")
        self.chk_diar.setToolTip("需要 pip install pyannote.audio，且设置 HF_TOKEN "
                                 "环境变量并在 HuggingFace 同意模型条款。不可用时自动跳过。")
        for c in (self.chk_video, self.chk_vad, self.chk_diar):
            gv.addWidget(c)
        lv.addWidget(gb_opt)

        gb_out, ov = card("输出")
        ftypes = QHBoxLayout()
        self.chk_txt = QCheckBox("生成 .txt 纯文本"); self.chk_srt = QCheckBox("生成 .srt 字幕")
        ftypes.addWidget(self.chk_txt); ftypes.addWidget(self.chk_srt); ftypes.addStretch(1)
        ov.addLayout(ftypes)
        row_out = QHBoxLayout()
        self.ed_out = QLineEdit(); self.ed_out.setPlaceholderText("留空 = 各目录下的 _ASR转写 子文件夹")
        b_out = QPushButton("浏览…"); b_out.clicked.connect(self._pick_out)
        row_out.addWidget(self.ed_out, 1); row_out.addWidget(b_out)
        ov.addLayout(row_out)
        lv.addWidget(gb_out); lv.addStretch(1)

        self.task = TaskPanel("▶ 开始转写并建索引")
        self.b_start, self.b_stop = self.task.b_start, self.task.b_stop
        self.lbl_phase, self.pbar, self.lbl_stat, self.log = (
            self.task.lbl_phase, self.task.pbar, self.task.lbl_stat, self.task.log)
        self.b_start.clicked.connect(self.start); self.b_stop.clicked.connect(self.stop)
        root.addWidget(two_pane(left, self.task), 1)

    # ---------- 目录 ----------
    def _add_dir(self):
        self.box.add_dialog()

    def _del_dir(self):
        self.box.remove_selected()

    def _has(self, d):
        return d in self.box.dirs()

    def _pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "选择转写输出目录")
        if d:
            self.ed_out.setText(d)

    # ---------- 配置读写 ----------
    def _load_cfg(self):
        c = self.state.audio_cfg
        self.box.set_dirs(c.inputs)
        i = self.cmb_model.findText(c.model)
        if i >= 0:
            self.cmb_model.setCurrentIndex(i)
        else:
            self.cmb_model.setEditText(c.model)
        self._set_combo_data(self.cmb_lang, c.language)
        self._set_combo_data(self.cmb_dev, c.device)
        self._set_combo_data(self.cmb_mode, c.mode)
        self.chk_video.setChecked(c.include_videos)
        self.chk_vad.setChecked(c.vad_filter)
        self.chk_diar.setChecked(getattr(c, 'diarize', False))
        self.chk_txt.setChecked(c.write_txt)
        self.chk_srt.setChecked(c.write_srt)
        self.ed_out.setText(c.output)

    @staticmethod
    def _set_combo_data(cmb, value):
        for i in range(cmb.count()):
            if cmb.itemData(i) == value:
                cmb.setCurrentIndex(i); return

    def _collect_cfg(self) -> AudioConfig:
        c = self.state.audio_cfg
        c.inputs = self.box.dirs()
        c.model = self.cmb_model.currentText().strip() or "large-v3"
        c.language = self.cmb_lang.currentData()
        c.device = self.cmb_dev.currentData()
        c.mode = self.cmb_mode.currentData()
        c.include_videos = self.chk_video.isChecked()
        c.vad_filter = self.chk_vad.isChecked()
        c.diarize = self.chk_diar.isChecked()
        c.write_txt = self.chk_txt.isChecked()
        c.write_srt = self.chk_srt.isChecked()
        c.output = self.ed_out.text().strip()
        self.state.save_audio_cfg()
        return c

    # ---------- 运行 ----------
    def start(self):
        cfg = self._collect_cfg()
        if not cfg.inputs:
            QMessageBox.warning(self, "缺少目录", "请先添加至少一个要扫描的目录。"); return
        if cfg.mode == "overwrite" and QMessageBox.question(
                self, "全量重转", "全量模式会忽略历史、重新转写全部文件，耗时较长。继续？") != QMessageBox.Yes:
            return
        self.log.clear()
        self.pbar.setRange(0, 0)
        self.b_start.setEnabled(False); self.b_stop.setEnabled(True)
        self.start_ts = time.time()
        self.worker = TranscribeWorker(cfg, self.state.audio_db, self.state.asr_model_dir)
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
            pct = int(sub * 100)
            self.lbl_stat.setText("文件 %d/%d  当前 %d%%  预计剩余 %s  正在：%s"
                                  % (done, total, pct, _fmt_eta(eta), _short(current)))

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
            "本次：新转 %d  跳过 %d  移动复用 %d  空 %d  失败 %d\n"
            "索引累计：%d 个音视频 / %d 个文本单元 / 约 %.0f 分钟语音（搜索引擎：%s）"
            % (c.get('done', 0), c.get('skip', 0), c.get('moved', 0), c.get('empty', 0),
               c.get('fail', 0), s.get('audio', 0), s.get('units', 0),
               s.get('duration', 0) / 60.0, "FTS5" if s.get('fts') else "LIKE"))
        QMessageBox.information(self, "转写完成",
                               "新转写 %d 个，索引累计 %d 个音视频文件。\n现在可到「全局搜索」按内容查找音频。"
                               % (c.get('done', 0), s.get('audio', 0)))

    def on_err(self, msg):
        self.b_start.setEnabled(True); self.b_stop.setEnabled(False)
        self.pbar.setRange(0, 1); self.pbar.setValue(0)
        self.lbl_phase.setText("出错")
        QMessageBox.critical(self, "转写出错", msg[-1800:])


def _short(p, n=44):
    return short_path(p, n)


_fmt_eta = fmt_eta
