# 技术方案｜PicSort（照片智能分类工具）

> 对应 PRD v0.2。目标：把已验证的 `auto_sort_v3` 引擎产品化为 PySide6 本地桌面应用，支持人物样本录入、输入/输出配置、进度、日志/产物、增量幂等、打包。

---

## 1. 技术栈

| 层 | 选型 | 说明 |
|---|---|---|
| 语言 | Python 3.11 | 与现有脚本一致 |
| GUI | PySide6 (Qt6) | 原生桌面、可打包 |
| 人脸 | insightface(buffalo_l) + onnxruntime-gpu/cpu | 检测+512维特征 |
| 场景 | open_clip(ViT-B-32, laion2b) + torch | 零样本判风景/截图/聊天/表情包/其他 |
| 图像 | Pillow + pillow-heif | HEIC/截断容错 |
| 存储 | SQLite(标准库 sqlite3) | 增量台账 |
| 打包 | PyInstaller(onedir) | torch/onnx 体积大，onedir 比 onefile 稳 |

---

## 2. 工程结构

```
PicSort/
  main.py                 入口：起 QApplication + 主窗口
  requirements.txt
  run.bat                 开发期启动
  build.bat               PyInstaller 打包
  README.md
  TECH_DESIGN.md
  picsort/
    __init__.py
    models.py             共享 dataclass（Person/FileResult/RunConfig/Progress…）
    config.py             RunConfig 读写(JSON) + 预设
    logutil.py            日志(控制台+文件+Qt 信号回调)
    decoder.py            统一解码(PIL/HEIF/截断容错)
    hashing.py            快速指纹 + 全量哈希(blake2b)
    ledger.py             SQLite 台账（增量幂等核心）
    gallery.py            人物底库：录入/CRUD/持久化/比对
    face_engine.py        insightface 封装（懒加载、GPU 自适应）
    scene_engine.py       open_clip 封装（懒加载）
    classifier.py         分类决策（人脸→人物/自己/合照/其他人；无脸→CLIP）
    organizer.py          目标路径计算 + 复制/移动 + 重名处理
    reporter.py           report.csv / unreadable.txt / README_产物说明 / 摘要
    scanner.py            递归扫描 + 排除
    runner.py             编排：进度回调/暂停/取消/运行锁/续跑
    ui/
      __init__.py
      worker.py           QThread 包装 runner，转信号
      main_window.py      QMainWindow + 四页签
      gallery_tab.py      人物库（录入+框脸预览）
      config_tab.py       输入/输出/规则
      run_tab.py          进度条+实时日志+计数+控制
      result_tab.py       摘要+打开产物
```

---

## 3. 数据模型与持久化

### 3.1 RunConfig（JSON 预设）
```json
{
  "inputs": ["F:\\相册"],
  "exclude_dirs": ["PicSort_Output", "Sorted", "Sorted_AI2", "_deprecated"],
  "output": "F:\\相册\\PicSort_Output",
  "mode": "incremental",            // incremental | overwrite
  "copy_mode": "copy",              // copy | move
  "year_split": true,
  "include_videos": false,
  "categories": {                    // 开关 + 显示名
    "self": true, "group": true, "person": true, "others": true,
    "scenery": true, "chat": true, "screenshot": true, "meme": true, "other": true
  },
  "self_threshold": 0.30,
  "device": "auto"                   // auto | cuda | cpu
}
```

### 3.2 人物底库 gallery/
```
gallery/
  meta.json                 # [{name, threshold, note, is_self, samples:[文件名...]}]
  index.npz                 # {name: ndarray[k,512]}  每人 k 条样本向量(L2归一化)
  samples/<name>/*.jpg      # 原始样例图(用于回看/重建)
```
- 比对：对一张待测脸 e，`score(name)=max_k cos(e, index[name][k])`；取最大且≥阈值者为命中。

### 3.3 台账 ledger（SQLite，`<output>/.picsort_ledger.db`）
```sql
CREATE TABLE files(
  hash TEXT PRIMARY KEY,      -- blake2b(全量或快速指纹升级后)
  src  TEXT, size INTEGER, mtime REAL,
  category TEXT, person TEXT, year TEXT, dst TEXT,
  status TEXT, processed_at TEXT
);
CREATE INDEX idx_src ON files(src);
CREATE TABLE pathcache(           -- 快路径：path+size+mtime -> hash
  src TEXT PRIMARY KEY, size INTEGER, mtime REAL, hash TEXT
);
```

### 3.4 report.csv 列
`源路径, 归属(新增/跳过-已处理/跳过-改名移动/跳过-重复/失败), 分类, 人物, 相似度, 年份, 目标路径, 依据`

---

## 4. 分类决策算法（classifier）

```
def classify(path, img, gallery, cfg) -> (category, person, year, note):
  ext = 后缀
  if ext == .gif: return 表情包
  faces = face_engine.faces(img)        # 过滤掉过小/低分的脸
  n = len(faces)
  if n >= 1:
     matched = []                        # [(person_name, score)]
     for f in faces:
        name, score = gallery.best_match(f)   # 跨所有登记人取最优
        if name and score>=阈值(name): matched.append((name,score))
     if n >= 2:
        return 合照, "", note(faces=n)         # 合照不区分谁
     # n==1
     if matched:
        name = matched[0][0]
        return ("自己" if is_self(name) else f"人物/{name}"), name, sim
     return 其他人, "", sim
  # n==0
  lab = scene_engine.label(img)          # 聊天记录/屏幕截图/风景/表情包/其他
  if is_chat_name(path): lab = 聊天记录
  elif is_shot_name(path) and lab not in (聊天,截图): lab = 屏幕截图
  return lab
```
- 年份：EXIF→文件名(日期/时间戳)→mtime；仅对 `自己/合照/其他人/风景/人物/*` 建年份子层（按 cfg.year_split）。
- 目标：`<output>/<category>[/<year>]/<file>`；人物类为 `<output>/人物/<name>[/<year>]/<file>`。

---

## 5. 增量与幂等流程（runner + ledger）

```
对每个扫描到的 src:
  if cfg.mode == overwrite: 直接分类(忽略台账)
  else (incremental):
     rec = ledger.pathcache.get(src)
     if rec and rec.size==size(src) and rec.mtime==mtime(src):
         status=跳过-已处理; continue          # 快路径，不读文件
     h = hashing.full(src)                      # 仅新增/变更才算
     if ledger.has(h):
         status = (台账内 src 不同 ? 跳过-改名移动 : 跳过-重复)
         ledger.upsert_pathcache(src,h)         # 记住新路径，下次走快路径
         continue
     # 新文件
     cat,person,year,note = classify(...)
     dst = organizer.place(src, cat, person, year)   # 复制(默认)/移动
     ledger.insert(h, src, ..., cat, person, year, dst, status=新增)
  reporter.write_row(...)
```
- 完全覆盖模式：输出到全新/另起目录，不就地覆盖；如勾"清空旧输出"需二次确认。
- 运行锁：`<output>/.picsort.lock`（含 pid+时间）；存在则拒绝并发启动。
- 续跑：进程中断后，已写台账的不再处理（与增量同机制）。

---

## 6. 并发与 UI 线程模型

- 重活（扫描/模型推理/拷贝）在 `Worker(QThread)` 里跑，**绝不阻塞 UI**。
- Worker 信号：
  - `sig_phase(str)`、`sig_progress(done:int, total:int, current:str)`
  - `sig_counts(dict)`（各分类累计）
  - `sig_log(level:str, msg:str)`
  - `sig_finished(summary:dict)` / `sig_error(str)`
- 控制：`pause()/resume()/cancel()` 设标志位，runner 在循环点检查。
- 模型懒加载放在 Worker 线程首次用时（避免主线程卡）。

---

## 7. 错误处理与日志

- 解码失败/损坏文件：计入 `unreadable.txt`（路径+原因），不中断。
- 每文件 try/except 包裹；异常只影响该文件。
- 日志三级 INFO/WARN/ERROR：同时落 `run_log.txt` 与界面日志面板（经 sig_log）。
- 编码：全程 UTF-8；Windows 控制台输出兜 try。

---

## 8. 打包方案

- 首选 `PyInstaller --onedir`（torch+onnxruntime 体积大，onefile 启动慢且易出 dll 问题）。
- 关键点：
  - hidden-import / collect：`insightface`, `onnxruntime`, `open_clip`, `torch`, `pillow_heif`。
  - onnxruntime-gpu 的 cuDNN/cuBLAS：随附 `nvidia-*-cu12` 的 dll，或运行时 `add_dll_directory`（沿用脚本里的做法）。
  - 模型权重不打进包，**首次运行联网下载并缓存**到用户目录；离线分发可预置缓存。
- 产物：`dist/PicSort/PicSort.exe` + 依赖目录；可再用 Inno Setup 做安装包（可选）。
- `build.bat` 提供一键打包；详见文件内注释。

---

## 9. 里程碑（与 PRD §10 对齐）

- **M1 引擎库化**：core/* 从 v3 抽出，命令行可跑通（无 UI）。
- **M2 UI MVP**：四页签 + Worker 串起来；人物录入(框脸)、配置、进度、日志、结果、增量台账。
- **M3 打包**：build.bat 出 onedir 可执行。
- **M4 打磨**：阈值校准、预设、结果页抽查纠错（v1）。

---

## 10. 测试要点

- 小样本集回归：含 本人/他人/合照/风景/聊天截图/普通截图/表情包/食物。
- 增量：跑一次→手工挪动/删除部分产物→新增几张→再跑：仅新增被处理、手工调整零丢失、报告归属正确。
- 中文路径、HEIC(含错扩展名)、0 字节/截断文件、超大库(1万+)不崩。
- GPU/CPU 两路径都能跑（CPU 给慢提示）。
