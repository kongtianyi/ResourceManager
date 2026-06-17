# -*- coding: utf-8 -*-
"""增量台账（SQLite）。以内容哈希为身份；path+size+mtime 做快路径。"""
import os, sqlite3, datetime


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

    def close(self):
        try: self.conn.close()
        except Exception: pass
