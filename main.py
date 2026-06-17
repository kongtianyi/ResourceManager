# -*- coding: utf-8 -*-
"""资源管家 入口（照片管理 / 音频管理）。"""
import sys
from PySide6.QtWidgets import QApplication
from picsort.ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("资源管家")
    w = MainWindow()
    w.resize(1100, 720)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
