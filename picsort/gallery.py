# -*- coding: utf-8 -*-
"""人物底库：录入/CRUD/持久化/比对。embedding 直接存盘，避免每次重算。"""
import os, json, shutil
import numpy as np
from dataclasses import asdict
from .models import Person


class Gallery:
    def __init__(self, root: str, logger=None):
        self.root = root
        self.log = logger
        self.persons = {}          # name -> Person
        self.embeds = {}           # name -> np.ndarray [k,512] (L2 归一化)
        self.samples_dir = os.path.join(root, 'samples')
        os.makedirs(self.samples_dir, exist_ok=True)
        self.load()

    # ---------- 持久化 ----------
    def load(self):
        meta = os.path.join(self.root, 'meta.json')
        if os.path.exists(meta):
            try:
                for d in json.load(open(meta, encoding='utf-8')):
                    self.persons[d['name']] = Person(**d)
            except Exception:
                pass
        npy = os.path.join(self.root, 'index.npy')
        if os.path.exists(npy):
            try:
                self.embeds = {k: np.asarray(v) for k, v in np.load(npy, allow_pickle=True).item().items()}
            except Exception:
                self.embeds = {}
        # 确保存在“自己”
        if not any(p.is_self for p in self.persons.values()):
            self.persons["自己"] = Person(name="自己", is_self=True)

    def save(self):
        os.makedirs(self.root, exist_ok=True)
        with open(os.path.join(self.root, 'meta.json'), 'w', encoding='utf-8') as f:
            json.dump([asdict(p) for p in self.persons.values()], f, ensure_ascii=False, indent=2)
        np.save(os.path.join(self.root, 'index.npy'), self.embeds, allow_pickle=True)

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
        """把一张样例图与其选定人脸特征加入某人物。"""
        if name not in self.persons:
            self.add_person(name)
        emb = np.asarray(embedding, dtype=np.float32).reshape(1, -1)
        self.embeds[name] = emb if name not in self.embeds else np.vstack([self.embeds[name], emb])
        dst_dir = os.path.join(self.samples_dir, name)
        os.makedirs(dst_dir, exist_ok=True)
        base = os.path.basename(image_path)
        dst = os.path.join(dst_dir, base)
        i = 1
        while os.path.exists(dst):
            b, e = os.path.splitext(base); dst = os.path.join(dst_dir, "%s_%d%s" % (b, i, e)); i += 1
        try:
            shutil.copy2(image_path, dst)
            self.persons[name].samples.append(os.path.basename(dst))
        except Exception:
            pass
        self.save()

    def add_embeddings(self, name, embeddings, rep_image_path=None, is_self=False):
        """把一组人脸特征（来自聚类）并入某人物；可选复制一张代表图留档。"""
        if name not in self.persons:
            self.add_person(name, is_self=is_self)
        elif is_self:
            self.set_self(name)
        embs = np.asarray(embeddings, dtype=np.float32)
        if embs.ndim == 1:
            embs = embs.reshape(1, -1)
        self.embeds[name] = embs if name not in self.embeds else np.vstack([self.embeds[name], embs])
        if rep_image_path and os.path.exists(rep_image_path):
            try:
                d = os.path.join(self.samples_dir, name); os.makedirs(d, exist_ok=True)
                base = os.path.basename(rep_image_path); dst = os.path.join(d, base)
                if not os.path.exists(dst):
                    shutil.copy2(rep_image_path, dst)
                    self.persons[name].samples.append(os.path.basename(dst))
            except Exception:
                pass
        self.save()

    def save_crop(self, name, rgb, do_save=True):
        """把一张人脸缩略图(RGB ndarray)存入某人物的样例，用于预览。"""
        from PIL import Image
        if name not in self.persons:
            self.add_person(name)
        d = os.path.join(self.samples_dir, name); os.makedirs(d, exist_ok=True)
        i = 1
        while os.path.exists(os.path.join(d, "face_%d.png" % i)):
            i += 1
        fn = "face_%d.png" % i
        try:
            Image.fromarray(rgb).save(os.path.join(d, fn))
            self.persons[name].samples.append(fn)
        except Exception:
            return
        if do_save:
            self.save()

    def remove_sample(self, name, filename):
        """删除某人物的一张样例图（纠偏用）。"""
        p = os.path.join(self.samples_dir, name, filename)
        try:
            if os.path.exists(p):
                os.remove(p)
        except Exception:
            pass
        if name in self.persons and filename in self.persons[name].samples:
            self.persons[name].samples.remove(filename)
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
            if old in self.embeds:
                self.embeds[new] = (self.embeds[old] if new not in self.embeds
                                    else np.vstack([self.embeds[new], self.embeds[old]]))
            srcd = os.path.join(self.samples_dir, old); dstd = os.path.join(self.samples_dir, new)
            os.makedirs(dstd, exist_ok=True)
            for fn in list(self.persons[old].samples):
                try:
                    base, ext = os.path.splitext(fn); tgt = fn; k = 1
                    while os.path.exists(os.path.join(dstd, tgt)):
                        tgt = "%s_%d%s" % (base, k, ext); k += 1
                    shutil.move(os.path.join(srcd, fn), os.path.join(dstd, tgt))
                    self.persons[new].samples.append(tgt)
                except Exception:
                    pass
            if was_self:
                self.persons[new].is_self = True
            self.persons.pop(old, None); self.embeds.pop(old, None)
            try: shutil.rmtree(srcd)
            except Exception: pass
        else:
            p = self.persons.pop(old); p.name = new; self.persons[new] = p
            if old in self.embeds:
                self.embeds[new] = self.embeds.pop(old)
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
