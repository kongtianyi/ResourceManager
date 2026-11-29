# -*- coding: utf-8 -*-
"""文档索引后台线程：把 docs.runner 跑在 QThread，进度/日志/结果用信号回传 UI。"""
import traceback
from PySide6.QtCore import QThread, Signal

from ..resindex import ResourceIndex, SRC_DOC
from . import runner as R


class DocsWorker(QThread):
    sig_phase = Signal(str)
    sig_log = Signal(str, str)
    sig_prog = Signal(int, int, str, float)
    sig_done = Signal(object)
    sig_err = Signal(str)

    def __init__(self, cfg, db_path):
        super().__init__()
        self.cfg = cfg
        self.db_path = db_path
        self._stop = False

    def stop(self):
        self._stop = True

    def _logger(self):
        w = self

        class _L:
            def info(self, m): w.sig_log.emit("INFO", m)
            def warn(self, m): w.sig_log.emit("WARN", m)
            def error(self, m): w.sig_log.emit("ERROR", m)
        return _L()

    def run(self):
        log = self._logger()
        index = None
        try:
            index = ResourceIndex(self.db_path, logger=log, source=SRC_DOC)
            self.sig_phase.emit("抽取文本并建索引…")
            summary = R.run(self.cfg, index, logger=log,
                            progress=lambda d, t, c, s: self.sig_prog.emit(d, t, c, s),
                            should_stop=lambda: self._stop)
            self.sig_done.emit(summary)
        except Exception:
            self.sig_err.emit(traceback.format_exc())
        finally:
            if index is not None:
                index.close()
