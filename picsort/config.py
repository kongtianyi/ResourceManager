# -*- coding: utf-8 -*-
"""RunConfig 的 JSON 读写与预设管理。"""
import os, json
from dataclasses import asdict
from .models import RunConfig


def load_config(path: str) -> RunConfig:
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    cfg = RunConfig()
    for k, v in data.items():
        if hasattr(cfg, k):
            setattr(cfg, k, v)
    return cfg


def save_config(cfg: RunConfig, path: str):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(asdict(cfg), f, ensure_ascii=False, indent=2)
