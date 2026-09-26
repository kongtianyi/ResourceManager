# -*- coding: utf-8 -*-
"""人物底库：录入/CRUD/持久化/比对。embedding 直接存盘，避免每次重算。

向量与样例图绑定：embfiles[name][i] 是 embeds[name] 第 i 行对应的样例图文件名
（"" 表示旧数据/无图），删除样例图会同步删除其向量，纠错才真正生效。
"""
import os, json, shutil, dataclasses
import numpy as np
from dataclasses import asdict
from .models import Person

_PERSON_FIELDS = {f.name for f in dataclasses.fields(Person)}


class Gallery:
    def __init__(self, root: str, logger=None):
        self.root = root
        self.log = logger
        self.persons = {}          # name -> Person
        self.embeds = {}           # name -> np.ndarray [k,512] (L2 归一化)
        self.embfiles = {}         # name -> [filename or ""]，与 embeds 行对齐
        self.sources = {}          # name -> {样例文件名: 原图路径}（供 UI 打开原图）
        self.samples_dir = os.path.join(root, 'samples')
        os.makedirs(self.samples_dir, exist_ok=True)
        self.load()

    # ---------- 持久化 ----------
    def load(self):
        meta = os.path.join(self.root, 'meta.json')
        if os.path.exists(meta):
            try:
                for d in json.load(open(meta, encoding='utf-8')):
                    d = {k: v for k, v in d.items() if k in _PERSON_FIELDS}   # 容忍字段增删
                    if d.get('name'):
                        self.persons[d['name']] = Person(**d)
            except Exception as e:
                if self.log:
                    self.log.warn("人物库 meta.json 读取失败：%s" % e)
        npy = os.path.join(self.root, 'index.npy')
        if os.path.exists(npy):
            try:
                raw = np.load(npy, allow_pickle=True).item()
                for k, v in raw.items():
                    if isinstance(v, dict):                       # 新格式 {embs, files}
                        self.embeds[k] = np.asarray(v['embs'])
                        self.embfiles[k] = list(v.get('files') or [])
                    else:                                         # 旧格式：纯 ndarray
                        self.embeds[k] = np.asarray(v)
                        self.embfiles[k] = [""] * int(self.embeds[k].shape[0])
                    # 对齐兜底
                    n = int(self.embeds[k].shape[0])
                    self.embfiles[k] = (self.embfiles[k] + [""] * n)[:n]
            except Exception:
                self.embeds, self.embfiles = {}, {}
        srcp = os.path.join(self.root, 'sources.json')
        if os.path.exists(srcp):
            try:
                data = json.load(open(srcp, encoding='utf-8'))
                if isinstance(data, dict):
                    self.sources = {k: dict(v) for k, v in data.items() if isinstance(v, dict)}
            except Exception:
                self.sources = {}
        # 确保存在“自己”
        if not any(p.is_self for p in self.persons.values()):
            self.persons["自己"] = Person(name="自己", is_self=True)

    def save(self):
        os.makedirs(self.root, exist_ok=True)
        with open(os.path.join(self.root, 'meta.json'), 'w', encoding='utf-8') as f:
            json.dump([asdict(p) for p in self.persons.values()], f, ensure_ascii=False, indent=2)
        blob = {k: {'embs': v, 'files': list(self.embfiles.get(k, [""] * int(v.shape[0])))}
                for k, v in self.embeds.items()}
        np.save(os.path.join(self.root, 'index.npy'), blob, allow_pickle=True)
        try:
            with open(os.path.join(self.root, 'sources.json'), 'w', encoding='utf-8') as f:
                json.dump(self.sources, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _record_source(self, name, filename, src_path):
        if filename and src_path:
            self.sources.setdefault(name, {})[filename] = os.path.abspath(src_path)

    def source_of(self, name, filename) -> str:
        """样例文件对应的原图路径；未记录返回 ""。"""
        return (self.sources.get(name) or {}).get(filename, "")

    def _append_emb(self, name, emb, filename=""):
        emb = np.asarray(emb, dtype=np.float32).reshape(1, -1)
        self.embeds[name] = emb if name not in self.embeds else np.vstack([self.embeds[name], emb])
        self.embfiles.setdefault(name, [])
        # 对齐（防旧数据行数不一致）
        n = int(self.embeds[name].shape[0])
        self.embfiles[name] = (self.embfiles[name] + [""] * n)[:n - 1] + [filename]

    # ---------- 人物 CRUD ----------
    def add_person(self, name, is_self=False, threshold=0.30, note=""):
        if name in self.persons:
            return self.persons[name]
        if is_self:
            for p in self.persons.values():
                p.is_self = False
        p = Person(name=name, is_self=is_self, threshold=threshold, note=note)
        self.persons[name] = p
        os.makedirs(os.path.join(self.samples_dir, name), exist_ok=True)
        self.save()
        return p

    def remove_person(self, name):
        self.persons.pop(name, None)
        self.embeds.pop(name, None)
        self.embfiles.pop(name, None)
        self.sources.pop(name, None)
        d = os.path.join(self.samples_dir, name)
        if os.path.isdir(d):
            try: shutil.rmtree(d)
            except Exception: pass
        self.save()

    def set_self(self, name):
        for p in self.persons.values():
            p.is_self = (p.name == name)
        self.save()

    # ---------- 样本 ----------
    def add_sample(self, name: str, image_path: str, embedding):
        """把一张样例图与其选定人脸特征加入某人物（向量与图绑定）。"""
        if name not in self.persons:
            self.add_person(name)
        dst_dir = os.path.join(self.samples_dir, name)
        os.makedirs(dst_dir, exist_ok=True)
        base = os.path.basename(image_path)
        dst = os.path.join(dst_dir, base)
        i = 1
        while os.path.exists(dst):
            b, e = os.path.splitext(base); dst = os.path.join(dst_dir, "%s_%d%s" % (b, i, e)); i += 1
        fn = ""
        try:
            shutil.copy2(image_path, dst)
            fn = os.path.basename(dst)
            self.persons[name].samples.append(fn)
        except Exception:
            pass
        self._record_source(name, fn, image_path)
        self._append_emb(name, embedding, fn)
        self.save()

    def add_face(self, name, embedding, rgb=None, is_self=False, do_save=True, src_path=""):
        """原子加入一张人脸：向量 +（可选）裁剪缩略图，二者绑定；
        之后删除该缩略图会同步删除向量。rgb 为 RGB ndarray；
        src_path 为这张脸来自的原图路径（供 UI「原图」按钮打开）。"""
        if name not in self.persons:
            self.add_person(name, is_self=is_self)
        elif is_self:
            self.set_self(name)
        fn = ""
        if rgb is not None:
            from PIL import Image
            d = os.path.join(self.samples_dir, name); os.makedirs(d, exist_ok=True)
            i = 1
            while os.path.exists(os.path.join(d, "face_%d.png" % i)):
                i += 1
            fn = "face_%d.png" % i
            try:
                Image.fromarray(rgb).save(os.path.join(d, fn))
                self.persons[name].samples.append(fn)
            except Exception:
                fn = ""
        self._record_source(name, fn, src_path)
        self._append_emb(name, embedding, fn)
        if do_save:
            self.save()

    def remove_sample(self, name, filename):
        """删除某人物的一张样例图，并同步删除与之绑定的人脸向量（纠偏真正生效）。"""
        p = os.path.join(self.samples_dir, name, filename)
        try:
            if os.path.exists(p):
                os.remove(p)
        except Exception:
            pass
        if name in self.persons and filename in self.persons[name].samples:
            self.persons[name].samples.remove(filename)
        if name in self.sources:
            self.sources[name].pop(filename, None)
        files = self.embfiles.get(name)
        if files and name in self.embeds and filename in files:
            keep = [i for i, f in enumerate(files) if f != filename]
            self.embeds[name] = self.embeds[name][keep]
            self.embfiles[name] = [files[i] for i in keep]
            if not len(self.embeds[name]):
                self.embeds.pop(name, None); self.embfiles.pop(name, None)
        self.save()

    def sample_paths(self, name):
        d = os.path.join(self.samples_dir, name)
        out = []
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                if os.path.splitext(fn)[1].lower() in ('.png', '.jpg', '.jpeg', '.webp', '.bmp'):
                    out.append((fn, os.path.join(d, fn)))
        return out

    def rename_person(self, old, new):
        """重命名；若新名已存在则【合并】两人的向量与样例（用于把同一人合到一起）。"""
        new = (new or '').strip()
        if old not in self.persons or not new or old == new:
            return
        was_self = self.persons[old].is_self
        if new in self.persons:
            srcd = os.path.join(self.samples_dir, old); dstd = os.path.join(self.samples_dir, new)
            os.makedirs(dstd, exist_ok=True)
            renamed = {}                                   # 旧文件名 -> 合并后的文件名
            for fn in list(self.persons[old].samples):
                try:
                    base, ext = os.path.splitext(fn); tgt = fn; k = 1
                    while os.path.exists(os.path.join(dstd, tgt)):
                        tgt = "%s_%d%s" % (base, k, ext); k += 1
                    shutil.move(os.path.join(srcd, fn), os.path.join(dstd, tgt))
                    self.persons[new].samples.append(tgt)
                    renamed[fn] = tgt
                except Exception:
                    pass
            if old in self.embeds:
                old_files = [renamed.get(f, f) for f in self.embfiles.get(old, [])]
                if new in self.embeds:
                    self.embeds[new] = np.vstack([self.embeds[new], self.embeds[old]])
                    self.embfiles[new] = self.embfiles.get(new, []) + old_files
                else:
                    self.embeds[new] = self.embeds[old]
                    self.embfiles[new] = old_files
            if old in self.sources:
                dst_src = self.sources.setdefault(new, {})
                for f, sp in self.sources[old].items():
                    dst_src[renamed.get(f, f)] = sp
            if was_self:
                self.persons[new].is_self = True
            self.persons.pop(old, None); self.embeds.pop(old, None); self.embfiles.pop(old, None)
            self.sources.pop(old, None)
            try: shutil.rmtree(srcd)
            except Exception: pass
        else:
            p = self.persons.pop(old); p.name = new; self.persons[new] = p
            if old in self.embeds:
                self.embeds[new] = self.embeds.pop(old)
                self.embfiles[new] = self.embfiles.pop(old, [])
            if old in self.sources:
                self.sources[new] = self.sources.pop(old)
            try:
                os.rename(os.path.join(self.samples_dir, old), os.path.join(self.samples_dir, new))
            except Exception:
                pass
        self.save()

    def sample_count(self, name) -> int:
        return 0 if name not in self.embeds else int(self.embeds[name].shape[0])

    # ---------- 比对 ----------
    def best_match(self, emb):
        """返回 (name, score)；emb 为 L2 归一化向量。无库时 (None,0)。"""
        if emb is None or not self.embeds:
            return None, 0.0
        best_n, best_s = None, -1.0
        v = np.asarray(emb, dtype=np.float32)
        for name, mat in self.embeds.items():
            s = float(np.max(mat @ v))      # 都已归一化 -> 点积即余弦
            if s > best_s:
                best_s, best_n = s, name
        return best_n, best_s

    def threshold_of(self, name, default=0.30) -> float:
        p = self.persons.get(name)
        return p.threshold if p else default

    def is_self(self, name) -> bool:
        p = self.persons.get(name)
        return bool(p and p.is_self)

    def ready(self) -> bool:
        return any(self.embeds.get(p.name) is not None and self.embeds[p.name].size
                   for p in self.persons.values())
