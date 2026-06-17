# -*- coding: utf-8 -*-
"""InsightFace 封装：懒加载、GPU 自适应、人脸检测+特征。"""
import os, glob
from .decoder import to_bgr


class FaceEngine:
    def __init__(self, device: str = "auto", logger=None):
        self.device = device
        self.log = logger
        self.app = None
        self.gpu = False

    def _setup_gpu(self) -> bool:
        try:
            import torch
            ok = bool(torch.cuda.is_available())
            sp = os.path.dirname(os.path.dirname(torch.__file__))
            dirs = [os.path.join(os.path.dirname(torch.__file__), 'lib')] + glob.glob(os.path.join(sp, 'nvidia', '*', 'bin'))
            for d in dirs:
                if os.path.isdir(d):
                    try: os.add_dll_directory(d)
                    except Exception: pass
                    os.environ['PATH'] = d + os.pathsep + os.environ.get('PATH', '')
            return ok
        except Exception:
            return False

    def load(self):
        if self.app is not None:
            return
        self.gpu = self._setup_gpu() if self.device in ('auto', 'cuda') else False
        from insightface.app import FaceAnalysis
        prov = ['CUDAExecutionProvider', 'CPUExecutionProvider'] if self.gpu else ['CPUExecutionProvider']
        self.app = FaceAnalysis(name='buffalo_l', providers=prov)
        self.app.prepare(ctx_id=(0 if self.gpu else -1), det_size=(640, 640))
        if self.log:
            try:
                act = self.app.models['detection'].session.get_providers()
            except Exception:
                act = prov
            self.log.info("InsightFace 就绪 providers=%s" % act)

    def faces(self, pil_img, min_frac=0.05, min_det=0.45):
        """返回过滤后的人脸特征向量列表（剔除过小/低分的背景脸）。"""
        bgr = to_bgr(pil_img); H, W = bgr.shape[:2]; out = []
        for f in self.app.get(bgr):
            if getattr(f, 'det_score', 1.0) < min_det:
                continue
            if (f.bbox[2] - f.bbox[0]) < max(40, min_frac * W):
                continue
            out.append(f.normed_embedding)
        return out

    def detect_for_preview(self, pil_img):
        """返回 (faces, rgb)。faces=[(bbox(x1,y1,x2,y2), embedding, det_score)]；
        rgb 为与 bbox 同坐标系的缩放后 RGB ndarray，便于裁剪人脸缩略图。"""
        bgr = to_bgr(pil_img)
        rgb = bgr[:, :, ::-1].copy()
        res = []
        for f in self.app.get(bgr):
            res.append((tuple(float(v) for v in f.bbox), f.normed_embedding, float(getattr(f, 'det_score', 1.0))))
        return res, rgb
