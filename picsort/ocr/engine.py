# -*- coding: utf-8 -*-
"""RapidOCR 封装：懒加载、GPU 自适应、把一张图识别成若干文本块(text + bbox)。

- 依赖缺失（未装 rapidocr-onnxruntime）时给出可读提示，不崩。
- 复用 onnxruntime-gpu：尝试以 CUDA 方式构造；老/新版本 kwarg 不一致时自动回退。
- 解码走项目统一的 decoder（支持 HEIC、损坏容忍），传 BGR ndarray 给 OCR。
"""
import os
import glob
import numpy as np

from ..decoder import open_image, to_bgr


class OCRUnavailable(RuntimeError):
    pass


INSTALL_HINT = (
    "未检测到 RapidOCR。请在项目所用的 Python(3.11) 里安装：\n"
    "    pip install rapidocr-onnxruntime\n"
    "GPU 加速复用你已安装的 onnxruntime-gpu + cudnn。"
)


def _setup_gpu_dll_dirs():
    try:
        import torch
        ok = bool(torch.cuda.is_available())
        sp = os.path.dirname(os.path.dirname(torch.__file__))
        dirs = [os.path.join(os.path.dirname(torch.__file__), "lib")]
        dirs += glob.glob(os.path.join(sp, "nvidia", "*", "bin"))
        for d in dirs:
            if os.path.isdir(d):
                try:
                    os.add_dll_directory(d)
                except Exception:
                    pass
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        return ok
    except Exception:
        return False


class TextBox:
    __slots__ = ("text", "x", "y", "w", "h", "score")

    def __init__(self, text, x, y, w, h, score):
        self.text = (text or "").strip()
        self.x = float(x); self.y = float(y)
        self.w = float(w); self.h = float(h)
        self.score = float(score)


class OCREngine:
    def __init__(self, device="auto", min_score=0.5, logger=None):
        self.device = device
        self.min_score = float(min_score)
        self.log = logger
        self._ocr = None
        self.using_gpu = False

    def load(self):
        if self._ocr is not None:
            return
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception as e:
            raise OCRUnavailable(INSTALL_HINT) from e

        want_gpu = self.device in ("auto", "cuda") and _setup_gpu_dll_dirs()
        # 不同 rapidocr 版本启用 CUDA 的 kwarg 不一致，逐个尝试，最后回退默认(CPU)
        trials = []
        if want_gpu:
            trials.append(dict(det_use_cuda=True, cls_use_cuda=True, rec_use_cuda=True))
            trials.append(dict(use_cuda=True))
        trials.append(dict())
        last = None
        for kw in trials:
            try:
                self._ocr = RapidOCR(**kw)
                self.using_gpu = bool(kw)
                if self.log:
                    self.log.info("OCR 就绪：RapidOCR %s" % ("GPU" if kw else "CPU"))
                return
            except TypeError as e:
                last = e
                continue
            except Exception as e:
                last = e
                continue
        raise OCRUnavailable("加载 RapidOCR 失败：%s\n%s" % (last, INSTALL_HINT))

    def recognize(self, path):
        """识别一张图。返回 (boxes:list[TextBox], (width,height))。"""
        if self._ocr is None:
            self.load()
        bgr = to_bgr(open_image(path), maxside=2048)   # OCR 需要更高分辨率以读清小字
        h, w = bgr.shape[:2]
        result, _ = self._ocr(bgr)
        boxes = []
        if result:
            for item in result:
                try:
                    quad, text, score = item[0], item[1], float(item[2])
                except Exception:
                    continue
                if score < self.min_score or not (text or "").strip():
                    continue
                xs = [p[0] for p in quad]; ys = [p[1] for p in quad]
                x0, y0 = min(xs), min(ys)
                boxes.append(TextBox(text, x0, y0, max(xs) - x0, max(ys) - y0, score))
        return boxes, (int(w), int(h))
