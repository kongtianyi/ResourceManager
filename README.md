# 资源管家 (ResourceHub)

本地、离线的个人资源管理工具（PySide6 桌面应用）。从"照片智能分类"起步，现已扩展为多模态资源管理：**照片管理**、**音频管理**、**文档管理**、**全局搜索**四大模块共享一套统一索引，另有 CLIP **语义找图**与**人脸搜索**。

> 全部计算在本机完成，针对 NVIDIA GPU（如 4090）做了加速；源文件只读不改，整理类操作均为"复制/移动"，不做永久删除。

📖 详细操作说明见 [docs/使用手册.md](docs/使用手册.md)，路线图见 [docs/迭代计划.md](docs/迭代计划.md)。

## 模块一览

### 🖼 照片管理（InsightFace 人脸 + CLIP 场景）
- **人物库**：录入本人/家人/朋友样例（自动框脸、可点选目标脸），建底库用于识别。
- **人脸聚类标注**：一键扫脸 → 聚类 → 给每组代表脸打标"是谁" → 记忆为后续识别依据。
- **整理任务 / 结果**（配置与运行同屏）：多输入目录、增量/覆盖、复制/移动、按年份分层、分类开关、GPU/CPU、进度+日志+断点续跑。
- **抽查纠错**：缩略图翻看分类结果，一键改分类/改人物（移动文件+回写台账），可把纠正的人脸学进人物库；结果页可导出重复照片清单。
- **阈值校准**：人物库一键用现有样本做留一验证，自动建议每人识别阈值。
- 分类：自己 / 合照&lt;甲&乙&gt; / 人物&lt;姓名&gt; / 其他人 / 风景 / 聊天记录 / 屏幕截图 / 表情包 / 其他，按年份分子文件夹。
- **画面文字(OCR)**：对目录内图片用 RapidOCR 识别文字并写入统一索引（无文字的自动跳过）；可选同时识别**视频画面**（字幕 / PPT / 录屏）——按间隔抽帧、静止画面不重复识别、连续出现的同一句合并为带起止时间的片段。

### 🎧 音频管理（faster-whisper ASR）
- 对目录内音频（及视频音轨）批量转写为带时间戳的文本，生成 `.txt` / `.srt`，并写入统一索引。
- 增量：路径+大小+mtime 未变跳过；改名/移动（同指纹）复用旧转写免重转。

### 🔎 全局搜索（跨模态）
- 一个搜索框同时搜音频转写 + 图片/视频画面 OCR + 文档，按文件返回；音视频命中显示**时间戳**（视频区分「语音」与「画面」命中，画面命中直接预览那一帧并框出文字），图片命中显示**区域**并给缩略图预览。
- 可按类型筛选（全部 / 音视频 / 图片），双击打开文件或定位文件夹。

## 统一资源索引与归一化

核心是 `picsort/resindex.py`，把不同模态归一化到同一套表：

- **结构归一化**：`assets`（资产）+ `units`（可搜索文本单元）。同一文件按来源（`asr` 语音 / `ocr` 画面 / `doc` 文档）各存一行资产、各自增量，视频的语音转写与画面文字互不覆盖；旧库首次打开自动迁移。`units` 的定位符按模态二选一——音视频用时间戳 `t_start/t_end`，图片用区域框 `x/y/w/h`，均可空，于是同一套表与搜索逻辑覆盖全部类型。
- **文本归一化**：入库与查询都做 `NFKC`（统一全角/半角、字符变体）+ 大小写折叠 + 空白压缩；存归一化文本供匹配、保留原文供展示（"ＡＢＣ" 能被 "abc" 搜到）。
- **搜索引擎**：FTS5 + trigram（≥3 字符词，快）；含 <3 字符的词（如中文两字词"预算"）自动改走 `LIKE`，保证召回。FTS5 不可用时整体回退 `LIKE`。

## 环境与安装（Python 3.11, Windows）

```bash
pip install -r requirements.txt

# GPU（推荐，4090）：
pip install torch --index-url https://download.pytorch.org/whl/cu124
pip install onnxruntime-gpu nvidia-cudnn-cu12 nvidia-cublas-cu12 nvidia-cuda-runtime-cu12
```

依赖要点：
- 照片人脸/场景：`insightface`、`onnxruntime-gpu`、`open_clip_torch`、`torch`
- 音频转写：`faster-whisper`（CTranslate2，GPU 依赖上面的 cudnn/cublas；解码音视频需系统可用 ffmpeg，PyAV 通常自带）
- 图片 OCR：`rapidocr-onnxruntime`（复用 onnxruntime-gpu）

首次使用各功能会联网下载对应模型（InsightFace buffalo_l、CLIP ViT-B-32、Whisper large-v3≈3GB、RapidOCR 模型），缓存在用户目录，之后离线可用。国内拉 Whisper 模型默认走 `hf-mirror.com`（已在代码中设置，可用环境变量 `HF_ENDPOINT` 覆盖）。

## 运行

```bash
python main.py        # 或双击 run.bat
check.bat             # 门禁：语法编译 + pytest 单测（tests/）
```

典型流程：先在侧边栏「建立索引」里的画面文字 / 音频转写 / 文档抽取各跑一遍 → 到「全局搜索」（Ctrl+K）按关键字找文件。

界面导航按使用频率分三组：**搜索**（全局 / 语义 / 人脸）→ **照片整理**（人物库 → 聚类标注 → 整理任务 → 结果 → 抽查纠错）→ **建立索引**。侧边栏底部显示后台任务状态，运行中的页面带 ● 标记。

## 打包为 exe

```bash
build_logged.bat      # PyInstaller onedir，含 GPU 依赖；产物在 dist\资源管家(PicSort)\
```

模型权重不打包，首次启动下载缓存。

## 数据位置（均在仓库之外，不会上传）

- 人物底库 / 各模块上次配置：`%USERPROFILE%\.picsort\`
- 统一资源索引：`%USERPROFILE%\.picsort\resource_index.db`
- Whisper 模型缓存：`%USERPROFILE%\.picsort\asr_models\`
- 照片整理的台账/日志/报告：输出目录下 `.picsort_ledger.db`、`run_log.txt`、`report.csv` 等
- 转写产物：各目录下 `_ASR转写\`；OCR 文本（若导出）：`_OCR文本\`

## 目录结构

```
PicSort/
├── main.py                 # 入口
├── requirements.txt
├── run.bat / build_logged.bat
├── index.html              # 产品介绍页
├── picsort/
│   ├── resindex.py         # 统一资源索引（归一化 + 跨模态搜索）
│   ├── decoder.py hashing.py logutil.py models.py config.py
│   ├── face_engine.py scene_engine.py classifier.py cluster.py
│   ├── organizer.py runner.py scanner.py reporter.py ledger.py video_engine.py
│   ├── audio/              # ASR：asr.py runner.py worker.py
│   ├── ocr/               # OCR：engine.py runner.py worker.py video.py（视频抽帧+片段合并）
│   └── ui/                 # PySide6 界面（main_window + 各页签 + widgets 共用组件 + theme 主题）
```

## 备注
- 源文件只复制不删改；"逻辑删除"指移动到归档目录（可逆），永久删除由用户自行执行。
- 同一输出目录请勿同时跑两个照片任务（已用运行锁防并发）。
- HEIC（含扩展名为 .jpg 的 HEIC）、截断图均有兜底；0 字节/损坏文件会被识别并跳过。
