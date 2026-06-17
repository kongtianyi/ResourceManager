# -*- coding: utf-8 -*-
"""文件内容哈希：全量 blake2b（快），与快速指纹（大文件可选）。"""
import hashlib, os

_BUF = 1 << 20  # 1MB


def full_hash(path: str) -> str:
    h = hashlib.blake2b(digest_size=16)
    with open(path, 'rb') as f:
        while True:
            b = f.read(_BUF)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def fast_fingerprint(path: str, edge: int = 65536) -> str:
    """大小 + 头尾各 edge 字节。用于超大库快速判重；命中后建议再 full_hash 复核。"""
    size = os.path.getsize(path)
    h = hashlib.blake2b(digest_size=16)
    h.update(str(size).encode())
    with open(path, 'rb') as f:
        head = f.read(edge); h.update(head)
        if size > edge:
            f.seek(max(0, size - edge))
            h.update(f.read(edge))
    return h.hexdigest()
