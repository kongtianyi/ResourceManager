# -*- coding: utf-8 -*-
"""音频转写后台线程：把 runner.run 跑在 QThread，进度/日志/结果用信号回传 UI。"""
import traceback
from PySide6.QtCore import QThread, Signal

from .asr import ASREngine, ASRUnavailable
from ..resindex import ResourceIndex, SRC_ASR
from . import runner as R


class TranscribeWorker(QThread):
    sig_phase = Signal(str)
    sig_log = Signal(str, str)                 # level, message
    sig_prog = Signal(int, int, str, float)    # done, total, current, sub_frac
    sig_done = Signal(object)                  # summary dict
    sig_err = Signal(str)

    def __init__(self, cfg, db_path, download_root=None):
        super().__init__()
        self.cfg = cfg
        self.db_path = db_path             # 在工作线程内自开连接，避免跨线程用同一 sqlite 连接
        self.download_root = download_root
        self._stop = False

    def stop(self):
        self._stop = True

    def _logger(self):
        worker = self

        class _L:
            def info(self, m): worker.sig_log.emit("INFO", m)
            def warn(self, m): worker.sig_log.emit("WARN", m)
            def error(self, m): worker.sig_log.emit("ERROR", m)
        return _L()

    def run(self):
        log = self._logger()
        store = None
        try:
            store = ResourceIndex(self.db_path, logger=log, source=SRC_ASR)
            self.sig_phase.emit("加载 ASR 模型…")
            engine = ASREngine(model=self.cfg.model, device=self.cfg.device,
                               compute_type=self.cfg.compute_type,
                               language=self.cfg.language, beam_size=self.cfg.beam_size,
                               vad_filter=self.cfg.vad_filter, logger=log,
                               download_root=self.download_root)
            engine.load()
            self.sig_phase.emit("转写中…")
            summary = R.run(self.cfg, store, engine, logger=log,
                            progress=lambda d, t, c, s: self.sig_prog.emit(d, t, c, s),
                            should_stop=lambda: self._stop)
            self.sig_done.emit(summary)
        except ASRUnavailable as e:
            self.sig_err.emit(str(e))
        except Exception:
            self.sig_err.emit(traceback.format_exc())
        finally:
            if store is not None:
                store.close()
