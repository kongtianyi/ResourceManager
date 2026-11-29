# -*- coding: utf-8 -*-
"""RapidOCR 封装：懒加载、GPU 自适应、把一张图识别成若干文本块(text + bbox)。

- 依赖缺失（未装 rapidocr-onnxruntime）时自动 pip 安装（开箱即用）；失败才提示手动安装。
- 复用 onnxruntime-gpu：尝试以 CUDA 方式构造；老/新版本 kwarg 不一致时自动回退。
- 解码走项目统一的 decoder（支持 HEIC、损坏容忍），传 BGR ndarray 给 OCR。
"""
import os
import sys
import glob
import subprocess
import numpy as np

from ..decoder import open_image, to_bgr


class OCRUnavailable(RuntimeError):
    pass


OCR_PKG = "rapidocr-onnxruntime"

INSTALL_HINT = (
    "自动安装 RapidOCR 失败。请在项目所用的 Python(3.11) 里手动安装：\n"
    "    pip install %s\n"
    "GPU 加速复用你已安装的 onnxruntime-gpu + cudnn。" % OCR_PKG
)


_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW：避免弹黑窗


def _run_pip(args, log, tolerate_fail=False):
    """跑 pip 子命令，关键行写日志。返回 (returncode, tail_lines)。"""
    cmd = [sys.executable, "-m", "pip"] + args
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace",
                         creationflags=_NO_WINDOW)
    tail = []
    for line in p.stdout:
        line = line.strip()
        if not line:
            continue
        tail.append(line)
        if len(tail) > 30:
            tail.pop(0)
        if log and line.startswith(("Downloading", "Collecting", "Installing",
                                    "Successfully", "Uninstalling")):
            log.info("pip: " + line)
    p.wait()
    if p.returncode != 0 and not tolerate_fail:
        raise OCRUnavailable("pip %s 失败（退出码 %s）：\n%s\n\n%s"
                             % (args[0], p.returncode, "\n".join(tail[-10:]), INSTALL_HINT))
    return p.returncode, tail


def _auto_install(log):
    """首次使用时自动安装 rapidocr-onnxruntime（开箱即用）。失败抛 OCRUnavailable。

    用 --no-deps 安装：它声明依赖 CPU 版 onnxruntime，直接装会覆盖本项目的
    onnxruntime-gpu、导致全项目丢 CUDA。纯 Python 小依赖单独补齐。
    """
    if getattr(sys, "frozen", False):
        raise OCRUnavailable("打包版缺少 RapidOCR，无法运行时安装。请使用完整安装包或源码运行。")
    if log:
        log.info("未检测到 RapidOCR，首次使用自动安装 %s（约几十 MB，请稍候）…" % OCR_PKG)
    try:
        _run_pip(["install", "--no-deps", OCR_PKG], log)
        # rapidocr 的其余依赖：numpy/opencv/Pillow 项目已有，补纯 Python 小包即可
        _run_pip(["install", "pyclipper", "shapely", "six", "tqdm", "PyYAML"], log)
    except OCRUnavailable:
        raise
    except Exception as e:
        raise OCRUnavailable("自动安装出错：%s\n%s" % (e, INSTALL_HINT))


def _installed_version(dist):
    try:
        from importlib.metadata import version
        return version(dist)
    except Exception:
        return None


def _providers_in_subprocess():
    """在子进程里查 onnxruntime 可用 provider（不污染本进程的导入状态）。"""
    try:
        out = subprocess.run(
            [sys.executable, "-c",
             "import onnxruntime,json;print(json.dumps(onnxruntime.get_available_providers()))"],
            capture_output=True, text=True, timeout=120, creationflags=_NO_WINDOW)
        import json
        return json.loads(out.stdout.strip().splitlines()[-1]) if out.returncode == 0 else None
    except Exception:
        return None


def _ensure_cuda_runtime(log):
    """确保 CUDAExecutionProvider 可用；若被 CPU 版 onnxruntime 覆盖则自动修复。

    返回 True 表示本进程接下来可以用 CUDA。
    """
    provs = _providers_in_subprocess()
    if provs is None:
        return False
    if "CUDAExecutionProvider" in provs:
        return True
    gpu_ver = _installed_version("onnxruntime-gpu")
    cpu_ver = _installed_version("onnxruntime")
    if not gpu_ver:
        if log:
            log.warn("未安装 onnxruntime-gpu，OCR 走 CPU。装 GPU 版可加速：pip install onnxruntime-gpu")
        return False
    # 装了 gpu 版却没有 CUDA provider：多半是 CPU 版 onnxruntime 覆盖了它 → 自动修复
    if getattr(sys, "frozen", False):
        return False
    if log:
        log.warn("检测到 CPU 版 onnxruntime(%s) 覆盖了 onnxruntime-gpu(%s)，自动修复中…"
                 % (cpu_ver or "?", gpu_ver))
    try:
        if cpu_ver:
            _run_pip(["uninstall", "-y", "onnxruntime"], log, tolerate_fail=True)
        _run_pip(["install", "--force-reinstall", "--no-deps",
                  "onnxruntime-gpu==%s" % gpu_ver], log)
    except OCRUnavailable as e:
        if log:
            log.warn("修复失败，OCR 本次走 CPU。%s" % e)
        return False
    provs = _providers_in_subprocess() or []
    ok = "CUDAExecutionProvider" in provs
    if log:
        if ok:
            log.info("onnxruntime-gpu 修复完成，CUDA 可用。")
        else:
            log.warn("修复后仍无 CUDAExecutionProvider（当前：%s），OCR 走 CPU。" % provs)
    if "onnxruntime" in sys.modules and ok:
        # 本进程已加载旧的 CPU 版 DLL，替换不了，重启应用后才生效
        if log:
            log.warn("onnxruntime 已在本进程加载，GPU 需重启应用后生效；本次先用 CPU。")
        return False
    return ok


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
        except ImportError:
            _auto_install(self.log)
            try:
                from rapidocr_onnxruntime import RapidOCR
            except Exception as e:
                raise OCRUnavailable("安装后仍无法导入：%s\n%s" % (e, INSTALL_HINT)) from e
            if self.log:
                self.log.info("RapidOCR 安装完成。")
        except Exception as e:
            raise OCRUnavailable("加载 RapidOCR 出错：%s\n%s" % (e, INSTALL_HINT)) from e

        want_gpu = self.device in ("auto", "cuda")
        if want_gpu:
            _setup_gpu_dll_dirs()          # 把 torch/nvidia 的 cudnn、cublas DLL 目录加进搜索路径
            want_gpu = _ensure_cuda_runtime(self.log)  # 确认 CUDA provider 真实可用（必要时自动修复）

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
            except TypeError as e:
                last = e
                continue
            except Exception as e:
                last = e
                continue
            # 构造成功≠用上 GPU：RapidOCR 在 CUDA 不可用时会静默回退 CPU，必须查真实 provider
            prov = self._actual_provider()
            self.using_gpu = (prov == "CUDAExecutionProvider")
            if self.log:
                self.log.info("OCR 就绪：RapidOCR %s（provider=%s）"
                              % ("GPU" if self.using_gpu else "CPU", prov or "未知"))
                if kw and not self.using_gpu:
                    self.log.warn("已请求 CUDA 但实际回退 CPU，请查看上方 onnxruntime 相关提示。")
            return
        raise OCRUnavailable("加载 RapidOCR 失败：%s\n%s" % (last, INSTALL_HINT))

    def _actual_provider(self):
        """取识别 session 实际使用的 provider（不同 rapidocr 版本属性名有差异，逐一尝试）。"""
        for chain in (("text_det", "infer", "session"),      # rapidocr_onnxruntime 1.3.x/1.4.x
                      ("text_det", "session", "session")):   # 其他版本
            obj = self._ocr
            for name in chain:
                obj = getattr(obj, name, None)
                if obj is None:
                    break
            if obj is not None and hasattr(obj, "get_providers"):
                try:
                    return obj.get_providers()[0]
                except Exception:
                    pass
        return None

    def recognize(self, path):
        """识别一张图。返回 (boxes:list[TextBox], (width,height))。"""
        bgr = to_bgr(open_image(path), maxside=2048)   # OCR 需要更高分辨率以读清小字
        return self.recognize_array(bgr)

    def recognize_array(self, bgr):
        """识别一帧 BGR ndarray（视频帧用）。返回 (boxes, (width,height))。"""
        if self._ocr is None:
            self.load()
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
