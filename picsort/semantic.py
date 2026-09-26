# -*- coding: utf-8 -*-
"""语义找图的向量库：CLIP 图像向量入 SQLite（float16 BLOB），文本查询按余弦取 top-K。

与统一资源索引共用同一个 db 文件（独立表 clip_vecs），增量规则同其他模块：
path+size+mtime 未变则跳过。万张图约 10MB 向量，整表载入内存检索即可（<50ms）。
"""
import os
import sqlite3
import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS clip_vecs(
    path   TEXT PRIMARY KEY,
    size   INTEGER,
    mtime  REAL,
    dim    INTEGER,
    vec    BLOB
);
"""


class SemanticStore:
    def __init__(self, db_path):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    # ---------- 增量 ----------
    def needs(self, path, size, mtime):
        row = self.conn.execute(
            "SELECT size, mtime FROM clip_vecs WHERE path=?", (path,)).fetchone()
        return not (row and row[0] == size and abs((row[1] or 0) - mtime) < 1e-6)

    def upsert(self, path, size, mtime, vec):
        v = np.asarray(vec, dtype=np.float32).ravel()
        n = float(np.linalg.norm(v))
        if n > 0:
            v = v / n
        self.conn.execute(
            "INSERT OR REPLACE INTO clip_vecs(path,size,mtime,dim,vec) VALUES(?,?,?,?,?)",
            (path, size, mtime, int(v.shape[0]), v.astype(np.float16).tobytes()))
        self.conn.commit()

    def remove_missing(self):
        """清掉源文件已不存在的向量，返回清除数。"""
        gone = [r[0] for r in self.conn.execute("SELECT path FROM clip_vecs")
                if not os.path.exists(r[0])]
        for p in gone:
            self.conn.execute("DELETE FROM clip_vecs WHERE path=?", (p,))
        self.conn.commit()
        return len(gone)

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM clip_vecs").fetchone()[0]

    # ---------- 检索 ----------
    def search(self, qvec, top_k=60):
        """qvec: 已归一化查询向量。返回 [(path, score)] 按相似度降序。"""
        rows = self.conn.execute("SELECT path, dim, vec FROM clip_vecs").fetchall()
        if not rows:
            return []
        q = np.asarray(qvec, dtype=np.float32).ravel()
        n = float(np.linalg.norm(q))
        if n > 0:
            q = q / n
        paths, mats = [], []
        for p, dim, blob in rows:
            v = np.frombuffer(blob, dtype=np.float16).astype(np.float32)
            if v.shape[0] != q.shape[0]:
                continue
            paths.append(p); mats.append(v)
        if not paths:
            return []
        M = np.vstack(mats)
        sims = M @ q
        k = min(int(top_k), len(paths))
        idx = np.argpartition(-sims, k - 1)[:k]
        idx = idx[np.argsort(-sims[idx])]
        return [(paths[i], float(sims[i])) for i in idx]
