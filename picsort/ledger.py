# -*- coding: utf-8 -*-
"""增量台账（SQLite）。以内容哈希为身份；path+size+mtime 做快路径。"""
import os, sqlite3, datetime
from .models import ST_NEW


class Ledger:
    def __init__(self, path: str):
        self.path = path
        first = not os.path.exists(path)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self._init()

    def _init(self):
        c = self.conn
        c.execute("""CREATE TABLE IF NOT EXISTS files(
            hash TEXT PRIMARY KEY, src TEXT, size INTEGER, mtime REAL,
            category TEXT, person TEXT, year TEXT, dst TEXT,
            status TEXT, processed_at TEXT)""")
        c.execute("""CREATE TABLE IF NOT EXISTS pathcache(
            src TEXT PRIMARY KEY, size INTEGER, mtime REAL, hash TEXT)""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_files_src ON files(src)")
        c.commit()

    # ---- 快路径 ----
    def fastpath_hit(self, src: str, size: int, mtime: float):
        row = self.conn.execute(
            "SELECT hash FROM pathcache WHERE src=? AND size=? AND mtime=?",
            (src, size, mtime)).fetchone()
        return row[0] if row else None

    def remember_path(self, src: str, size: int, mtime: float, h: str):
        self.conn.execute(
            "INSERT OR REPLACE INTO pathcache(src,size,mtime,hash) VALUES(?,?,?,?)",
            (src, size, mtime, h))
        self.conn.commit()

    # ---- 内容台账 ----
    def get_by_hash(self, h: str):
        return self.conn.execute(
            "SELECT hash,src,size,mtime,category,person,year,dst,status,processed_at "
            "FROM files WHERE hash=?", (h,)).fetchone()

    def add(self, h, src, size, mtime, category, person, year, dst, status):
        self.conn.execute(
            "INSERT OR REPLACE INTO files(hash,src,size,mtime,category,person,year,dst,status,processed_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (h, src, size, mtime, category, person, year, dst, status,
             datetime.datetime.now().isoformat(timespec='seconds')))
        self.conn.execute(
            "INSERT OR REPLACE INTO pathcache(src,size,mtime,hash) VALUES(?,?,?,?)",
            (src, size, mtime, h))
        self.conn.commit()

    # ---- 抽查纠错 / 报告 ----
    def categories(self):
        """台账中出现过的 (category, person) 组合及数量，按数量降序。"""
        return self.conn.execute(
            "SELECT category, person, COUNT(*) FROM files WHERE status=? "
            "GROUP BY category, person ORDER BY COUNT(*) DESC", (ST_NEW,)).fetchall()

    def rows(self, category=None, person=None, limit=200, offset=0):
        """按分类翻页取行（仅新增，即真实整理过的文件）。"""
        sql = ("SELECT hash,src,size,mtime,category,person,year,dst,status,processed_at "
               "FROM files WHERE status=?")
        args = [ST_NEW]
        if category:
            sql += " AND category=?"; args.append(category)
        if person:
            sql += " AND person=?"; args.append(person)
        sql += " ORDER BY processed_at DESC LIMIT ? OFFSET ?"
        args += [int(limit), int(offset)]
        return self.conn.execute(sql, args).fetchall()

    def count_rows(self, category=None, person=None):
        sql = "SELECT COUNT(*) FROM files WHERE status=?"
        args = [ST_NEW]
        if category:
            sql += " AND category=?"; args.append(category)
        if person:
            sql += " AND person=?"; args.append(person)
        return self.conn.execute(sql, args).fetchone()[0]

    def update_class(self, h, category, person, dst):
        """抽查纠错：更新某内容哈希的分类归属与目标路径。"""
        self.conn.execute(
            "UPDATE files SET category=?, person=?, dst=?, processed_at=? WHERE hash=?",
            (category, person, dst,
             datetime.datetime.now().isoformat(timespec='seconds'), h))
        self.conn.commit()

    def duplicates(self):
        """同一内容出现在多个源路径 -> [(hash, [src,...])]，按重复数降序。"""
        rows = self.conn.execute(
            "SELECT hash, src FROM pathcache WHERE hash IN ("
            "SELECT hash FROM pathcache GROUP BY hash HAVING COUNT(*)>1) "
            "ORDER BY hash, src").fetchall()
        out = {}
        for h, s in rows:
            out.setdefault(h, []).append(s)
        return sorted(out.items(), key=lambda kv: -len(kv[1]))

    def close(self):
        try: self.conn.close()
        except Exception: pass
