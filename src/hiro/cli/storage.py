"""初星助手「设置 · 存储空间」（用户 11-28）：看截图、日志这些占了多少，按任务删，按设置自动清理。

都在 HIRO_HOME 里：
- jobs/<任务>/：job.json、events.jsonl、usage.json、out.json 是任务记录；review.html 是复盘页；子目录（frames 画面、calib 排查截图、
  deck-list 牌组截图）都算截图。
- work/traces/<trace>/：frames/ 是截图，其余（steps.jsonl、考试记忆、run.json、刷回忆结果）是对局记录，续打和成绩要用。
- work/reports/：运行日志。work/cache/：识别用的索引缓存，删了会重建。
- 仓库的 reports/live/daily/<时间>/：日常每项前后的截图（按时间归到那次日常任务）。

设置（settings.json，Go 的设置插件写）：shots / daily_shots：off（缺省）/ 7d / all；error_shots_off：true = 出错时也不留画面；
log_days："7" / "30"（缺省）/ "0"（不删）；storage_cap："1" / "2"（缺省）/ "5" / "0"（不限，单位 GB）。
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

from hiro.cli.registry import CliError

GB = 1000**3
MB = 1000**2
DAY = 86400
RECORD_FILES = ("job.json", "events.jsonl", "usage.json", "out.json")
LIVE_STATES = ("running", "paused", "takeover", "stopping")
PRODUCE_KINDS = ("hif", "hajime", "nia", "tower")
LOG_SUFFIXES = (".log", ".out", ".err", ".txt")  # 「日志保留天数」删的文件
STALE_RUNNING_S = DAY  # job.json 还写着在跑、但开始超过一天：服务没收尾（崩了），不当在跑


CAP_CHOICES = ("1", "2", "5", "10", "20", "0")  # 设置页「自动清理上限」能选的（GB）


def _settings(home: Path) -> dict:
    try:
        s = json.loads((Path(home) / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return s if isinstance(s, dict) else {}


def prefs(home: Path) -> dict:
    """存储相关的设置，认不出的值按缺省。"""
    s = _settings(home)

    def pick(key, allowed, default):
        v = str(s.get(key) or "")
        return v if v in allowed else default

    return {
        "shots": pick("shots", ("off", "7d", "all"), "off"),
        "daily_shots": pick("daily_shots", ("off", "7d", "all"), "off"),
        "keep_error": not s.get("error_shots_off", False),
        "log_days": int(pick("log_days", ("7", "30", "0"), "30")),
        "cap_gb": int(pick("storage_cap", CAP_CHOICES, "2")),  # 自动清理上限（GB），0 = 不限；缺省 2 GB（用户 11-29）
    }


def env_from_settings(home: Path) -> dict[str, str]:
    """任务的环境变量（hiro.shots 读）：设置页上看到的就是实际用的，盖过启动环境。"""
    p = prefs(home)
    return {
        "HIRO_SAVE_SHOTS": p["shots"],
        "HIRO_SAVE_DAILY_SHOTS": p["daily_shots"],
        "HIRO_SHOTS_KEEP_ERROR": "1" if p["keep_error"] else "0",
    }


# ---------------------------------------------------------------- 统计


def _size(p: Path) -> tuple[int, int]:
    """(字节, 文件数)；目录递归。读不到的跳过。"""
    if p.is_file():
        try:
            return p.stat().st_size, 1
        except OSError:
            return 0, 0
    total = n = 0
    if p.is_dir():
        for f in p.rglob("*"):
            try:
                if f.is_file():
                    total += f.stat().st_size
                    n += 1
            except OSError:
                continue
    return total, n


def _images(p: Path) -> int:
    return sum(1 for f in p.rglob("*") if f.suffix.lower() in (".jpg", ".jpeg", ".png")) if p.is_dir() else 0


def _repo() -> Path:
    from hiro.cli.paths import REPO

    return REPO


def _daily_root() -> Path:
    return _repo() / "reports" / "live" / "daily"


def _job_time(jid: str) -> float | None:
    try:
        return datetime.strptime(jid[:15], "%Y%m%d-%H%M%S").timestamp()
    except ValueError:
        return None


class Job:
    """一个任务在磁盘上的东西。"""

    def __init__(self, home: Path, d: Path):
        self.dir, self.id = d, d.name
        try:
            self.rec = json.loads((d / "job.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.rec = {}
        self.kind = str(self.rec.get("kind") or "")
        self.state = str(self.rec.get("state") or "")
        params = self.rec.get("params") or {}
        trace = str(params.get("trace") or "")
        # 只认单层名字：删的时候不能删到 traces 外面（「.」是 traces 本身，「C:x」是别的盘，11-28 review）
        if not trace or trace in (".", "..") or any(x in trace for x in ("/", "\\", "..", ":")):
            trace = self.id
        self.trace = home / "work" / "traces" / trace
        self.agent_frames = home / "work" / "agent-frames"  # hiro job frame 给模型看的画面副本，文件名以任务编号开头
        self.started = self.rec.get("started_at") or _job_time(self.id) or 0.0
        self.ended = self.rec.get("ended_at")
        self.daily_dirs: list[Path] = []

    @property
    def running(self) -> bool:
        """还在跑（含暂停）：记了进程号就看进程还在不在（暂停到第二天的也保护，CodeRabbit #215）；
        没记进程号的旧记录按开始时间，超过一天当服务没收尾。"""
        if self.state not in LIVE_STATES or self.ended:
            return False
        pid = self.rec.get("pid")
        if isinstance(pid, int) and pid > 0:
            return _pid_alive(pid)
        return time.time() - self.started < STALE_RUNNING_S

    def shot_paths(self) -> list[Path]:
        # 任务目录下的子目录是截图；放着 out.json 的是一键全收集各步的结果，不算截图、不删（#215 review）
        out = (
            [p for p in self.dir.iterdir() if p.is_dir() and not (p / "out.json").is_file()]
            if self.dir.is_dir()
            else []
        )
        if (self.trace / "frames").is_dir():
            out.append(self.trace / "frames")
        if self.agent_frames.is_dir():
            out += sorted(self.agent_frames.glob(f"{self.id}-*.jpg"))
        return out + self.daily_dirs

    def record_paths(self) -> list[Path]:
        out = [self.dir / f for f in RECORD_FILES if (self.dir / f).is_file()]
        if self.trace.is_dir():
            out += [p for p in self.trace.iterdir() if p.name != "frames"]
        return out

    def review_path(self) -> Path:
        return self.dir / "review.html"


def _jobs(home: Path) -> list[Job]:
    root = Path(home) / "jobs"
    jobs = [Job(home, d) for d in sorted(root.iterdir())] if root.is_dir() else []
    # 日常截图按时间归到那次日常任务（目录名是开始时间，任务开始后几秒内建）
    daily = [j for j in jobs if j.kind == "daily"]
    if daily and _daily_root().is_dir():
        for d in _daily_root().iterdir():
            t = _job_time(d.name)
            if t is None or not d.is_dir():
                continue
            owner = next((j for j in reversed(daily) if j.started - 5 <= t <= (j.ended or j.started + DAY)), None)
            if owner is not None:
                owner.daily_dirs.append(d)
    return jobs


def _locked(jobs: list[Job]) -> set[str]:
    """记录不能删的任务：在跑的；每种培育最近一次打完（done）之后的所有任务（能接着打：续打要读前面每一段的对局记录，
    选过的卡、打过的考试都从那里来。11-28 review：原来只锁最近一个，续打过一次的局，前一段可以被「整局删掉」）。"""
    from hiro.cli.jobs import RESUME_CHAIN, RESUME_CHAIN_MAX_AGE_S

    out = {j.id for j in jobs if j.running}
    now = time.time()
    # 只锁续打真会接上的：hif / hajime / nia（偶像之路续打不读上一段），且停下不超过两天（再早的续打也不接，#215 review）
    for kind in RESUME_CHAIN:
        for j in reversed([j for j in jobs if j.kind == kind]):
            if j.state == "done":
                break
            if now - (j.ended or j.started) <= RESUME_CHAIN_MAX_AGE_S:
                out.add(j.id)
    return out


def usage(home: Path) -> dict:
    home = Path(home)
    jobs = _jobs(home)
    locked = _locked(jobs)
    rows, shots_total, record_total, review_total = [], 0, 0, 0
    for j in reversed(jobs):  # 新的在前
        sb = sn = rb = 0
        for p in j.shot_paths():
            b, _ = _size(p)
            sb += b
            sn += _images(p)
        for p in j.record_paths():
            rb += _size(p)[0]
        vb = _size(j.review_path())[0]
        shots_total, record_total, review_total = shots_total + sb, record_total + rb, review_total + vb
        rows.append({
            "id": j.id, "kind": j.kind, "state": j.state, "summary": str(j.rec.get("summary") or ""),
            "started_at": j.started, "ended_at": j.ended, "running": j.running, "resumable": j.id in locked and not j.running,
            "shots": sb, "shot_count": sn, "record": rb, "review": vb, "total": sb + rb + vb,
        })  # fmt: skip
    logs = _size(home / "work" / "reports")[0]
    cache = _size(home / "work" / "cache")[0]
    known = {"jobs", "work"}
    other = sum(_size(p)[0] for p in home.iterdir() if p.name not in known) if home.is_dir() else 0
    other += sum(_size(p)[0] for p in (home / "work").iterdir() if p.name not in ("traces", "reports", "cache")) \
        if (home / "work").is_dir() else 0  # fmt: skip
    # 没归到任务的截图 / 记录（任务目录删了、trace 还在的老局；没对上任务的日常截图）
    owned = {j.trace.name for j in jobs}
    for t in (home / "work" / "traces").iterdir() if (home / "work" / "traces").is_dir() else ():
        if t.name not in owned:
            shots_total += _size(t / "frames")[0]
            record_total += _size(t)[0] - _size(t / "frames")[0]
    claimed = {d for j in jobs for d in j.daily_dirs}
    if _daily_root().is_dir():
        shots_total += sum(_size(d)[0] for d in _daily_root().iterdir() if d not in claimed)
    cats = [
        {"id": "shots", "bytes": shots_total},
        {"id": "logs", "bytes": logs},
        {"id": "cache", "bytes": cache},
        {"id": "review", "bytes": review_total},
        {"id": "record", "bytes": record_total},
        {"id": "other", "bytes": other},
    ]
    try:
        free = shutil.disk_usage(home).free  # 「数据目录」一节写所在盘还剩多少（设计 2026-12-07 2.2）
    except OSError:
        free = 0
    return {"home": str(home), "total": sum(c["bytes"] for c in cats), "categories": cats, "jobs": rows,
            "prefs": prefs(home), "free": free}  # fmt: skip


# ---------------------------------------------------------------- 删


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _rm(p: Path) -> int:
    """删掉 p，返回实际腾出的字节（有删不掉的文件时按删前删后的差算，CodeRabbit #215）。"""
    b = _size(p)[0]
    try:
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()
    except OSError:
        pass
    return b - _size(p)[0] if p.exists() else b


def _drop_shots(j: Job) -> int:
    return sum(_rm(p) for p in j.shot_paths()) + _rm(j.review_path())


def _drop_frames(j: Job) -> int:
    """自动清理用：只删截图，复盘页留着（复盘页里的分数和决策删了就只能按记录重生成，#215 review）。"""
    return sum(_rm(p) for p in j.shot_paths())


def delete(home: Path, ids: list[str], what: str) -> dict:
    """what = shots：截图和复盘页；all：整个任务（在跑的不动；能接着打的只删截图）。"""
    if what not in ("shots", "all"):
        raise CliError("bad_args", f"不认识要删什么：{what}", "写 shots（只删截图）或 all（整局删掉）", exit_code=2)
    jobs = {j.id: j for j in _jobs(home)}
    locked = _locked(list(jobs.values()))
    freed, done, kept, skipped, partial = 0, [], [], [], []
    for jid in ids:
        j = jobs.get(jid)
        if j is None:
            skipped.append(jid)
            continue
        if j.running:
            skipped.append(jid)
            continue
        freed += _drop_shots(j)
        if what == "all" and jid not in locked:
            freed += sum(_rm(p) for p in j.record_paths())
            _rm(j.trace)
            _rm(j.dir)
        elif what == "all":
            kept.append(jid)
        left = [p for p in j.shot_paths() if p.exists() and any(p.iterdir() if p.is_dir() else [p])]
        if what == "all" and jid not in locked:
            left += [p for p in (j.dir, j.trace) if p.exists()]
        if left:  # 有删不掉的（文件被占用之类）：如实报，不算删好了（CodeRabbit #215）
            partial.append(jid)
            continue
        done.append(jid)
    return {"freed": freed, "deleted": done, "kept_record": kept, "skipped": skipped, "partial": partial}


def clear_cache(home: Path) -> dict:
    return {"freed": _rm(Path(home) / "work" / "cache")}


def after_job(home: Path, jid: str, ok: bool) -> int:
    """任务结束：截图设成不保存时，正常结束的删光；出错停下的按设置留最后几张（hiro.shots）或也删。返回删了多少字节。"""
    p = prefs(home)
    if p["shots"] != "off":
        return 0
    j = next((x for x in _jobs(home) if x.id == jid), None)
    if j is None or (not ok and p["keep_error"]):
        return 0
    # 日常截图由 run_daily 自己按每项成败删；关键点击失败 / 补点过的前后帧（calib/*-press-*）留着，按总量上限清（#460）
    return sum(_rm(x) for x in _shots_but_press(j) if x not in j.daily_dirs)


def _shots_but_press(j: Job) -> list[Path]:
    """任务的截图，排查截图目录里换成「除关键点击前后帧以外的子目录 / 文件」。"""
    from hiro import shots

    out: list[Path] = []
    for x in j.shot_paths():
        kids = list(x.iterdir()) if x.is_dir() and x.parent == j.dir else []
        if any(shots.is_press_frames(k) for k in kids):
            out += [k for k in kids if not shots.is_press_frames(k)]
        else:
            out.append(x)
    return out


def prune(home: Path, now: float | None = None) -> dict:
    """按设置清理：截图 / 日常截图「留 7 天」到期的删；日志超过天数的删；总量超过上限时从最旧的任务删截图。在跑的不动。"""
    now = time.time() if now is None else now
    home = Path(home)
    p = prefs(home)
    freed = 0
    jobs = [j for j in _jobs(home) if not j.running]
    for j in jobs:
        age = now - (j.ended or j.started)
        if p["shots"] == "7d" and age > 7 * DAY:
            freed += sum(_rm(x) for x in j.shot_paths() if x not in j.daily_dirs) + _rm(j.review_path())
        if p["daily_shots"] == "7d" and age > 7 * DAY:
            freed += sum(_rm(x) for x in j.daily_dirs)
    if p["log_days"]:
        logs = home / "work" / "reports"
        for f in logs.rglob("*") if logs.is_dir() else ():
            try:
                # 只删日志文本：reports/runs/*.json 是每局的成绩 / 模型用量和费用，不算日志（11-28 review）
                if f.is_file() and f.suffix in LOG_SUFFIXES and now - f.stat().st_mtime > p["log_days"] * DAY:
                    freed += _rm(f)
            except OSError:
                continue
    if p["cap_gb"]:
        total = usage(home)["total"]
        # 「出错留画面」时最近一局出错停下的截图不自动删（N90：运行环境也算进总占用，缺省 2 GB 时每次都删光，
        # 停机帧日志说存了、文件已经没了）
        failed = [j for j in jobs if j.state == "failed"] if p["keep_error"] else []
        keep = failed[-1].id if failed else None
        for j in jobs:  # 旧的在前
            if total <= p["cap_gb"] * GB:
                break
            if j.id == keep:
                continue
            got = _drop_frames(j)
            total -= got
            freed += got
    return {"freed": freed}


# ------------------------------------------------------------------ 换数据目录（设计稿 2026-12-07-data-dir-setting-design.md 2.2）

MOVE_SUBDIR = "初星助手数据"  # 选的文件夹不是空的：放进它下面的这个子文件夹
MOVE_SPARE = 200 * MB  # 目标盘复制完还要剩这么多
PENDING_DELETE = ".pending-delete-old.json"  # 新目录里：要删的旧目录，初星助手下次启动时删（finishHomeMove）
MOVED_MARK = "已搬走.txt"  # 旧目录里：数据已经搬到哪（卸载程序看到它就不把这份旧副本当成数据）
SKIP_FILES = {"service.json"}  # 后台服务的端口和令牌：新目录里由新服务重写
SKIP_SUFFIXES = (".lock",)
GROWING_SUFFIXES = (".log",)  # 搬的途中界面 / 服务还可能往里写：只要求新文件不比复制时短


def _tree_size(root: Path) -> tuple[int, int]:
    files = size = 0
    for p in root.rglob("*"):
        if p.is_file() and not p.is_symlink():
            files += 1
            size += p.stat().st_size
    return files, size


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _move_target(home: Path, picked: Path, app_dir: Path | None) -> Path:
    """选的文件夹不存在或是空的：直接用；不是空的：用它下面的「初星助手数据」（也得是空的或不存在）。
    app_dir（Windows 安装目录）：只许用 <安装目录>/data，别的位置卸载时会被 RMDir /r 不问就删掉（终审 Important 4）。"""
    from hiro.cli.home import has_data

    picked = Path(picked)
    if _inside(picked, home):
        raise CliError("bad_target", "新位置在现在的数据目录里面", "换一个数据目录外面的文件夹", exit_code=2)
    if not picked.exists() or (picked.is_dir() and not any(picked.iterdir())):
        dest = picked
    elif not picked.is_dir():
        raise CliError("bad_target", f"{picked} 不是文件夹", "选一个文件夹", exit_code=2)
    elif has_data(picked):
        raise CliError(
            "bad_target", f"{picked} 里已经有初星助手的数据", "换一个空文件夹，或者先把那份数据挪走", exit_code=2
        )
    else:
        dest = picked / MOVE_SUBDIR
        if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
            raise CliError("bad_target", f"{dest} 已经存在而且不是空的", "换一个空文件夹", exit_code=2)
    if app_dir is not None and _inside(dest, app_dir) and dest.resolve() != (Path(app_dir) / "data").resolve():
        raise CliError(
            "bad_target",
            f"{dest} 在初星助手的安装目录里，卸载时会被一起删掉",
            f"放到安装目录外面，或者就用 {Path(app_dir) / 'data'}",
            exit_code=2,
        )
    return dest


def _skip(rel: Path) -> bool:
    return rel.name in SKIP_FILES or rel.name.endswith(SKIP_SUFFIXES) or rel.name == MOVED_MARK


def _copy_tree(home: Path, dest: Path) -> int:
    """逐个复制（指向文件 location.json 只在系统目录根上跳过）；返回复制的文件数。"""
    from hiro.cli.home import POINTER, system_dir

    n = 0
    is_sys = home == system_dir()
    for p in sorted(home.rglob("*")):
        rel = p.relative_to(home)
        if _skip(rel) or (is_sys and rel == Path(POINTER)) or rel == Path(PENDING_DELETE):
            continue
        q = dest / rel
        if p.is_symlink():
            q.parent.mkdir(parents=True, exist_ok=True)
            q.symlink_to(os.readlink(p))
        elif p.is_dir():
            q.mkdir(parents=True, exist_ok=True)
        else:
            q.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, q)
            n += 1
    return n


def _verify_copy(home: Path, dest: Path) -> None:
    from hiro.cli.home import POINTER, system_dir

    is_sys = home == system_dir()
    for p in home.rglob("*"):
        rel = p.relative_to(home)
        if (
            not p.is_file()
            or p.is_symlink()
            or _skip(rel)
            or (is_sys and rel == Path(POINTER))
            or rel == Path(PENDING_DELETE)
        ):
            continue
        q = dest / rel
        if not q.is_file():
            raise OSError(f"核对不上（没复制过去）：{rel}")
        a, b = p.stat().st_size, q.stat().st_size
        if b != a and not (rel.name.endswith(GROWING_SUFFIXES) and b <= a):
            raise OSError(f"核对不上（大小不一样）：{rel}")


def _replace_prefix(text: str, old: Path, dest: Path) -> str:
    """old 的几种写法（file:// 网址、原样、正斜杠）换成 dest 的同一种写法；Windows 上不分大小写（盘符、用户名大小写可能不同）。"""
    import re

    flags = re.IGNORECASE if os.name == "nt" else 0
    # file:// 网址先换（里面含着路径本身，先换路径会把网址换成没编码的中文 / 空格）
    for a, b in ((old.as_uri(), dest.as_uri()), (str(old), str(dest)), (old.as_posix(), dest.as_posix())):
        text = re.sub(re.escape(a), lambda _m, b=b: b, text, flags=flags)
    return text


def _fix_abs_paths(dest: Path, old: Path) -> int:
    """数据目录里记着旧绝对路径的地方换成新位置，返回改了几处：
    - 运行环境（src/.venv）是可编辑安装：site-packages 里的 .pth、direct_url.json；
    - 分离式发布的素材包：src/.hiro-assets-pack 指针、Mac 上的 src/assets/pack 链接（终审 Critical 1）。"""
    changed = 0
    venv = dest / "src" / ".venv"
    files = (list(venv.rglob("*.pth")) + list(venv.rglob("direct_url.json"))) if venv.is_dir() else []
    ptr = dest / "src" / ".hiro-assets-pack"
    if ptr.is_file():
        files.append(ptr)
    for p in files:
        try:
            text = p.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            continue
        new = _replace_prefix(text, old, dest)
        if new != text:
            p.write_text(new, encoding="utf-8")
            changed += 1
    link = dest / "src" / "assets" / "pack"
    if link.is_symlink():
        target = os.readlink(link)
        new_target = _replace_prefix(target, old, dest)
        if new_target != target:
            link.unlink()
            link.symlink_to(new_target)
            changed += 1
    return changed


def _venv_python(home: Path) -> Path:
    return home / "src" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _check_runtime(dest: Path) -> None:
    """新目录的运行环境 import hiro 得是新目录里的源码（改 .pth 没换到就会悄悄用旧目录的，旧目录一删就起不来，终审 Important 7）。"""
    import subprocess

    py = _venv_python(dest)
    if not py.exists():
        return
    try:
        r = subprocess.run([str(py), "-c", "import hiro, sys; sys.stdout.write(hiro.__file__)"],
                           capture_output=True, text=True, timeout=120, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as e:
        raise OSError(f"新位置的运行环境起不来：{e}") from e
    got = Path((r.stdout or "").strip())
    if r.returncode != 0 or not str(got) or not _inside(got, dest):
        raise OSError(f"新位置的运行环境还在用旧目录的程序（{got or r.stderr.strip()[-200:]}）")


def _clear_dir(root: Path, keep: set[str]) -> None:
    for p in root.iterdir():
        if p.name in keep:
            continue
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()


def move_home(home: Path, picked: Path, *, write_pointer: bool, delete_old: bool, app_dir: Path | None = None) -> dict:
    """把整个数据目录复制到新位置、逐个文件核对、改写记着旧绝对路径的地方、试一次新位置的运行环境；
    write_pointer 时记下新位置（下次启动用它）。旧目录留着并写「已搬走」标记；delete_old 时在新目录留待删标记，
    初星助手下次启动时删（当场删不掉：界面开着旧目录的日志、跑这条命令的 python 也在旧 .venv 里，终审 Important 2）。
    任何一步失败：删掉复制了一半的新目录，旧目录和指向文件不动。有任务在跑时不搬。调用方负责先停后台服务、搬完重启。"""
    from hiro.cli import home as home_mod

    home = Path(home)
    if any(j.running for j in _jobs(home)):
        raise CliError("busy", "有任务在跑，不能换数据目录", "等任务结束（或停掉）再换", exit_code=2)
    dest = _move_target(home, picked, Path(app_dir) if app_dir else None)
    _files, size = _tree_size(home)
    probe = dest
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < size + MOVE_SPARE:
        raise CliError(
            "no_space",
            f"新位置所在的盘只剩 {free / GB:.1f} GB，数据有 {size / GB:.1f} GB",
            "换一个空间够的盘，或者先在存储空间里删些截图",
            exit_code=2,
        )
    created = not dest.exists()
    try:
        dest.mkdir(parents=True, exist_ok=True)
        copied = _copy_tree(home, dest)
        _verify_copy(home, dest)
        fixed = _fix_abs_paths(dest, home)
        _check_runtime(dest)
    except (OSError, shutil.Error) as e:
        if created:
            shutil.rmtree(dest, ignore_errors=True)
        else:
            _clear_dir(dest, set())
        raise CliError("move_failed", f"复制数据没成功：{e}", "旧的数据目录没动，可以换个位置再试") from None
    if write_pointer:
        home_mod.write_pointer(dest)
    with contextlib.suppress(OSError):
        (home / MOVED_MARK).write_text(str(dest) + "\n", encoding="utf-8")
    if delete_old:
        mark = {"old": str(home), "keep_pointer": home == home_mod.system_dir()}
        (dest / PENDING_DELETE).write_text(json.dumps(mark, ensure_ascii=False), encoding="utf-8")
    return {"from": str(home), "to": str(dest), "files": copied, "bytes": size, "paths_fixed": fixed,
            "pointer": write_pointer, "deleted_old": "pending" if delete_old else False}  # fmt: skip
