# -*- coding: utf-8 -*-
"""音频「转写与索引」页签：选目录/模型/语言/输出 → 后台转写 → 进度+日志+结果。"""
import time
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                               QListWidget, QLineEdit, QComboBox, QCheckBox, QProgressBar,
                               QPlainTextEdit, QFileDialog, QMessageBox, QFormLayout, QGroupBox)
from PySide6.QtCore import Qt
from ...models import AudioConfig
from ...audio.worker import TranscribeWorker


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
        v = QVBoxLayout(self)

        # 输入目录
        gb_in = QGroupBox("扫描目录（递归，可多选）")
        gi = QVBoxLayout(gb_in)
        self.lst = QListWidget(); self.lst.setMaximumHeight(110)
        gi.addWidget(self.lst)
        row = QHBoxLayout()
        b_add = QPushButton("添加目录…"); b_add.clicked.connect(self._add_dir)
        b_del = QPushButton("移除所选"); b_del.clicked.connect(self._del_dir)
        row.addWidget(b_add); row.addWidget(b_del); row.addStretch(1)
        gi.addLayout(row)
        v.addWidget(gb_in)

        # 参数
        gb_opt = QGroupBox("转写设置")
        form = QFormLayout(gb_opt)
        self.cmb_model = QComboBox()
        self.cmb_model.addItems(["large-v3", "large-v2", "medium", "small", "base"])
        self.cmb_model.setEditable(True)
        form.addRow("模型：", self.cmb_model)

        self.cmb_lang = QComboBox()
        for code, name in [("auto", "自动检测"), ("zh", "中文"), ("en", "英语"),
                           ("ja", "日语"), ("ko", "韩语"), ("yue", "粤语")]:
            self.cmb_lang.addItem(name, code)
        form.addRow("语言：", self.cmb_lang)

        self.cmb_dev = QComboBox()
        for code, name in [("auto", "自动(优先GPU)"), ("cuda", "强制GPU"), ("cpu", "CPU")]:
            self.cmb_dev.addItem(name, code)
        form.addRow("计算设备：", self.cmb_dev)

        self.chk_video = QCheckBox("同时转写视频文件里的音轨(mp4/mov 等)")
        form.addRow("", self.chk_video)
        self.chk_vad = QCheckBox("VAD 去静音(更快更干净)")
        form.addRow("", self.chk_vad)
        self.chk_diar = QCheckBox("说话人分离(转写文本带 [S1]/[S2] 标签)")
        self.chk_diar.setToolTip("需要 pip install pyannote.audio，且设置 HF_TOKEN "
                                 "环境变量并在 HuggingFace 同意模型条款。不可用时自动跳过。")
        form.addRow("", self.chk_diar)

        row_out = QHBoxLayout()
        self.ed_out = QLineEdit(); self.ed_out.setPlaceholderText("留空=转写文件放到各目录下的 _ASR转写 子文件夹")
        b_out = QPushButton("选择…"); b_out.clicked.connect(self._pick_out)
        row_out.addWidget(self.ed_out, 1); row_out.addWidget(b_out)
        form.addRow("转写输出目录：", row_out)

        ftypes = QHBoxLayout()
        self.chk_txt = QCheckBox("生成 .txt 纯文本"); self.chk_srt = QCheckBox("生成 .srt 带时间戳字幕")
        ftypes.addWidget(self.chk_txt); ftypes.addWidget(self.chk_srt); ftypes.addStretch(1)
        form.addRow("产物：", ftypes)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("增量(只转新增/改动)", "incremental")
        self.cmb_mode.addItem("全量重转(忽略历史)", "overwrite")
        form.addRow("运行模式：", self.cmb_mode)
        v.addWidget(gb_opt)

        # 控制 + 进度
        bar = QHBoxLayout()
        self.b_start = QPushButton("▶ 开始转写并建索引"); self.b_start.clicked.connect(self.start)
        self.b_stop = QPushButton("■ 停止"); self.b_stop.clicked.connect(self.stop); self.b_stop.setEnabled(False)
        bar.addWidget(self.b_start); bar.addWidget(self.b_stop); bar.addStretch(1)
        v.addLayout(bar)

        self.lbl_phase = QLabel("就绪"); v.addWidget(self.lbl_phase)
        self.pbar = QProgressBar(); v.addWidget(self.pbar)
        self.lbl_stat = QLabel(""); v.addWidget(self.lbl_stat)
        v.addWidget(QLabel("日志："))
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(5000)
        v.addWidget(self.log, 1)

    # ---------- 目录 ----------
    def _add_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择要扫描的目录")
        if d and not self._has(d):
            self.lst.addItem(d)

    def _del_dir(self):
        for it in self.lst.selectedItems():
            self.lst.takeItem(self.lst.row(it))

    def _has(self, d):
        return any(self.lst.item(i).text() == d for i in range(self.lst.count()))

    def _pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "选择转写输出目录")
        if d:
            self.ed_out.setText(d)

    # ---------- 配置读写 ----------
    def _load_cfg(self):
        c = self.state.audio_cfg
        for d in c.inputs:
            self.lst.addItem(d)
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
        c.inputs = [self.lst.item(i).text() for i in range(self.lst.count())]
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
        self.worker.sig_phase.connect(lambda s: self.lbl_phase.setText("阶段：" + s))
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
    return p if len(p) <= n else "…" + p[-n:]


def _fmt_eta(sec):
    sec = int(sec)
    if sec >= 3600:
        return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)
    return "%02d:%02d" % (sec // 60, sec % 60)
