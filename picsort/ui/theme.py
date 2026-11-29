# -*- coding: utf-8 -*-
"""全局主题：现代浅色风格（统一主色/圆角/间距）。在 main.py 里 apply_theme(app) 一次生效。"""

ACCENT = "#3b6fe0"        # 主色（蓝）
ACCENT_HOVER = "#2f5cc4"
ACCENT_SOFT = "#e8efff"   # 主色浅底（选中/悬停）
BG = "#f6f7fa"            # 窗口背景
CARD = "#ffffff"          # 卡片/输入底
BORDER = "#e2e5ec"
TEXT = "#1f2430"
TEXT_MUTED = "#8a90a0"
TEXT_SUB = "#5b6272"       # 次要正文（说明文字）
DANGER = "#d64545"
SUCCESS = "#2f9e6b"

APP_QSS = f"""
* {{
    font-family: "Microsoft YaHei UI", "PingFang SC", "Segoe UI", sans-serif;
    font-size: 13px;
    color: {TEXT};
}}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#contentArea {{ background: {BG}; }}

/* ---------- 侧边栏 ---------- */
QWidget#sidePanel {{
    background: {CARD};
    border-right: 1px solid {BORDER};
}}
QLabel#appTitle {{ font-size: 17px; font-weight: 700; padding: 2px 0 0 4px; }}
QLabel#appSubtitle {{ font-size: 11px; color: {TEXT_MUTED}; padding: 0 0 6px 4px; }}
QListWidget#sideNav {{
    border: none;
    background: transparent;
    outline: none;
}}
QListWidget#sideNav::item {{
    padding: 7px 10px;
    margin: 1px 8px;
    border-radius: 8px;
}}
QListWidget#sideNav::item:hover {{ background: #f1f3f8; }}
QListWidget#sideNav::item:selected {{
    background: {ACCENT_SOFT};
    color: {ACCENT};
    font-weight: 600;
}}
QListWidget#sideNav::item:disabled {{     /* 分组标题 */
    color: {TEXT_MUTED};
    font-size: 11px;
    font-weight: 600;
    background: transparent;
    margin: 6px 8px 0 8px;
    padding: 6px 10px 2px 6px;
}}

/* ---------- 页头 / 卡片 / 说明 ---------- */
QLabel#pageTitle {{ font-size: 20px; font-weight: 700; }}
QLabel#pageSubtitle {{ color: {TEXT_SUB}; }}
QFrame#card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QLabel#cardTitle {{ font-size: 14px; font-weight: 600; }}
QLabel#hint {{ color: {TEXT_MUTED}; font-size: 12px; }}
QLabel#phase {{ color: {TEXT_SUB}; font-weight: 600; }}
QLabel#counts {{
    background: #f4f6fb; border-radius: 8px; padding: 8px 10px; color: {TEXT_SUB};
}}
QLabel#emptyState {{ color: {TEXT_MUTED}; font-size: 14px; padding: 40px; }}
QLabel#preview {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px;
    color: {TEXT_SUB}; padding: 12px;
}}
QLabel#statusDot {{ color: {TEXT_MUTED}; font-size: 11px; padding: 6px 8px; }}
QLabel#statusDot[busy="true"] {{ color: {ACCENT}; font-weight: 600; }}
QScrollArea#plainScroll, QScrollArea#plainScroll > QWidget > QWidget {{ background: transparent; }}
QWidget#thumbHolder {{ background: transparent; }}
QPlainTextEdit#log {{
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace;
    font-size: 12px; background: #fafbfd; color: {TEXT_SUB};
}}
QToolButton#disclosure, QToolButton#link {{
    border: none; background: transparent; color: {TEXT_SUB}; font-weight: 600; padding: 2px 0;
}}
QToolButton#link {{ color: {ACCENT}; font-weight: 400; }}
QToolButton#disclosure:hover, QToolButton#link:hover {{ color: {ACCENT}; }}
QFrame#thumbCard {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px;
}}
QFrame#thumbCard:hover {{ border-color: #b9c6e6; }}
QFrame#thumbCard[checked="true"] {{ border: 2px solid {ACCENT}; background: {ACCENT_SOFT}; }}
QLabel#thumbCaption {{ color: {TEXT_SUB}; font-size: 11px; }}
QLabel#thumbCaptionWarn {{ color: #b7791f; font-size: 11px; }}
QPushButton#mini {{ padding: 3px 4px; min-height: 16px; font-size: 12px; }}
QLabel#viewerCanvas {{ background: #1f2430; border-radius: 8px; color: #c9cdd8; }}
QLabel#statNum {{ font-size: 24px; font-weight: 700; }}
QLineEdit#searchBox {{ padding: 7px 12px; font-size: 14px; border-radius: 8px; }}
QPushButton#thumbBtn {{ border: none; background: #f4f6fa; border-radius: 6px; padding: 0; }}
QPushButton#thumbBtn:hover {{ background: {ACCENT_SOFT}; }}
QListWidget#personList::item {{ padding: 7px 8px; border-radius: 6px; }}
QTableWidget {{ alternate-background-color: #fafbfd; }}
QFrame#actionBar {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px;
}}

/* ---------- 按钮 ---------- */
QPushButton {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 5px 14px;
    min-height: 18px;
}}
QPushButton:hover {{ background: #f2f5fb; border-color: #c9cfdb; }}
QPushButton:pressed {{ background: {ACCENT_SOFT}; }}
QPushButton:disabled {{ color: {TEXT_MUTED}; background: #f3f4f7; }}
QPushButton:default, QPushButton[variant="primary"] {{
    background: {ACCENT}; color: white; border-color: {ACCENT}; font-weight: 600;
    padding: 6px 18px;
}}
QPushButton:default:hover, QPushButton[variant="primary"]:hover {{ background: {ACCENT_HOVER}; }}
QPushButton[variant="primary"]:disabled {{ background: #a9bdec; border-color: #a9bdec; color: #eef2fc; }}
QPushButton[variant="danger"] {{ color: {DANGER}; }}
QPushButton[variant="danger"]:hover {{ background: #fdf0f0; border-color: #efc4c4; }}

/* ---------- 输入类 ---------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px 8px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {ACCENT};
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 6px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {ACCENT};
}}

/* ---------- 分组框（卡片） ---------- */
QGroupBox {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 10px;
    margin-top: 12px;
    padding: 8px 6px 6px 6px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: {TEXT};
    font-weight: 600;
}}

/* ---------- 列表 / 表格 ---------- */
QListWidget, QTreeWidget, QTableWidget, QPlainTextEdit, QTextEdit {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QListWidget::item {{ padding: 4px 6px; }}
QListWidget::item:selected {{
    background: {ACCENT_SOFT};
    color: {ACCENT};
    border-radius: 4px;
}}
QTableWidget {{ gridline-color: #eef0f5; }}
QHeaderView::section {{
    background: #f2f4f8;
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px 8px;
    font-weight: 600;
}}
QTableWidget::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}

/* ---------- 进度条 ---------- */
QProgressBar {{
    background: #eceef3;
    border: none;
    border-radius: 4px;
    text-align: center;
    font-size: 11px;
    color: {TEXT};
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}

/* ---------- 滚动条 ---------- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: #c9cdd8; border-radius: 4px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: #aab0c0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: #c9cdd8; border-radius: 4px; min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{ background: #aab0c0; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---------- 其他 ---------- */
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; }}
QToolTip {{
    background: {CARD}; color: {TEXT};
    border: 1px solid {BORDER}; border-radius: 4px; padding: 4px 6px;
}}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 12px; }}
QSplitter::handle:vertical {{ height: 12px; }}
QSplitter::handle:hover {{ background: #e6eaf3; border-radius: 3px; }}
QStatusBar {{ background: {CARD}; border-top: 1px solid {BORDER}; }}
"""


def apply_theme(app):
    app.setStyleSheet(APP_QSS)
