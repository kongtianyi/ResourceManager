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

来源（source）：同一个文件可以有多份文本，按来源各存一行资产、各自增量——
视频既有语音转写（asr）又有画面文字（ocr）时互不覆盖。唯一键是 (path, source)。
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

# 文本来源
SRC_ASR = "asr"      # 语音转写（音频 / 视频音轨）
SRC_OCR = "ocr"      # 画面文字（图片 / 视频帧）
SRC_DOC = "doc"      # 文档抽取
_DEFAULT_SRC = {KIND_AUDIO: SRC_ASR, KIND_VIDEO: SRC_ASR, KIND_IMAGE: SRC_OCR, KIND_DOC: SRC_DOC}


def default_source(kind):
    return _DEFAULT_SRC.get(kind, "")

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


_ASSETS_DDL = """
CREATE TABLE IF NOT EXISTS {name}(
    id          INTEGER PRIMARY KEY,
    path        TEXT,
    source      TEXT NOT NULL DEFAULT '',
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
    updated_at  TEXT,
    UNIQUE(path, source)
);
"""

_ASSET_COLS = ("id, path, source, name, kind, size, mtime, hash, duration, width, height, "
               "language, status, n_units, transcript, updated_at")

SCHEMA = _ASSETS_DDL.format(name="assets") + """
CREATE INDEX IF NOT EXISTS idx_assets_path ON assets(path);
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
    """source：写入方（各流水线）传自己的来源，增量判断与覆盖只作用于该来源；
    只读方（搜索）可不传，此时按路径查任意来源。"""

    def __init__(self, db_path, logger=None, source=None):
        self.db_path = db_path
        self.log = logger
        self.source = source
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.fts = False
        self._init_db()

    def _init_db(self):
        self._migrate_source()
        self.conn.executescript(SCHEMA)
        self.fts = self._try_init_fts()
        self.conn.commit()

    def _migrate_source(self):
        """旧库（path 唯一、无 source 列）→ 新结构；保留 id，units 关联不变。"""
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(assets)")]
        if not cols or "source" in cols:
            return
        old = [c for c in _ASSET_COLS.split(", ") if c != "source" and c in cols]
        self.conn.executescript(_ASSETS_DDL.format(name="assets_v2"))
        self.conn.execute(
            "INSERT INTO assets_v2(%s, source) SELECT %s, CASE kind "
            "WHEN 'image' THEN 'ocr' WHEN 'doc' THEN 'doc' "
            "WHEN 'audio' THEN 'asr' WHEN 'video' THEN 'asr' ELSE '' END FROM assets"
            % (", ".join(old), ", ".join(old)))
        self.conn.execute("DROP TABLE assets")
        self.conn.execute("ALTER TABLE assets_v2 RENAME TO assets")
        self.conn.commit()
        if self.log:
            self.log.info("统一索引已升级：支持同一文件按来源（语音/画面/文档）分别保存。")

    def _try_init_fts(self):
        existed = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='unit_fts'").fetchone() is not None
        for tok in ("tokenize='trigram'", None):
            try:
                sql = ("CREATE VIRTUAL TABLE IF NOT EXISTS unit_fts USING fts5("
                       "ntext, content='units', content_rowid='id'"
                       + ((", " + tok) if tok else "") + ")")
                self.conn.execute(sql)
                if not existed and self.conn.execute("SELECT 1 FROM units LIMIT 1").fetchone():
                    # 新建的全文索引不含已有文本（例如老库无 FTS），整表补建一次
                    self.conn.execute("INSERT INTO unit_fts(unit_fts) VALUES('rebuild')")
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

    # ---------- 来源作用域 ----------
    def _src_clause(self, source=None):
        src = source if source is not None else self.source
        return ("", []) if src is None else (" AND source=?", [src])

    # ---------- 增量 ----------
    def get_asset(self, path, source=None):
        sc, sa = self._src_clause(source)
        return self.conn.execute("SELECT * FROM assets WHERE path=?" + sc + " LIMIT 1",
                                 [path] + sa).fetchone()

    def find_by_hash(self, h):
        sc, sa = self._src_clause()
        return self.conn.execute(
            "SELECT * FROM assets WHERE hash=? AND status='done'" + sc + " LIMIT 1",
            [h] + sa).fetchone()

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
        self._delete_path(path, src["source"])
        self.conn.execute(
            "UPDATE assets SET path=?, name=?, size=?, mtime=?, updated_at=? WHERE id=?",
            (path, name, size, mtime, now, src["id"]))
        self.conn.commit()
        return True

    # ---------- 写入 ----------
    def _delete_path(self, path, source=None):
        """删除该路径在当前来源下的资产；未限定来源时删除全部来源。"""
        sc, sa = self._src_clause(source)
        for r in self.conn.execute("SELECT id FROM assets WHERE path=?" + sc,
                                   [path] + sa).fetchall():
            self._delete_id(r["id"])

    def _delete_id(self, aid):
        if self.fts:
            seg_ids = [r["id"] for r in self.conn.execute(
                "SELECT id FROM units WHERE asset_id=?", (aid,))]
            self.conn.executemany(
                "INSERT INTO unit_fts(unit_fts, rowid, ntext) VALUES('delete', ?, "
                "(SELECT ntext FROM units WHERE id=?))", [(i, i) for i in seg_ids])
        self.conn.execute("DELETE FROM units WHERE asset_id=?", (aid,))
        self.conn.execute("DELETE FROM assets WHERE id=?", (aid,))

    def _write_source(self, kind):
        return self.source if self.source is not None else default_source(kind)

    def upsert_asset(self, path, name, size, mtime, h, kind, units,
                     duration=0.0, width=0, height=0, language="",
                     status="done", transcript=""):
        src = self._write_source(kind)
        self._delete_path(path, src)
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        cur = self.conn.execute(
            "INSERT INTO assets(path,source,name,kind,size,mtime,hash,duration,width,height,"
            "language,status,n_units,transcript,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (path, src, name, kind, size, mtime, h, duration, width, height,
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
        src = self._write_source(kind)
        self._delete_path(path, src)
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self.conn.execute(
            "INSERT INTO assets(path,source,name,kind,size,mtime,hash,duration,width,height,"
            "language,status,n_units,transcript,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (path, src, name, kind, size, mtime, h, 0.0, 0, 0, "", status, 0, note, now))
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
            "SELECT a.path AS path, MIN(a.name) AS name, MIN(a.kind) AS kind FROM assets a "
            "WHERE a.status='done'" + kc + " GROUP BY a.path", kargs)
        out = []
        for r in cur:
            nn = normalize_text(r["name"])
            if all(t in nn for t in terms):
                out.append({"path": r["path"], "name": r["name"], "kind": r["kind"],
                            "t_start": None, "t_end": None, "x": None, "y": None,
                            "w": None, "h": None, "text": "（文件名命中）",
                            "score": 0.0, "source": "", "name_hit": True})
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
             "u.text AS text, u.score AS score, a.source AS source")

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
        return [r["path"] for r in self.conn.execute("SELECT DISTINCT path FROM assets")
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
        ids = [r["id"] for r in self.conn.execute("SELECT id FROM assets WHERE status!='done'")]
        for i in ids:                      # 按行删：同一文件另一来源的成功记录保留
            self._delete_id(i)
        self.conn.commit()
        return len(ids)

    # ---------- 统计 ----------
    def stats(self):
        c = self.conn.execute
        def n(sql, *a):
            return c(sql, a).fetchone()[0]
        return {
            "assets": n("SELECT COUNT(DISTINCT path) FROM assets WHERE status='done'"),
            "audio": n("SELECT COUNT(DISTINCT path) FROM assets WHERE status='done' "
                       "AND kind IN('audio','video')"),
            "asr": n("SELECT COUNT(*) FROM assets WHERE status='done' AND source='asr'"),
            "video_ocr": n("SELECT COUNT(*) FROM assets WHERE status='done' "
                           "AND kind='video' AND source='ocr'"),
            "image": n("SELECT COUNT(*) FROM assets WHERE status='done' AND kind='image'"),
            "doc": n("SELECT COUNT(*) FROM assets WHERE status='done' AND kind='doc'"),
            "units": n("SELECT COUNT(*) FROM units"),
            "duration": float(n("SELECT COALESCE(SUM(duration),0) FROM assets "
                                "WHERE status='done' AND source='asr'")),
            "fails": n("SELECT COUNT(*) FROM assets WHERE status!='done'"),
            "fts": self.fts,
        }
