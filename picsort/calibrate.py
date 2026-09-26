# -*- coding: utf-8 -*-
"""阈值校准：用人物库现有样本做留一(LOO)验证，给每人建议识别阈值。

思路：
- 组内相似（genuine）：某人每条向量与其余同人向量的最大余弦 —— 真实照片匹配时的分数分布下界近似取 min。
- 组间相似（impostor）：该人向量与其他所有人物向量的最大余弦 —— 误认风险上界取 max。
- 建议阈值：两者之间取中点；若分布重叠（组内 min <= 组间 max），说明样本区分度不足，
  取 组间max + margin 并标记 separable=False，提示用户补充/清理样本。
"""
import numpy as np

LO, HI = 0.20, 0.60          # 建议阈值的合理夹取范围
MARGIN = 0.05                # 无法分离时在组间 max 上加的安全边距


def suggest_thresholds(embeds, lo=LO, hi=HI, margin=MARGIN):
    """embeds: {name: ndarray[k,512]（已 L2 归一化）}
    返回 {name: {suggest, genuine_min, impostor_max, n, separable}}。"""
    names = [n for n, m in (embeds or {}).items() if m is not None and len(m)]
    out = {}
    for name in names:
        M = np.asarray(embeds[name], dtype=np.float32)
        others = [np.asarray(embeds[o], dtype=np.float32) for o in names if o != name]
        O = np.vstack(others) if others else None

        gmin = None
        if len(M) >= 2:
            S = M @ M.T
            np.fill_diagonal(S, -1.0)
            gmin = float(S.max(axis=1).min())      # 每条向量最像的同人分数，取最差
        imax = float((M @ O.T).max()) if O is not None and len(O) else None

        separable = True
        if gmin is not None and imax is not None:
            if gmin > imax:
                t = (gmin + imax) / 2.0
            else:
                t = imax + margin
                separable = False
        elif imax is not None:
            t = imax + margin                       # 只有一条样本：防误认优先
        elif gmin is not None:
            t = max(lo, gmin - 0.1)
        else:
            t = 0.30
        out[name] = {
            "suggest": float(min(hi, max(lo, round(t, 2)))),
            "genuine_min": None if gmin is None else round(gmin, 3),
            "impostor_max": None if imax is None else round(imax, 3),
            "n": int(len(M)),
            "separable": separable,
        }
    return out
