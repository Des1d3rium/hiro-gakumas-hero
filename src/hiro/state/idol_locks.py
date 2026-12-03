"""偶像卡在某个模式里锁着的记录（N197，12-03 Mac 第 44 张【初志貫徹】雨夜燕 N.I.A PRO）。

第 1 步「次へ」持续灰（opening.step1，N188）时记下 (偶像卡, 模式范围)；下一次同一张卡开同一个模式，开局前准备（prepare_start）
在写编成之前就停下、写明原因，不再白写 11 分钟编成、再花几分钟在偶像一览里按名字找（锁着的卡发灰带锁图标，按图认不出）。
记录 TTL_DAYS 天后作废：锁可能因为玩家推进解开了。文件：HIRO_HOME/idol-locks.json。
范围：hif（H.I.F 选拔 / 本战）、nia:<难度>、hajime:<难度>。偶像卡 id 去掉 skin- 前缀，和开局编成方案里的 idol_card_id 一致。"""

from __future__ import annotations

import json
import time
from pathlib import Path

TTL_DAYS = 3
FILE = "idol-locks.json"


def path(home: Path | None = None) -> Path:
    if home is None:
        from hiro.cli.home import hiro_home

        home = hiro_home()
    return Path(home) / FILE


def card_key(idol: str) -> str:
    """i_card-skin-atbm-2-000 → i_card-atbm-2-000（开局编成方案里的 idol_card_id）。"""
    return idol.replace("i_card-skin-", "i_card-", 1)


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record(idol: str, scope: str, *, home: Path | None = None, now: float | None = None) -> None:
    p = path(home)
    data = _load(p)
    data[f"{card_key(idol)}|{scope}"] = {"at": time.time() if now is None else now}
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass  # 记不下来不影响停机本身


def locked(idol: str, scope: str, *, home: Path | None = None, now: float | None = None) -> float | None:
    """TTL_DAYS 天内记过锁着：返回记下的时刻；否则 None。"""
    row = _load(path(home)).get(f"{card_key(idol)}|{scope}")
    if not isinstance(row, dict) or not isinstance(row.get("at"), (int, float)):
        return None
    t = float(row["at"])
    return t if (time.time() if now is None else now) - t < TTL_DAYS * 86400 else None


def scope_for(mode: str, difficulty: str | None) -> str | None:
    """开局命令的模式 → 范围；初 / N.I.A 不知道难度时 None（不查，免得误拦）。"""
    if mode == "hif":
        return "hif"
    return f"{mode}:{difficulty}" if mode in ("hajime", "nia") and difficulty else None
