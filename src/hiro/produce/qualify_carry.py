"""本战开局：从对应的那局选拔把画面上读不到的两样带过来——定制 P 道具、每张卡的定制明细（哪几项、几级）。

本战是另一局任务、另一份 trace，账本从空的开始；牌组一览只读得到「有没有定制」，P 道具整局没有地方读。
12-28 本战 3d68 因此两轮都少一件定制 P 道具（items=1）、两张定制过的卡按没定制算。

认「对应的那局」只凭牌组：本战第一次读到的整副牌，必须和那局选拔最后记的牌组逐张一样（卡和强化）。
对不上就什么都不带：带错比缺更糟。初始的固有道具由 HifCore._seed_idol_item 放，其余 P 道具只在培育里起作用，不带。
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from hiro.state.events import deck_keys

logger = logging.getLogger("hiro.produce.qualify_carry")

QUALIFY, MAIN = "produce-007", "produce-008"
CUSTOM = "customize_pitem-"
MAX_RUNS = 8  # 只看同偶像最近这么多局


def _run(d: Path) -> dict:
    try:
        run = json.loads((d / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return run if isinstance(run, dict) else {}


def _earlier_runs(cur: Path) -> list[list[Path]]:
    """同偶像（账号都记了就要一致）、比这一局早开的各局，新的在前；每局是它的各段 trace，后面的段在前。"""
    base = re.sub(r"-r\d+$", "", cur.name)
    first = _run(cur.parent / base)
    me = {**_run(cur), **{k: v for k, v in first.items() if v}}
    idol, account, started = me.get("idol"), me.get("account"), me.get("started")
    if not idol or not isinstance(started, (int, float)):
        return []
    runs: dict[str, list[tuple[float, Path]]] = {}
    for f in cur.parent.glob("*/run.json"):
        d = f.parent
        name = re.sub(r"-r\d+$", "", d.name)
        run = _run(d) if name != base else {}
        at = run.get("started")
        if run.get("idol") != idol or not isinstance(at, (int, float)) or at >= started:
            continue
        if account and run.get("account") and run["account"] != account:
            continue
        if run.get("mode") not in (None, "qualify"):  # 本战的记录不读，也不占 MAX_RUNS；旧记录没写模式，看它的局面
            continue
        runs.setdefault(name, []).append((at, d))
    ordered = sorted(runs.values(), key=lambda segs: max(at for at, _ in segs), reverse=True)
    return [[d for _, d in sorted(segs, key=lambda s: s[0], reverse=True)] for segs in ordered[:MAX_RUNS]]


def _last_produce(segments: list[Path]) -> dict | None:
    """这一局最后记下的培育局面（带牌组的）。"""
    for d in segments:
        try:
            lines = (d / "steps.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                step = json.loads(line)
            except ValueError:
                continue
            produce = (step.get("state_after") or step.get("state") or {}).get("produce") or {}
            if produce.get("deck"):
                return produce
    return None


def carry(trace_dir: Path, produce: dict) -> tuple[dict, str]:
    """（要写进 produce 的字段, 说明）。没有对应的选拔、或没有要带的：字段为空。"""
    deck = produce.get("deck") or []
    if produce.get("mode") != MAIN or not deck:
        return {}, ""
    from hiro.loop.reduce import carry_customize

    for segments in _earlier_runs(Path(trace_dir)):
        last = _last_produce(segments)
        # 牌组逐张一样（卡和强化）。不比定制徽章：选拔账本可能漏记最后一次特別指導，给不给明细由 carry_customize 按画面徽章定
        if last is None or last.get("mode") != QUALIFY or deck_keys(last["deck"]) != deck_keys(deck):
            continue
        out: dict = {}
        items = list(produce.get("items") or [])
        custom = [i for i in last.get("items") or [] if str(i).startswith(CUSTOM)]
        if any(str(i).startswith(CUSTOM) for i in items):
            custom = []
        if custom:
            out["items"] = [*items, *custom]
            if "pitem_triggers" in last:
                out["pitem_triggers"] = last["pitem_triggers"]
        made = carry_customize(last["deck"], deck)
        added = sum(bool(a.get("customize")) and not b.get("customize") for a, b in zip(made, deck, strict=True))
        if added:
            out["deck"] = made
        if not out:
            return {}, ""
        return out, f"本战账本：从选拔 {segments[0].name} 带来定制 P 道具 {len(custom)} 件、{added} 张卡的定制明细"
    return {}, "本战账本：没找到牌组逐张一样的选拔记录，定制 P 道具和定制明细不带（按没有算）"
