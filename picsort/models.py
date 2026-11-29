# -*- coding: utf-8 -*-
"""共享数据结构与常量。"""
from dataclasses import dataclass, field
from typing import List, Dict

# 顶层分类（即输出文件夹名）。"人物" 为特殊：实际落在 人物/<name>/
CAT_SELF = "自己"
CAT_GROUP = "合照"
CAT_PERSON = "人物"
CAT_OTHERS = "其他人"
CAT_SCENERY = "风景"
CAT_CHAT = "聊天记录"
CAT_SCREENSHOT = "屏幕截图"
CAT_MEME = "表情包"
CAT_OTHER = "其他"

# 所有类别都按年份再分子文件夹（聊天记录/屏幕截图/表情包/其他 也不再例外）
YEAR_CATS = {CAT_SELF, CAT_GROUP, CAT_OTHERS, CAT_SCENERY, CAT_PERSON,
             CAT_CHAT, CAT_SCREENSHOT, CAT_MEME, CAT_OTHER}

# 分类 ↔ RunConfig.categories 开关键 的映射（"other" 为兜底，不可关闭）
CAT_KEY = {CAT_SELF: 'self', CAT_GROUP: 'group', CAT_PERSON: 'person',
           CAT_OTHERS: 'others', CAT_SCENERY: 'scenery', CAT_CHAT: 'chat',
           CAT_SCREENSHOT: 'screenshot', CAT_MEME: 'meme', CAT_OTHER: 'other'}

# 归属状态
ST_NEW = "新增"
ST_DONE = "跳过-已处理"
ST_MOVED = "跳过-已处理(改名/移动)"
ST_DUP = "跳过-重复内容"
ST_FAIL = "失败"

IMG_EXT = {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tif', '.tiff', '.gif', '.heic', '.heif'}
VIDEO_EXT = {'.mp4', '.mov', '.avi', '.mkv', '.3gp', '.m4v', '.wmv'}
# 音频模块支持的纯音频扩展名；视频音轨复用 VIDEO_EXT
AUDIO_EXT = {'.mp3', '.wav', '.m4a', '.flac', '.aac', '.ogg', '.oga', '.opus',
             '.wma', '.aiff', '.aif', '.ape', '.amr', '.mka', '.wv', '.ac3'}

DEFAULT_EXCLUDE = ["PicSort_Output", "Sorted", "Sorted_All", "Sorted_AI",
                   "Sorted_AI2", "Sorted_AI_dupes", "_deprecated"]


@dataclass
class Person:
    name: str
    threshold: float = 0.30
    note: str = ""
    is_self: bool = False
    samples: List[str] = field(default_factory=list)   # 样例图文件名（位于 gallery/samples/<name>/）


@dataclass
class RunConfig:
    inputs: List[str] = field(default_factory=list)
    output: str = ""
    exclude_dirs: List[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    mode: str = "incremental"        # incremental | overwrite
    copy_mode: str = "copy"          # copy | move
    year_split: bool = True
    include_videos: bool = False
    self_threshold: float = 0.30     # 未单独设阈值的人物默认用它
    device: str = "auto"             # auto | cuda | cpu
    archive_originals: bool = False  # 整理后把"已成功整理"的原文件移入归档目录（仅复制模式）
    archive_dir: str = ""            # 归档目录；留空则默认 <输出目录同级>\_PicSort_已整理
    categories: Dict[str, bool] = field(default_factory=lambda: {
        "self": True, "group": True, "person": True, "others": True,
        "scenery": True, "chat": True, "screenshot": True, "meme": True, "other": True,
    })


@dataclass
class AudioConfig:
    """音频管理模块的运行配置。"""
    inputs: List[str] = field(default_factory=list)   # 要扫描的目录
    output: str = ""                  # 转写文件(txt/srt)输出目录；留空=各目录下 _ASR转写
    exclude_dirs: List[str] = field(default_factory=lambda: ["_ASR转写", "_deprecated"])
    include_videos: bool = True       # 是否也转写视频里的音轨
    mode: str = "incremental"         # incremental(增量) | overwrite(全量重转)
    model: str = "large-v3"           # faster-whisper 模型名或本地路径
    language: str = "auto"            # auto 自动检测 | zh | en | ...
    device: str = "auto"              # auto | cuda | cpu
    compute_type: str = "auto"        # auto -> cuda:float16 / cpu:int8
    write_txt: bool = True            # 生成纯文本转写
    write_srt: bool = True            # 生成带时间戳字幕
    beam_size: int = 5
    vad_filter: bool = True           # 用 VAD 去静音，转写更干净更快
    diarize: bool = False             # 说话人分离（可选，需安装 pyannote.audio 并配置 HF_TOKEN）


@dataclass
class OCRConfig:
    """图片 OCR 模块的运行配置。"""
    inputs: List[str] = field(default_factory=list)
    output: str = ""                  # 可选：导出识别文本(.txt)的目录；留空=各目录 _OCR文本
    exclude_dirs: List[str] = field(default_factory=lambda: [
        "_OCR文本", "_ASR转写", "_deprecated", "Sorted_AI2", "PicSort_Output"])
    mode: str = "incremental"         # incremental | overwrite
    device: str = "auto"              # auto | cuda | cpu
    min_score: float = 0.5            # 低于该置信度的文本块丢弃
    write_txt: bool = False           # 是否额外导出每图识别文本
    include_videos: bool = False      # 同时识别视频画面中的文字（字幕/PPT/录屏）
    video_interval: float = 2.0       # 视频抽帧间隔（秒）
    video_max_frames: int = 3600      # 单个视频最多识别的帧数（防超长视频卡太久）


@dataclass
class DocsConfig:
    """文档管理模块的运行配置。"""
    inputs: List[str] = field(default_factory=list)
    exclude_dirs: List[str] = field(default_factory=lambda: [
        "_deprecated", "PicSort_Output", "_ASR转写", "_OCR文本"])
    mode: str = "incremental"         # incremental | overwrite


@dataclass
class FileResult:
    src: str
    status: str
    category: str = ""
    person: str = ""
    sim: float = 0.0
    year: str = ""
    dst: str = ""
    note: str = ""


@dataclass
class Progress:
    phase: str = ""
    done: int = 0
    total: int = 0
    current: str = ""
    counts: Dict[str, int] = field(default_factory=dict)
