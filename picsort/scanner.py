# -*- coding: utf-8 -*-
"""递归扫描输入目录（排除输出目录与指定子目录）。"""
import os
from .models import IMG_EXT, VIDEO_EXT


def _allowed_exts(cfg):
    exts = set(IMG_EXT)
    if cfg.include_videos:
        exts |= VIDEO_EXT
    return exts


def iter_files(cfg):
    exts = _allowed_exts(cfg)
    out_abs = os.path.abspath(cfg.output) if cfg.output else None
    excl = set(cfg.exclude_dirs or [])
    for root in cfg.inputs:
        if not root or not os.path.isdir(root):
            continue
        for dp, dn, fns in os.walk(root):
            # 剪枝：按名字排除 + 跳过输出目录子树
            pruned = []
            for d in dn:
                full = os.path.abspath(os.path.join(dp, d))
                if d in excl:
                    continue
                if out_abs and (full == out_abs or full.startswith(out_abs + os.sep)):
                    continue
                pruned.append(d)
            dn[:] = pruned
            for fn in fns:
                if os.path.splitext(fn)[1].lower() in exts:
                    yield os.path.join(dp, fn)


def count_files(cfg) -> int:
    return sum(1 for _ in iter_files(cfg))
