# -*- coding: utf-8 -*-
"""轻量日志：同时写文件、控制台，并可回调到 UI。"""
import datetime
from typing import Callable, Optional


class Logger:
    def __init__(self, path: Optional[str] = None, callback: Optional[Callable[[str, str], None]] = None):
        self.path = path
        self.callback = callback          # callback(level, message)
        self._fh = open(path, 'a', encoding='utf-8') if path else None

    def _emit(self, level: str, msg: str):
        line = "[%s] %s %s" % (level, datetime.datetime.now().strftime("%H:%M:%S"), msg)
        try:
            print(line)
        except Exception:
            pass
        if self._fh:
            try:
                self._fh.write(line + "\n"); self._fh.flush()
            except Exception:
                pass
        if self.callback:
            try:
                self.callback(level, msg)
            except Exception:
                pass

    def info(self, msg): self._emit("INFO", msg)
    def warn(self, msg): self._emit("WARN", msg)
    def error(self, msg): self._emit("ERROR", msg)

    def close(self):
        if self._fh:
            try: self._fh.close()
            except Exception: pass
            self._fh = None
