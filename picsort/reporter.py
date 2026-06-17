# -*- coding: utf-8 -*-
"""产物：report.csv / unreadable.txt / README_产物说明.txt / 摘要。"""
import os, csv, datetime
from .models import FileResult


class Reporter:
    def __init__(self, out: str):
        self.out = out
        os.makedirs(out, exist_ok=True)
        self.report_path = os.path.join(out, "report.csv")
        self.unread_path = os.path.join(out, "unreadable.txt")
        new = (not os.path.exists(self.report_path)) or os.path.getsize(self.report_path) == 0
        self._rf = open(self.report_path, 'a', encoding='utf-8-sig', newline='')
        self._w = csv.writer(self._rf)
        if new:
            self._w.writerow(['源路径', '归属', '分类', '人物', '相似度', '年份', '目标路径', '依据'])
        self._uf = None

    def row(self, fr: FileResult):
        self._w.writerow([fr.src, fr.status, fr.category, fr.person,
                          ("%.2f" % fr.sim) if fr.sim else "", fr.year, fr.dst, fr.note])
        self._rf.flush()

    def unreadable(self, src, reason):
        if self._uf is None:
            self._uf = open(self.unread_path, 'a', encoding='utf-8')
        self._uf.write("%s\t%s\n" % (src, reason)); self._uf.flush()

    def finalize(self, summary: dict):
        readme = os.path.join(self.out, "README_产物说明.txt")
        lines = []
        lines.append("PicSort 整理结果说明  生成于 %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
        lines.append("")
        lines.append("文件夹含义：")
        lines.append("  自己/        —— 识别为本人的单人照（按年份分）")
        lines.append("  合照/        —— 含 2 人及以上的合影（按年份分）")
        lines.append("  人物/<姓名>/ —— 识别为某位已登记人物的单人照（按年份分）")
        lines.append("  其他人/      —— 有人脸但未匹配任何登记人物（按年份分）")
        lines.append("  风景/        —— 无人脸的实景照（按年份分）")
        lines.append("  聊天记录/    —— 微信/QQ 等聊天截图")
        lines.append("  屏幕截图/    —— 其它截图")
        lines.append("  表情包/      —— 表情/贴纸/gif")
        lines.append("  其他/        —— 食物/物品/文档等")
        lines.append("")
        lines.append("本次统计：")
        for k, v in summary.items():
            lines.append("  %s: %s" % (k, v))
        lines.append("")
        lines.append("说明：源文件未被修改/删除；report.csv 为逐文件明细；unreadable.txt 为无法读取的损坏文件。")
        with open(readme, 'w', encoding='utf-8') as f:
            f.write("\n".join(lines))

    def close(self):
        for fh in (self._rf, self._uf):
            if fh:
                try: fh.close()
                except Exception: pass
