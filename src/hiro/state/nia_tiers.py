"""N.I.A 试镜各档的近期成绩，选档时参考（用户 12-06 定「改选档规则」；开关 HIRO_NIA_TIER_HISTORY，缺省关）。

12-06 Mac 账号 3：选档规则是「投票够得上的最高档」（参考 MaaGakumasu），连着两局 N.I.A PRO 第 1 次试镜都选了档 3（要第 1 名），
每局 4 次都第 2、差第 1 名 300–700 分，各用掉 4 张再挑戦チケット后培育结束。再挑戦是同一档重打，原有「失败过就降档」
（choose_audition 的 failed）只在重进选档页时生效，从来没触发。

这里按账号记每场试镜的结果（模式 produce-004 / 005、场次 mid1 / mid2 / final、档位编号、过没过），每次结果页都记（记录不改打法）；
开关打开时，选档跳过「近期同一场这一档失败 ≥ MIN_FAIL 次、一次都没过」的档。文件：HIRO_HOME/nia-tier-history.json，
保留 KEEP_DAYS 天、每个键最多 MAX_PER_KEY 条。还没识别出账号时不记、不跳。"""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path

SWITCH = "HIRO_NIA_TIER_HISTORY"
FILE = "nia-tier-history.json"
KEEP_DAYS = 14
MAX_PER_KEY = 20
MIN_FAIL = 2


def enabled() -> bool:
    return os.environ.get(SWITCH, "0").strip().lower() in ("1", "true", "on", "yes")


def path(home: Path | None = None) -> Path:
    if home is None:
        from hiro.cli.home import hiro_home

        home = hiro_home()
    return Path(home) / FILE


def _account(home: Path | None) -> str | None:
    from hiro.state import idol_locks

    return idol_locks.current_account(home)


def _load(p: Path) -> dict:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def key(account: str, mode: str, stage: str) -> str:
    return f"{account}|{mode}|{stage}"


def record(mode: str | None, stage: str | None, number: int | None, passed: bool, *, home: Path | None = None,
           now: float | None = None) -> bool:  # fmt: skip
    """记一次试镜结果；缺账号 / 模式 / 场次 / 档位就不记。写不进去不影响跑局。返回记没记。"""
    account = _account(home)
    if not (account and mode and stage) or number is None:
        return False
    now = time.time() if now is None else now
    p = path(home)
    data = _load(p)
    rows = [r for r in data.get(key(account, mode, stage), []) if now - float(r.get("t") or 0) <= KEEP_DAYS * 86400]
    rows.append({"n": int(number), "ok": bool(passed), "t": now})
    data[key(account, mode, stage)] = rows[-MAX_PER_KEY:]
    with contextlib.suppress(OSError):
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        return True
    return False


def failing(mode: str | None, stage: str | None, *, home: Path | None = None, now: float | None = None) -> set[int]:
    """近期同一场里失败 ≥ MIN_FAIL 次、一次都没过的档位编号。"""
    account = _account(home)
    if not (account and mode and stage):
        return set()
    now = time.time() if now is None else now
    fails: dict[int, int] = {}
    oks: set[int] = set()
    for r in _load(path(home)).get(key(account, mode, stage), []):
        if now - float(r.get("t") or 0) > KEEP_DAYS * 86400:
            continue
        n = int(r.get("n"))
        if r.get("ok"):
            oks.add(n)
        else:
            fails[n] = fails.get(n, 0) + 1
    return {n for n, c in fails.items() if c >= MIN_FAIL and n not in oks}
