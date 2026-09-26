# -*- coding: utf-8 -*-
"""任务编排：扫描→加载模型→分类整理；进度/暂停/取消/运行锁/增量。"""
import os, time, shutil, collections
from .models import (FileResult, CAT_PERSON, CAT_GROUP, CAT_OTHER, CAT_KEY,
                     ST_NEW, ST_DONE, ST_MOVED, ST_DUP, ST_FAIL, VIDEO_EXT)
from .scanner import iter_files, count_files
from .ledger import Ledger
from .reporter import Reporter
from .decoder import open_image, sniff_kind
from . import classifier, organizer, hashing, video_engine


class Runner:
    def __init__(self, cfg, gallery, face_engine, scene_engine, logger,
                 on_phase=None, on_progress=None, on_counts=None):
        self.cfg = cfg
        self.gallery = gallery
        self.fe = face_engine
        self.se = scene_engine
        self.log = logger
        self.on_phase = on_phase
        self.on_progress = on_progress
        self.on_counts = on_counts
        self._pause = False
        self._cancel = False
        self.counts = collections.Counter()

    def pause(self): self._pause = True
    def resume(self): self._pause = False
    def cancel(self): self._cancel = True

    def _wait_if_paused(self):
        while self._pause and not self._cancel:
            time.sleep(0.2)

    def _phase(self, p):
        self.log.info("阶段: %s" % p)
        if self.on_phase:
            self.on_phase(p)

    def _tick(self, done, total, current, emit_counts=False):
        if self.on_progress:
            self.on_progress(done, total, current)
        if emit_counts and self.on_counts:
            self.on_counts(dict(self.counts))

    def _archive(self, src):
        """把已成功整理的原文件移入归档目录，保留相对路径（移动，不删除）。"""
        try:
            a = os.path.abspath(src)
            root = next((r for r in self._arch_roots if a == r or a.startswith(r + os.sep)), None)
            rel = os.path.relpath(a, root) if root else os.path.basename(a)
            prefix = os.path.basename(root) if root else ""
            tgt = os.path.join(self._arch_base, prefix, rel) if prefix else os.path.join(self._arch_base, rel)
            os.makedirs(os.path.dirname(tgt), exist_ok=True)
            if os.path.exists(tgt):
                b, e = os.path.splitext(tgt); i = 1
                while os.path.exists("%s_%d%s" % (b, i, e)): i += 1
                tgt = "%s_%d%s" % (b, i, e)
            shutil.move(src, tgt)
        except Exception as ex:
            self.log.warn("归档原文件失败: %s (%s)" % (src, str(ex)[:100]))

    @staticmethod
    def _pid_alive(pid):
        if pid <= 0:
            return False
        try:
            import psutil                   # 可选依赖，装了就用
            return psutil.pid_exists(pid)
        except ImportError:
            pass
        if os.name == 'nt':
            # 注意：Windows 上 os.kill(pid, 0) 会终止进程，绝不能用来探活
            import ctypes
            SYNCHRONIZE = 0x00100000
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(SYNCHRONIZE, False, int(pid))
            if h:
                k32.CloseHandle(h)
                return True
            return k32.GetLastError() == 5   # ACCESS_DENIED = 进程存在但无权限
        try:
            os.kill(pid, 0)                  # POSIX：信号 0 仅探活
            return True
        except OSError:
            return False

    @classmethod
    def _lock_stale(cls, lock):
        """锁文件里的进程已不存在（或是本进程遗留）→ 视为陈旧锁。"""
        try:
            pid = int(open(lock, encoding='utf-8').read().split()[0])
        except Exception:
            return True                     # 内容损坏，按陈旧处理
        if pid == os.getpid():
            return True                     # 本进程遗留（UI 已保证同进程不并发）
        return not cls._pid_alive(pid)

    def run(self):
        cfg = self.cfg
        out = cfg.output
        if not out:
            self.log.error("未设置输出目录"); return {"error": "no_output"}
        os.makedirs(out, exist_ok=True)
        lock = os.path.join(out, '.picsort.lock')
        if os.path.exists(lock):
            if self._lock_stale(lock):
                self.log.warn("检测到上次异常退出留下的运行锁，已自动清理。")
                try: os.remove(lock)
                except Exception: pass
            else:
                self.log.error("检测到运行锁 %s —— 已有任务正在运行该输出目录；请等它结束。" % lock)
                return {"error": "locked"}
        with open(lock, 'w', encoding='utf-8') as f:
            f.write("%d %s" % (os.getpid(), time.ctime()))

        # 归档（整理后把原文件移入“已整理”）——仅复制模式有意义
        self._arch_base = ""
        self._arch_roots = []
        if cfg.archive_originals and cfg.copy_mode == 'copy':
            self._arch_base = cfg.archive_dir or os.path.join(
                os.path.dirname(os.path.abspath(out)), "_PicSort_已整理")
            self._arch_roots = [os.path.abspath(p) for p in cfg.inputs if p]
            bn = os.path.basename(self._arch_base.rstrip("\\/"))
            if bn and bn not in cfg.exclude_dirs:
                cfg.exclude_dirs.append(bn)   # 别把归档目录又扫进来
            self.log.info("整理后将把已整理的原文件移入: %s" % self._arch_base)

        try:
            self._phase("扫描计数")
            total = count_files(cfg)
            self.log.info("待处理候选文件: %d" % total)

            self._phase("加载模型")
            try:
                self.fe.load()
            except Exception as e:
                self.log.warn("人脸引擎加载失败（将无法识别人物，按合照/其他人粗分）: %s" % str(e)[:160])
            try:
                self.se.load()
            except Exception as e:
                self.log.warn("CLIP 加载失败（无脸图将按尺寸粗分）: %s" % str(e)[:160])

            ledger = Ledger(os.path.join(out, '.picsort_ledger.db'))
            rep = Reporter(out)
            self._phase("分类整理")

            done = new = skip = fail = 0
            incremental = (cfg.mode != 'overwrite')

            for src in iter_files(cfg):
                if self._cancel:
                    break
                self._wait_if_paused()
                if self._cancel:
                    break
                done += 1
                try:
                    size = os.path.getsize(src); mtime = os.path.getmtime(src)
                except Exception:
                    size, mtime = 0, 0.0
                try:
                    if incremental:
                        h = ledger.fastpath_hit(src, size, mtime)
                        if h:
                            skip += 1
                            rep.row(FileResult(src, ST_DONE, note="fastpath"))
                            self._tick(done, total, src); continue
                        h = hashing.full_hash(src)
                        rec = ledger.get_by_hash(h)
                        if rec:
                            status = ST_MOVED if rec[1] != src else ST_DUP
                            ledger.remember_path(src, size, mtime, h)
                            skip += 1
                            rep.row(FileResult(src, status, category=rec[4], person=rec[5], year=rec[6], dst=rec[7]))
                            self._tick(done, total, src); continue
                    else:
                        h = hashing.full_hash(src)

                    ext = os.path.splitext(src)[1].lower()
                    kind = sniff_kind(src)                 # 按内容判断，扩展名说谎也认得对
                    is_video = (ext in VIDEO_EXT) or (kind == 'video')
                    if is_video and not cfg.include_videos:
                        skip += 1
                        rep.row(FileResult(src, ST_DONE, note="跳过-真实为视频(未勾选包含视频)"))
                        self._tick(done, total, src); continue
                    if is_video:
                        cat, person, year, sim, note = video_engine.classify_video(
                            src, self.fe, self.gallery, self.se, cfg)
                    else:
                        img = open_image(src)
                        cat, person, year, sim, note = classifier.classify(
                            src, img, self.fe, self.gallery, self.se, cfg)
                    # 分类开关：被关闭的分类统一落入「其他」
                    key = CAT_KEY.get(cat)
                    if key and key != 'other' and not (cfg.categories or {}).get(key, True):
                        note = ("%s; " % note if note else "") + "分类「%s」已关闭→其他" % cat
                        cat, person = CAT_OTHER, ""
                    dst = organizer.place(out, src, cat, person, year, cfg.year_split,
                                          move=(cfg.copy_mode == 'move'), is_video=is_video)
                    ledger.add(h, src, size, mtime, cat, person, year, dst, ST_NEW)
                    rep.row(FileResult(src, ST_NEW, cat, person, sim, year, dst, note))
                    if self._arch_base:
                        self._archive(src)
                    if cat == CAT_PERSON:
                        key = "人物/" + person
                    elif cat == CAT_GROUP and person:
                        key = "合照/" + person
                    else:
                        key = cat

                    self.counts[key] += 1
                    new += 1
                    self._tick(done, total, src, emit_counts=True)
                    if new % 100 == 0:
                        self.log.info("已新增 %d ..." % new)
                except Exception as e:
                    fail += 1
                    self.log.warn("处理失败: %s (%s)" % (src, str(e)[:120]))
                    rep.unreadable(src, str(e)[:160])
                    rep.row(FileResult(src, ST_FAIL, note=str(e)[:80]))
                    self._tick(done, total, src)

            summary = {"总候选": total, "新增": new, "跳过": skip, "失败": fail, "已取消": self._cancel}
            for k, v in sorted(self.counts.items()):
                summary[k] = v
            try:
                rep.finalize(summary)
            except Exception:
                pass
            rep.close(); ledger.close()
            self.log.info("完成：新增 %d，跳过 %d，失败 %d%s" %
                          (new, skip, fail, "（已取消）" if self._cancel else ""))
            return summary
        finally:
            try: os.remove(lock)
            except Exception: pass
