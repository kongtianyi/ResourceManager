# -*- coding: utf-8 -*-
"""资源管家 入口（照片管理 / 音频管理）。"""
import sys
from PySide6.QtWidgets import QApplication
from picsort.ui.main_window import MainWindow
from picsort.ui.theme import apply_theme


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("资源管家")
    apply_theme(app)
    w = MainWindow()
    w.resize(1180, 760)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
