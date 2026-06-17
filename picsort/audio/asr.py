# -*- coding: utf-8 -*-
"""faster-whisper 封装：懒加载、GPU 自适应、把一段音/视频转成带时间戳的片段。

设计要点：
- 依赖缺失（未装 faster-whisper）时给出可读的安装提示，而不是直接崩。
- GPU：复用项目里 torch/lib + nvidia/*/bin 加 dll 目录的做法，让 CTranslate2 找到 cudnn。
- compute_type 自适应：cuda 优先 float16，失败退 int8_float16；cpu 用 int8。
- 国内首拉模型容易卡 HuggingFace，默认走 hf-mirror（用户已设环境变量则尊重其设置）。
"""
import os
import glob


class ASRUnavailable(RuntimeError):
    """faster-whisper 没装或加载失败时抛出，UI 捕获后提示安装。"""
    pass


INSTALL_HINT = (
    "未检测到 faster-whisper。请在项目所用的 Python(3.11) 里安装：\n"
    "    pip install faster-whisper\n"
    "GPU 加速依赖 CUDA/cuDNN（你已安装的 torch+nvidia 包通常已满足）。"
)


def _setup_gpu_dll_dirs():
    """把 torch/lib 和 site-packages/nvidia/*/bin 注册到 dll 搜索路径，
    供 CTranslate2 找到 cudnn/cublas。返回 cuda 是否可用。"""
    cuda_ok = False
    try:
        import torch
        cuda_ok = bool(torch.cuda.is_available())
        sp = os.path.dirname(os.path.dirname(torch.__file__))
        dirs = [os.path.join(os.path.dirname(torch.__file__), 'lib')]
        dirs += glob.glob(os.path.join(sp, 'nvidia', '*', 'bin'))
        for d in dirs:
            if os.path.isdir(d):
                try:
                    os.add_dll_directory(d)
                except Exception:
                    pass
                os.environ['PATH'] = d + os.pathsep + os.environ.get('PATH', '')
    except Exception:
        pass
    return cuda_ok


def _ensure_hf_mirror():
    # 仅在用户未显式设置时，提供一个国内可达的镜像，避免首拉模型卡死。
    if not os.environ.get('HF_ENDPOINT'):
        os.environ['HF_ENDPOINT'] = 'https://hf-mirror.com'


class Segment:
    __slots__ = ('start', 'end', 'text')

    def __init__(self, start, end, text):
        self.start = float(start)
        self.end = float(end)
        self.text = (text or '').strip()


class ASREngine:
    def __init__(self, model='large-v3', device='auto', compute_type='auto',
                 language='auto', beam_size=5, vad_filter=True, logger=None,
                 download_root=None):
        self.model_name = model
        self.device = device
        self.compute_type = compute_type
        self.language = language
        self.beam_size = int(beam_size)
        self.vad_filter = bool(vad_filter)
        self.log = logger
        self.download_root = download_root
        self._model = None
        self.using_gpu = False

    # ---------- 加载 ----------
    def load(self):
        if self._model is not None:
            return
        try:
            from faster_whisper import WhisperModel
        except Exception as e:
            raise ASRUnavailable(INSTALL_HINT) from e

        _ensure_hf_mirror()
        cuda_ok = _setup_gpu_dll_dirs() if self.device in ('auto', 'cuda') else False

        # 决定 device / compute_type 候选，按可靠性顺序尝试
        attempts = []
        if self.device in ('auto', 'cuda') and cuda_ok:
            ct = self.compute_type if self.compute_type != 'auto' else 'float16'
            attempts.append(('cuda', ct))
            attempts.append(('cuda', 'int8_float16'))
        # 总是保留 CPU 兜底
        cpu_ct = self.compute_type if self.compute_type not in ('auto', 'float16', 'int8_float16') else 'int8'
        attempts.append(('cpu', cpu_ct))

        last_err = None
        for dev, ct in attempts:
            try:
                self._model = WhisperModel(self.model_name, device=dev, compute_type=ct,
                                           download_root=self.download_root)
                self.using_gpu = (dev == 'cuda')
                if self.log:
                    self.log.info("ASR 就绪：%s device=%s compute=%s" % (self.model_name, dev, ct))
                return
            except Exception as e:
                last_err = e
                if self.log:
                    self.log.warn("ASR 加载失败(device=%s compute=%s)：%s" % (dev, ct, e))
                continue
        raise ASRUnavailable("加载 ASR 模型失败：%s\n%s" % (last_err, INSTALL_HINT))

    # ---------- 转写 ----------
    def transcribe(self, path, progress=None):
        """转写单个音/视频文件。返回 (segments:list[Segment], info_dict)。
        progress(done_sec, total_sec) 可用于细粒度进度。"""
        if self._model is None:
            self.load()
        lang = None if self.language in ('auto', '', None) else self.language
        seg_iter, info = self._model.transcribe(
            path, language=lang, beam_size=self.beam_size,
            vad_filter=self.vad_filter, word_timestamps=False,
        )
        total = float(getattr(info, 'duration', 0.0) or 0.0)
        out = []
        for s in seg_iter:                 # 生成器：边解码边产出
            text = (s.text or '').strip()
            if text:
                out.append(Segment(s.start, s.end, text))
            if progress and total > 0:
                progress(min(total, float(s.end)), total)
        meta = {
            'language': getattr(info, 'language', '') or (lang or ''),
            'language_probability': float(getattr(info, 'language_probability', 0.0) or 0.0),
            'duration': total,
        }
        return out, meta


def srt_timestamp(sec):
    sec = max(0.0, float(sec))
    h = int(sec // 3600); sec -= h * 3600
    m = int(sec // 60); sec -= m * 60
    s = int(sec); ms = int(round((sec - s) * 1000))
    if ms == 1000:
        s += 1; ms = 0
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def segments_to_srt(segments):
    lines = []
    for i, seg in enumerate(segments, 1):
        lines.append(str(i))
        lines.append("%s --> %s" % (srt_timestamp(seg.start), srt_timestamp(seg.end)))
        lines.append(seg.text)
        lines.append("")
    return "\n".join(lines)


def segments_to_text(segments):
    return "\n".join(seg.text for seg in segments)
