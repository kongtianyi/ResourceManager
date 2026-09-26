# -*- coding: utf-8 -*-
"""统一资源索引：把音频/视频/图片都抽象成 assets + units，支持跨模态关键字搜索。

归一化（两层含义）：
1) 结构归一化：不同模态共用同一张 units 表。
   - 文本单元 `text` 是可搜索片段；
   - 定位符按模态二选一：音视频用时间戳 t_start/t_end；图片用区域框 x/y/w/h；
   - 都可空，于是同一套表与搜索逻辑覆盖全部类型。
2) 文本归一化：入库与查询都做 NFKC + casefold + 空白压缩，
   另存归一化文本 `ntext` 供匹配（全角/半角、大小写、字符变体统一），原文 `text` 供展示。

搜索：trigram FTS5（>=3 字符词，快）；含 <3 字符词（如中文两字词）走 ntext 上的 LIKE。
"""
import os
import re
import sqlite3
import time
import unicodedata


# 资产类型
KIND_AUDIO = "audio"
KIND_VIDEO = "video"
KIND_IMAGE = "image"
KIND_DOC = "doc"

_WS = re.compile(r"\s+")


def normalize_text(s):
    """NFKC 统一全角/半角与字符变体，casefold 折叠大小写，压缩空白。"""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.casefold()
    return _WS.sub(" ", s).strip()


class Unit:
    """一个可搜索文本单元。音视频用 (t_start,t_end)，图片用 (x,y,w,h)。"""
    __slots__ = ("text", "t_start", "t_end", "x", "y", "w", "h", "score")

    def __init__(self, text, t_start=None, t_end=None,
                 x=None, y=None, w=None, h=None, score=0.0):
        self.text = (text or "").strip()
        self.t_start = t_start
        self.t_end = t_end
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.score = float(score or 0.0)

    @classmethod
    def from_time(cls, start, end, text, score=0.0):
        return cls(text, t_start=float(start), t_end=float(end), score=score)

    @classmethod
    def from_bbox(cls, x, y, w, h, text, score=0.0):
        return cls(text, x=float(x), y=float(y), w=float(w), h=float(h), score=score)


SCHEMA = """
CREATE TABLE IF NOT EXISTS assets(
    id          INTEGER PRIMARY KEY,
    path        TEXT UNIQUE,
    name        TEXT,
    kind        TEXT,
    size        INTEGER,
    mtime       REAL,
    hash        TEXT,
    duration    REAL,
    width       INTEGER,
    height      INTEGER,
    language    TEXT,
    status      TEXT,
    n_units     INTEGER,
    transcript  TEXT,
    updated_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_assets_hash ON assets(hash);
CREATE INDEX IF NOT EXISTS idx_assets_kind ON assets(kind);
CREATE TABLE IF NOT EXISTS units(
    id        INTEGER PRIMARY KEY,
    asset_id  INTEGER,
    idx       INTEGER,
    t_start   REAL,
    t_end     REAL,
    x         REAL,
    y         REAL,
    w         REAL,
    h         REAL,
    text      TEXT,
    ntext     TEXT,
    score     REAL
);
CREATE INDEX IF NOT EXISTS idx_units_asset ON units(asset_id);
"""


class ResourceIndex:
    def __init__(self, db_path, logger=None):
        self.db_path = db_path
        self.log = logger
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.fts = False
        self._init_db()

    def _init_db(self):
        self.conn.executescript(SCHEMA)
        self.fts = self._try_init_fts()
        self.conn.commit()

    def _try_init_fts(self):
        for tok in ("tokenize='trigram'", None):
            try:
                sql = ("CREATE VIRTUAL TABLE IF NOT EXISTS unit_fts USING fts5("
                       "ntext, content='units', content_rowid='id'"
                       + ((", " + tok) if tok else "") + ")")
                self.conn.execute(sql)
                return True
            except sqlite3.OperationalError:
                continue
        if self.log:
            self.log.warn("当前 SQLite 不支持 FTS5，搜索将使用 LIKE 兜底。")
        return False

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    # ---------- 增量 ----------
    def get_asset(self, path):
        return self.conn.execute("SELECT * FROM assets WHERE path=?", (path,)).fetchone()

    def find_by_hash(self, h):
        return self.conn.execute(
            "SELECT * FROM assets WHERE hash=? AND status='done' LIMIT 1", (h,)).fetchone()

    def needs_process(self, path, size, mtime, overwrite=False):
        if overwrite:
            return True, "overwrite"
        row = self.get_asset(path)
        if row and row["status"] == "done" and row["size"] == size \
                and abs((row["mtime"] or 0) - mtime) < 1e-6:
            return False, "unchanged"
        return True, ("changed" if row else "new")

    def relink_if_moved(self, path, name, size, mtime, h):
        src = self.find_by_hash(h)
        if not src or src["path"] == path:
            return False
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self._delete_path(path)
        self.conn.execute(
            "UPDATE assets SET path=?, name=?, size=?, mtime=?, updated_at=? WHERE id=?",
            (path, name, size, mtime, now, src["id"]))
        self.conn.commit()
        return True

    # ---------- 写入 ----------
    def _delete_path(self, path):
        row = self.get_asset(path)
        if not row:
            return
        aid = row["id"]
        if self.fts:
            seg_ids = [r["id"] for r in self.conn.execute(
                "SELECT id FROM units WHERE asset_id=?", (aid,))]
            self.conn.executemany(
                "INSERT INTO unit_fts(unit_fts, rowid, ntext) VALUES('delete', ?, "
                "(SELECT ntext FROM units WHERE id=?))", [(i, i) for i in seg_ids])
        self.conn.execute("DELETE FROM units WHERE asset_id=?", (aid,))
        self.conn.execute("DELETE FROM assets WHERE id=?", (aid,))

    def upsert_asset(self, path, name, size, mtime, h, kind, units,
                     duration=0.0, width=0, height=0, language="",
                     status="done", transcript=""):
        self._delete_path(path)
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        cur = self.conn.execute(
            "INSERT INTO assets(path,name,kind,size,mtime,hash,duration,width,height,"
            "language,status,n_units,transcript,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (path, name, kind, size, mtime, h, duration, width, height,
             language, status, len(units), transcript, now))
        aid = cur.lastrowid
        rows = [(aid, i, u.t_start, u.t_end, u.x, u.y, u.w, u.h,
                 u.text, normalize_text(u.text), u.score)
                for i, u in enumerate(units)]
        self.conn.executemany(
            "INSERT INTO units(asset_id,idx,t_start,t_end,x,y,w,h,text,ntext,score) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
        if self.fts:
            ids = [r["id"] for r in self.conn.execute(
                "SELECT id FROM units WHERE asset_id=? ORDER BY idx", (aid,))]
            self.conn.executemany(
                "INSERT INTO unit_fts(rowid, ntext) VALUES(?, ?)",
                list(zip(ids, [normalize_text(u.text) for u in units])))
        self.conn.commit()
        return aid

    def mark_status(self, path, name, size, mtime, h, kind, status, note=""):
        self._delete_path(path)
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self.conn.execute(
            "INSERT INTO assets(path,name,kind,size,mtime,hash,duration,width,height,"
            "language,status,n_units,transcript,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (path, name, kind, size, mtime, h, 0.0, 0, 0, "", status, 0, note, now))
        self.conn.commit()

    # ---------- 搜索 ----------
    def search(self, query, kinds=None, limit=300, include_names=True):
        """返回 unit 级命中：dict(path,name,kind,t_start,t_end,x,y,w,h,text,score)。
        kinds: 可选，限定资产类型，如 ['image'] 或 ['audio','video']。
        include_names: 同时按文件名匹配（命中行 name_hit=True，排在最前）。"""
        query = (query or "").strip()
        if not query:
            return []
        terms = [normalize_text(t) for t in query.split()]
        terms = [t for t in terms if t]
        if not terms:
            return []
        short = any(len(t) < 3 for t in terms)
        results = None
        if self.fts and not short:
            results = self._search_fts(terms, kinds, limit)
        if results is None:
            results = self._search_like(terms, kinds, limit)
        if include_names:
            results = self._search_names(terms, kinds) + results
        return results

    def _search_names(self, terms, kinds, limit=100):
        """按文件名匹配（归一化后包含全部词）。"""
        kc, kargs = self._kind_clause(kinds)
        cur = self.conn.execute(
            "SELECT a.path AS path, a.name AS name, a.kind AS kind FROM assets a "
            "WHERE a.status='done'" + kc, kargs)
        out = []
        for r in cur:
            nn = normalize_text(r["name"])
            if all(t in nn for t in terms):
                out.append({"path": r["path"], "name": r["name"], "kind": r["kind"],
                            "t_start": None, "t_end": None, "x": None, "y": None,
                            "w": None, "h": None, "text": "（文件名命中）",
                            "score": 0.0, "name_hit": True})
                if len(out) >= limit:
                    break
        return out

    @staticmethod
    def _kind_clause(kinds):
        if not kinds:
            return "", []
        ph = ",".join(["?"] * len(kinds))
        return " AND a.kind IN (%s)" % ph, list(kinds)

    _COLS = ("a.path AS path, a.name AS name, a.kind AS kind, "
             "u.t_start AS t_start, u.t_end AS t_end, "
             "u.x AS x, u.y AS y, u.w AS w, u.h AS h, "
             "u.text AS text, u.score AS score")

    def _search_fts(self, terms, kinds, limit):
        try:
            match = " AND ".join('"%s"' % t.replace('"', '""') for t in terms)
            kc, kargs = self._kind_clause(kinds)
            cur = self.conn.execute(
                "SELECT " + self._COLS + " FROM unit_fts "
                "JOIN units u ON u.id = unit_fts.rowid "
                "JOIN assets a ON a.id = u.asset_id "
                "WHERE unit_fts MATCH ?" + kc +
                " ORDER BY a.name, u.t_start, u.y LIMIT ?",
                [match] + kargs + [limit])
            return [dict(r) for r in cur.fetchall()]
        except sqlite3.OperationalError:
            return None

    def _search_like(self, terms, kinds, limit):
        where = " AND ".join(["u.ntext LIKE ?"] * len(terms))
        kc, kargs = self._kind_clause(kinds)
        args = ["%%%s%%" % t for t in terms] + kargs + [limit]
        cur = self.conn.execute(
            "SELECT " + self._COLS + " FROM units u "
            "JOIN assets a ON a.id = u.asset_id "
            "WHERE " + where + kc +
            " ORDER BY a.name, u.t_start, u.y LIMIT ?", args)
        return [dict(r) for r in cur.fetchall()]

    # ---------- 维护 ----------
    def missing_paths(self):
        """索引里源文件已不存在的路径列表。"""
        return [r["path"] for r in self.conn.execute("SELECT path FROM assets")
                if not os.path.exists(r["path"])]

    def purge_paths(self, paths):
        """删除给定路径的资产及其文本单元，返回删除数。"""
        n = 0
        for p in paths:
            if self.get_asset(p) is not None:
                self._delete_path(p); n += 1
        self.conn.commit()
        return n

    def failed_paths(self):
        """状态非 done 的资产（识别失败/无内容），供重试前清除。"""
        return [(r["path"], r["status"], r["transcript"]) for r in self.conn.execute(
            "SELECT path, status, transcript FROM assets WHERE status!='done'")]

    def reset_failed(self):
        """清除失败/空记录，下次运行会重新处理这些文件。返回清除数。"""
        ps = [p for p, _s, _n in self.failed_paths()]
        for p in ps:
            self._delete_path(p)
        self.conn.commit()
        return len(ps)

    # ---------- 统计 ----------
    def stats(self):
        c = self.conn.execute
        def n(sql, *a):
            return c(sql, a).fetchone()[0]
        return {
            "assets": n("SELECT COUNT(*) FROM assets WHERE status='done'"),
            "audio": n("SELECT COUNT(*) FROM assets WHERE status='done' AND kind IN('audio','video')"),
            "image": n("SELECT COUNT(*) FROM assets WHERE status='done' AND kind='image'"),
            "doc": n("SELECT COUNT(*) FROM assets WHERE status='done' AND kind='doc'"),
            "units": n("SELECT COUNT(*) FROM units"),
            "duration": float(n("SELECT COALESCE(SUM(duration),0) FROM assets WHERE status='done'")),
            "fails": n("SELECT COUNT(*) FROM assets WHERE status!='done'"),
            "fts": self.fts,
        }
