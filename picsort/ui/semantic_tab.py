# -*- coding: utf-8 -*-
"""语义找图页签：CLIP 图像向量建索引 → 用自然语言描述找图（如 "sunset over the sea"）。

提示：CLIP(ViT-B-32, laion2b) 对英文描述效果最好；中文可用但建议附英文关键词。
"""
import os
import sys
import subprocess
import traceback
from PySide6.QtCore import QThread, Signal, Qt, QSize
from PySide6.QtGui import QPixmap, QImageReader, QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QLineEdit, QFileDialog, QListWidget, QComboBox,
                               QProgressBar, QMessageBox, QListWidgetItem, QListView)
from ..models import IMG_EXT, DEFAULT_EXCLUDE
from ..semantic import SemanticStore


def _scan_images(dirs, exclude):
    excl = set(exclude or [])
    out = []
    for root in dirs:
        if not root or not os.path.isdir(root):
            continue
        for dp, dn, fns in os.walk(root):
            dn[:] = [d for d in dn if d not in excl]
            for fn in fns:
                if os.path.splitext(fn)[1].lower() in IMG_EXT:
                    out.append(os.path.join(dp, fn))
    out.sort()
    return out


class IndexWorker(QThread):
    sig_prog = Signal(int, int, str)
    sig_done = Signal(dict)
    sig_err = Signal(str)

    def __init__(self, dirs, db_path, device):
        super().__init__()
        self.dirs = dirs
        self.db_path = db_path
        self.device = device
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        store = None
        try:
            from ..scene_engine import SceneEngine
            from ..decoder import open_image
            store = SemanticStore(self.db_path)
            se = SceneEngine(self.device)
            se.load()
            paths = _scan_images(self.dirs, DEFAULT_EXCLUDE)
            total = len(paths)
            done = skip = fail = 0
            for i, p in enumerate(paths):
                if self._stop:
                    break
                try:
                    st = os.stat(p)
                except OSError:
                    fail += 1; continue
                if not store.needs(p, st.st_size, st.st_mtime):
                    skip += 1
                else:
                    try:
                        vec = se.embed_image(open_image(p))
                        if vec is None:
                            fail += 1
                        else:
                            store.upsert(p, st.st_size, st.st_mtime, vec)
                            done += 1
                    except Exception:
                        fail += 1
                if i % 5 == 0 or i == total - 1:
                    self.sig_prog.emit(i + 1, total, os.path.basename(p))
            gone = store.remove_missing()
            self.sig_done.emit({"done": done, "skip": skip, "fail": fail,
                                "gone": gone, "count": store.count()})
        except Exception:
            self.sig_err.emit(traceback.format_exc())
        finally:
            if store is not None:
                store.close()


class SearchWorker(QThread):
    """文本编码也可能触发模型加载，放线程里避免卡 UI。"""
    sig_done = Signal(object)
    sig_err = Signal(str)

    def __init__(self, query, db_path, device, top_k):
        super().__init__()
        self.query = query
        self.db_path = db_path
        self.device = device
        self.top_k = top_k

    def run(self):
        store = None
        try:
            from ..scene_engine import SceneEngine
            se = SceneEngine(self.device)
            se.load()
            q = se.embed_text(self.query)
            if q is None:
                self.sig_err.emit("查询编码失败（CLIP 未就绪）。"); return
            store = SemanticStore(self.db_path)
            self.sig_done.emit(store.search(q, top_k=self.top_k))
        except Exception:
            self.sig_err.emit(traceback.format_exc())
        finally:
            if store is not None:
                store.close()


class SemanticTab(QWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.db_path = os.path.join(state.data_dir, "semantic_vecs.db")
        self.worker = None
        self.searcher = None
        self.results = []
        self._build()
        self._refresh_count()

    def _build(self):
        v = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("图库目录："))
        self.lst_dirs = QListWidget(); self.lst_dirs.setMaximumHeight(64)
        top.addWidget(self.lst_dirs, 1)
        col = QVBoxLayout()
        b_add = QPushButton("添加…"); b_add.clicked.connect(self._add_dir); col.addWidget(b_add)
        b_del = QPushButton("移除"); b_del.clicked.connect(self._del_dir); col.addWidget(b_del)
        top.addLayout(col)
        self.b_index = QPushButton("① 建立/更新语义索引")
        self.b_index.clicked.connect(self._start_index)
        top.addWidget(self.b_index)
        v.addLayout(top)

        self.pbar = QProgressBar(); v.addWidget(self.pbar)
        self.lbl = QLabel("先对图库建一次索引（增量，改动过的才重算）；之后用一句话描述找图。"
                          "英文描述效果最好，如 sunset over the sea / cat on sofa / birthday cake。")
        self.lbl.setWordWrap(True); v.addWidget(self.lbl)

        row = QHBoxLayout()
        self.ed = QLineEdit(); self.ed.setPlaceholderText("② 描述你要找的画面（建议英文，回车搜索）")
        self.ed.returnPressed.connect(self._search)
        row.addWidget(self.ed, 1)
        self.cmb_k = QComboBox()
        for k in (30, 60, 120):
            self.cmb_k.addItem("Top %d" % k, k)
        self.cmb_k.setCurrentIndex(1)
        row.addWidget(self.cmb_k)
        b_go = QPushButton("🔍 找图"); b_go.clicked.connect(self._search)
        row.addWidget(b_go)
        v.addLayout(row)

        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(144, 144))
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setSpacing(8)
        self.grid.itemDoubleClicked.connect(self._open_item)
        v.addWidget(self.grid, 1)

    # ---------- 目录 ----------
    def _add_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择图库目录")
        if d and not any(self.lst_dirs.item(i).text() == d for i in range(self.lst_dirs.count())):
            self.lst_dirs.addItem(d)

    def _del_dir(self):
        for it in self.lst_dirs.selectedItems():
            self.lst_dirs.takeItem(self.lst_dirs.row(it))

    def _refresh_count(self):
        try:
            s = SemanticStore(self.db_path)
            n = s.count(); s.close()
            if n:
                self.lbl.setText("语义索引：%d 张图。输入描述即可找图（英文效果最好）。" % n)
        except Exception:
            pass

    # ---------- 建索引 ----------
    def _start_index(self):
        dirs = [self.lst_dirs.item(i).text() for i in range(self.lst_dirs.count())]
        if not dirs:
            QMessageBox.warning(self, "缺少目录", "请先添加图库目录。"); return
        self.b_index.setEnabled(False)
        self.pbar.setRange(0, 0)
        self.worker = IndexWorker(dirs, self.db_path, self.state.cfg.device)
        self.worker.sig_prog.connect(self._on_prog)
        self.worker.sig_done.connect(self._on_indexed)
        self.worker.sig_err.connect(self._on_err)
        self.worker.start()

    def stop(self):
        if self.worker:
            self.worker.stop()

    def _on_prog(self, done, total, name):
        if total > 0:
            if self.pbar.maximum() != total:
                self.pbar.setRange(0, total)
            self.pbar.setValue(done)
            self.lbl.setText("建索引 %d/%d：%s" % (done, total, name))

    def _on_indexed(self, s):
        self.b_index.setEnabled(True)
        self.pbar.setRange(0, 1); self.pbar.setValue(1)
        self.lbl.setText("索引完成：新算 %d，跳过 %d，失败 %d，清理失效 %d；共 %d 张。"
                         % (s['done'], s['skip'], s['fail'], s['gone'], s['count']))

    def _on_err(self, msg):
        self.b_index.setEnabled(True)
        self.pbar.setRange(0, 1); self.pbar.setValue(0)
        QMessageBox.critical(self, "出错", msg[-1500:])

    # ---------- 搜索 ----------
    def _search(self):
        q = self.ed.text().strip()
        if not q:
            return
        self.lbl.setText("搜索中…（首次会加载 CLIP 模型）")
        self.searcher = SearchWorker(q, self.db_path, self.state.cfg.device,
                                     self.cmb_k.currentData() or 60)
        self.searcher.sig_done.connect(self._on_results)
        self.searcher.sig_err.connect(self._on_err)
        self.searcher.start()

    def _on_results(self, results):
        self.results = results
        self.grid.clear()
        if not results:
            self.lbl.setText("没有结果。先建索引，或换个描述。"); return
        for path, score in results:
            it = QListWidgetItem("%.2f  %s" % (score, os.path.basename(path)[:20]))
            rd = QImageReader(path); rd.setAutoTransform(True)
            sz = rd.size()
            if sz.isValid() and sz.width() > 0:
                k = min(144 / sz.width(), 144 / sz.height(), 1.0)
                rd.setScaledSize(QSize(max(1, int(sz.width() * k)), max(1, int(sz.height() * k))))
            img = rd.read()
            if not img.isNull():
                it.setIcon(QIcon(QPixmap.fromImage(img)))
            it.setToolTip(path)
            it.setData(Qt.UserRole, path)
            self.grid.addItem(it)
        self.lbl.setText("Top %d 结果（分数为 CLIP 余弦相似度，>0.25 一般较相关）。双击打开。"
                         % len(results))

    def _open_item(self, item):
        path = item.data(Qt.UserRole)
        if path and os.path.exists(path):
            try:
                if sys.platform.startswith('win'):
                    os.startfile(path)      # noqa
                elif sys.platform == 'darwin':
                    subprocess.Popen(['open', path])
                else:
                    subprocess.Popen(['xdg-open', path])
            except Exception:
                pass
