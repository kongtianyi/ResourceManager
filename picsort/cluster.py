# -*- coding: utf-8 -*-
"""人脸扫描 + 聚类（把同一个人的脸聚到一起），用于交互式打标。"""
import os
import numpy as np
from .decoder import open_image, to_bgr
from .models import IMG_EXT, DEFAULT_EXCLUDE


class FaceItem:
    __slots__ = ('path', 'bbox', 'emb', 'score')

    def __init__(self, path, bbox, emb, score):
        self.path = path
        self.bbox = bbox          # (x1,y1,x2,y2) in to_bgr(maxside=1400) 坐标
        self.emb = emb            # 512 维 L2 归一化
        self.score = score


def scan_faces(dirs, face_engine, exclude=None, progress=None,
               min_frac=0.06, min_det=0.5):
    """遍历 dirs 下所有图片，检测人脸，返回 FaceItem 列表。"""
    exclude = set(exclude or DEFAULT_EXCLUDE)
    paths = []
    for root in dirs:
        if not root or not os.path.isdir(root):
            continue
        for dp, dn, fns in os.walk(root):
            dn[:] = [d for d in dn if d not in exclude]
            for fn in fns:
                if os.path.splitext(fn)[1].lower() in IMG_EXT:
                    paths.append(os.path.join(dp, fn))
    total = len(paths)
    items = []
    for i, p in enumerate(paths):
        try:
            bgr = to_bgr(open_image(p))
            H, W = bgr.shape[:2]
            for f in face_engine.app.get(bgr):
                if getattr(f, 'det_score', 1.0) < min_det:
                    continue
                if (f.bbox[2] - f.bbox[0]) < max(50, min_frac * W):
                    continue
                items.append(FaceItem(p, tuple(float(v) for v in f.bbox),
                                      np.asarray(f.normed_embedding, dtype=np.float32),
                                      float(f.det_score)))
        except Exception:
            pass
        if progress and (i % 20 == 0 or i == total - 1):
            progress(i + 1, total, len(items))
    return items


def cluster_faces(items, eps=0.5, min_samples=3):
    """返回若干聚类（每个是 items 的索引列表），按规模从大到小。"""
    if not items:
        return []
    X = np.vstack([it.emb for it in items]).astype(np.float32)
    labels = None
    try:
        from sklearn.cluster import DBSCAN
        labels = DBSCAN(eps=eps, min_samples=min_samples, metric='cosine').fit_predict(X)
    except Exception:
        labels = _greedy(X, 1.0 - eps, min_samples)
    groups = {}
    for idx, lab in enumerate(labels):
        if lab == -1:
            continue
        groups.setdefault(int(lab), []).append(idx)
    return sorted(groups.values(), key=len, reverse=True)


def _greedy(X, sim_thr, min_samples):
    """无 sklearn 时的兜底：贪心并查集按余弦阈值聚类。"""
    n = len(X)
    parent = list(range(n))
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb: parent[ra] = rb
    for i in range(n):
        sims = X[i:i+1] @ X.T
        for j in np.where(sims[0] >= sim_thr)[0]:
            if j != i: union(i, int(j))
    from collections import Counter, defaultdict
    g = defaultdict(list)
    for i in range(n): g[find(i)].append(i)
    labels = np.full(n, -1)
    lab = 0
    for members in g.values():
        if len(members) >= min_samples:
            for m in members: labels[m] = lab
            lab += 1
    return labels


def representative(items, idxs):
    """聚类里最接近中心的那张脸的索引（最具代表性）。"""
    M = np.vstack([items[i].emb for i in idxs])
    c = M.mean(axis=0); c /= (np.linalg.norm(c) + 1e-9)
    return idxs[int(np.argmax(M @ c))]


def crop_from(rgb, bbox, pad=0.35):
    """从已解码的 RGB 图里按 bbox 裁脸（带留白）。"""
    H, W = rgb.shape[:2]
    x1, y1, x2, y2 = bbox
    w, h = x2 - x1, y2 - y1
    x1 = int(max(0, x1 - pad * w)); y1 = int(max(0, y1 - pad * h))
    x2 = int(min(W, x2 + pad * w)); y2 = int(min(H, y2 + pad * h))
    crop = rgb[y1:y2, x1:x2]
    return np.ascontiguousarray(crop) if crop.size else np.zeros((8, 8, 3), np.uint8)


def crop_face(item, pad=0.35):
    """裁出代表脸的缩略图，返回 RGB ndarray。"""
    rgb = to_bgr(open_image(item.path))[:, :, ::-1]
    return crop_from(rgb, item.bbox, pad)
