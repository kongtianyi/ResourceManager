# -*- coding: utf-8 -*-
"""后台任务线程：在子线程跑 Runner，把进度/日志通过信号转给 UI。"""
import os, traceback
from PySide6.QtCore import QThread, Signal
from ..logutil import Logger
from ..gallery import Gallery
from ..face_engine import FaceEngine
from ..scene_engine import SceneEngine
from ..runner import Runner


class Worker(QThread):
    sig_phase = Signal(str)
    sig_progress = Signal(int, int, str)
    sig_counts = Signal(dict)
    sig_log = Signal(str, str)
    sig_finished = Signal(dict)

    def __init__(self, cfg, gallery_root):
        super().__init__()
        self.cfg = cfg
        self.gallery_root = gallery_root
        self.runner = None

    def run(self):
        try:
            if self.cfg.output:
                os.makedirs(self.cfg.output, exist_ok=True)
        except Exception:
            pass
        logger = Logger(os.path.join(self.cfg.output, 'run_log.txt') if self.cfg.output else None,
                        callback=lambda lv, msg: self.sig_log.emit(lv, msg))
        try:
            gallery = Gallery(self.gallery_root, logger)
            fe = FaceEngine(self.cfg.device, logger)
            se = SceneEngine(self.cfg.device, logger)
            self.runner = Runner(
                self.cfg, gallery, fe, se, logger,
                on_phase=lambda p: self.sig_phase.emit(p),
                on_progress=lambda d, t, c: self.sig_progress.emit(d, t, c),
                on_counts=lambda d: self.sig_counts.emit(d),
            )
            summary = self.runner.run() or {}
            self.sig_finished.emit(summary)
        except Exception as e:
            logger.error(traceback.format_exc())
            self.sig_finished.emit({"error": str(e)})
        finally:
            logger.close()

    def pause(self):
        if self.runner: self.runner.pause()

    def resume(self):
        if self.runner: self.runner.resume()

    def cancel(self):
        if self.runner: self.runner.cancel()
