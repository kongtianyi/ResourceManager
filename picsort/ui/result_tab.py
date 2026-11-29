# -*- coding: utf-8 -*-
"""结果页签：摘要（表格） + 打开产物 + 重复照片清单。"""
import os, sys, csv, subprocess
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QHeaderView,
                               QAbstractItemView, QMessageBox)
from .widgets import page_layout, primary, card

# 摘要里的"运行统计"键（其余键视为分类计数）
_RUN_KEYS = ("总候选", "新增", "跳过", "失败", "已取消")


def _open(path):
    if not path or not os.path.exists(path):
        return
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


class ResultTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        v, self.header = page_layout(self, "整理结果", "最近一次整理任务的统计。")
        b1 = primary(QPushButton("打开输出目录")); b1.clicked.connect(lambda: _open(self.state.cfg.output))
        self.header.add_action(b1)

        # 运行统计：一排数字卡片
        self.stats_row = QHBoxLayout(); self.stats_row.setSpacing(12)
        self.stat_labels = {}
        for k in _RUN_KEYS:
            f, fv = card()
            num = QLabel("—"); num.setObjectName("statNum")
            cap = QLabel(k); cap.setObjectName("hint")
            fv.addWidget(num); fv.addWidget(cap)
            self.stats_row.addWidget(f, 1)
            self.stat_labels[k] = num
        v.addLayout(self.stats_row)

        self.lbl = QLabel("还没有运行结果。到左侧「整理任务」开始一次整理。")
        self.lbl.setObjectName("hint"); self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)

        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["分类", "数量"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        v.addWidget(self.table, 1)

        h = QHBoxLayout(); h.setSpacing(8)
        b2 = QPushButton("打开 report.csv"); b2.clicked.connect(lambda: _open(os.path.join(self.state.cfg.output, "report.csv")))
        b3 = QPushButton("打开 unreadable.txt"); b3.clicked.connect(lambda: _open(os.path.join(self.state.cfg.output, "unreadable.txt")))
        b4 = QPushButton("导出重复照片清单"); b4.clicked.connect(self.export_duplicates)
        h.addWidget(b2); h.addWidget(b3); h.addWidget(b4); h.addStretch(1)
        v.addLayout(h)

    def export_duplicates(self):
        """从台账导出内容重复（同哈希多路径）的源文件清单，辅助手动清理。"""
        out = self.state.cfg.output
        lp = os.path.join(out or "", ".picsort_ledger.db")
        if not out or not os.path.exists(lp):
            QMessageBox.information(self, "没有台账", "请先跑一次整理任务。"); return
        from ..ledger import Ledger
        led = Ledger(lp)
        try:
            dups = led.duplicates()
        finally:
            led.close()
        if not dups:
            QMessageBox.information(self, "没有重复", "台账中未发现内容重复的源文件。"); return
        p = os.path.join(out, "duplicates.csv")
        with open(p, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(["内容哈希", "重复数", "源路径"])
            for h, srcs in dups:
                for s in srcs:
                    w.writerow([h, len(srcs), s])
        n_files = sum(len(s) for _h, s in dups)
        QMessageBox.information(self, "已导出",
                                "共 %d 组重复、涉及 %d 个文件。\n已写入 %s（保留每组 1 个即可）。"
                                % (len(dups), n_files, p))
        _open(p)

    def show_summary(self, summary: dict):
        self.table.setRowCount(0)
        if "error" in summary:
            self.lbl.setText("运行出错：%s" % summary["error"])
            return
        run_items = [(k, summary[k]) for k in _RUN_KEYS if k in summary]
        def _num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return -1.0
        cat_items = sorted(((k, v) for k, v in summary.items()
                            if k not in _RUN_KEYS and k != "error"),
                           key=lambda kv: (-_num(kv[1]), kv[0]))
        for k, lab in self.stat_labels.items():
            lab.setText(str(summary.get(k, "—")))
        self.lbl.setText("" if run_items else "（无数据）")
        for k, v in cat_items:
            row = self.table.rowCount(); self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(str(k)))
            self.table.setItem(row, 1, QTableWidgetItem(str(v)))
