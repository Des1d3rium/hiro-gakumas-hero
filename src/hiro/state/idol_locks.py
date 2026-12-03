"""偶像卡在某个模式里锁着的记录（N197，12-03 Mac 第 44 张【初志貫徹】雨夜燕 N.I.A PRO）。

第 1 步「次へ」持续灰（opening.step1，N188）时记下 (偶像卡, 模式范围)；下一次同一张卡开同一个模式，开局前准备（prepare_start）
在写编成之前就停下、写明原因，不再白写 11 分钟编成、再花几分钟在偶像一览里按名字找（锁着的卡发灰带锁图标，按图认不出）。
记录 TTL_DAYS 天后作废：锁可能因为玩家推进解开了。文件：HIRO_HOME/idol-locks.json。
范围：hif（H.I.F 选拔 / 本战）、nia:<难度>、hajime:<难度>。偶像卡 id 去掉 skin- 前缀，和开局编成方案里的 idol_card_id 一致。"""

from __future__ import annotations

import contextlib
import json
import math
import os
import time
from pathlib import Path

TTL_DAYS = 3
FILE = "idol-locks.json"
FUTURE_SLACK_S = 60  # 时间戳比现在晚多少秒以内算时钟误差；再晚按坏记录处理


def path(home: Path | None = None) -> Path:
    if home is None:
        from hiro.cli.home import hiro_home

        home = hiro_home()
    return Path(home) / FILE


def card_key(idol: str) -> str:
    """i_card-skin-atbm-2-000 → i_card-atbm-2-000（开局编成方案里的 idol_card_id）。"""
    return idol.replace("i_card-skin-", "i_card-", 1)


def key(idol: str, scope: str) -> str:
    """文件里的键：card_key(idol)|scope。"""
    return f"{card_key(idol)}|{scope}"


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_atomic(p: Path, data: dict) -> None:
    """同目录临时文件 + os.replace（同 master_update._write_json_atomic；那边要拉进模拟器，这里只要几行所以不引）。
    临时文件名带 pid，开局命令和别的进程同时写也不会写到同一个临时文件。写不成功不留临时文件、不动原文件。"""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def record(idol: str, scope: str, *, home: Path | None = None, now: float | None = None) -> None:
    p = path(home)
    data = _load(p)
    data[key(idol, scope)] = {"at": time.time() if now is None else now}
    with contextlib.suppress(OSError):  # 记不下来不影响停机本身
        _write_atomic(p, data)


def clear(idol: str, scope: str, *, home: Path | None = None) -> None:
    """删掉这条记录（第 1 步认到第 2 步：卡其实能选，记录作废）。没有这条就不写文件。"""
    p = path(home)
    data = _load(p)
    if data.pop(key(idol, scope), None) is None:
        return
    with contextlib.suppress(OSError):
        _write_atomic(p, data)


def locked(idol: str, scope: str, *, home: Path | None = None, now: float | None = None) -> float | None:
    """TTL_DAYS 天内记过锁着：返回记下的时刻；过期、时间戳是未来（超过 60 秒）、不是有限数字都按没有记录。"""
    row = _load(path(home)).get(key(idol, scope))
    if not isinstance(row, dict):
        return None
    raw = row.get("at")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    try:
        t = float(raw)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(t):
        return None
    cur = time.time() if now is None else now
    age = cur - t  # 负数：记录时间在未来
    return t if -FUTURE_SLACK_S <= age < TTL_DAYS * 86400 else None


def scope_for(mode: str, difficulty: str | None) -> str | None:
    """开局命令的模式 → 范围；初 / N.I.A 不知道难度时 None（不查，免得误拦）。"""
    if mode == "hif":
        return "hif"
    return f"{mode}:{difficulty}" if mode in ("hajime", "nia") and difficulty else None
