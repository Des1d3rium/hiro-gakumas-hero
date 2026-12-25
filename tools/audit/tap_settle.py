"""连拍（HIRO_TAP_BURST，hiro.devices.tap_burst）统计：点击 / 滑动后画面多久停下来。

    python tools/audit/tap_settle.py <任务目录>/calib/tap-burst [更多目录]

「停」= 从这一帧起，后面每一帧和最后一帧的差都不超过阈值。分两处量：整屏，和点击处周围（光圈特效；滑动看终点）。
只统计拍满的；很快又点了下一下、没拍满的单列「被打断」（算进去会把等待时间算短）。
最后一帧仍和前一帧不同的记成「没停」（一直在动的页面，或 3 秒不够），不算进耗时。
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

STILL = 2.0  # 灰度平均绝对差，同 hiro.produce.ops.STABLE_THRESHOLD
NEAR = 70  # 点击处上下左右各看这么远


def settle_ms(frames: list[tuple[int, np.ndarray]], still: float = STILL) -> int | None:
    """[(毫秒, 灰度图)] 从早到晚 → 停下来的那一帧的毫秒；没停、帧太少、尺寸变了（横竖屏）或点击处不在画面里返回 None。"""
    if len(frames) < 3 or not frames[-1][1].size or any(f.shape != frames[-1][1].shape for _, f in frames):
        return None
    last = frames[-1][1]
    out = None
    for ms, f in reversed(frames[:-1]):
        if float(cv2.absdiff(f, last).mean()) > still:
            break
        out = ms
    return out


def read_burst(d: Path) -> tuple[dict, list[tuple[int, np.ndarray]]] | None:
    """一次连拍；tap.json 坏了（进程正写着就退出）返回 None，坏图跳过。"""
    try:
        meta = json.loads((d / "tap.json").read_text(encoding="utf-8"))
    except ValueError:
        return None
    frames = []
    for p in sorted(d.glob("*.jpg"), key=lambda p: int(p.stem)):
        data = np.fromfile(str(p), np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE) if data.size else None
        if img is not None:
            frames.append((int(p.stem), img))
    return meta, frames


def near(meta: dict, frames: list[tuple[int, np.ndarray]]) -> list[tuple[int, np.ndarray]]:
    x, y = meta["at"][-2:]
    return [(ms, f[max(0, y - NEAR) : y + NEAR, max(0, x - NEAR) : x + NEAR]) for ms, f in frames]


def summarize(roots: list[Path]) -> list[dict]:
    """按（页面, 动作）汇总：[{page, kind, n, cut, screen: [毫秒], near: [毫秒], moving, near_moving}]。"""
    rows: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"n": 0, "cut": 0, "screen": [], "near": [], "moving": 0, "near_moving": 0}
    )
    for d in sorted(p.parent for r in roots for p in r.rglob("tap.json")):
        if (got := read_burst(d)) is None:
            continue
        meta, frames = got
        r = rows[meta["page"], meta["kind"]]
        r["n"] += 1
        if not meta.get("full") or len(frames) < 3:
            r["cut"] += 1
            continue
        a, b = settle_ms(frames), settle_ms(near(meta, frames))
        if a is None:
            r["moving"] += 1
        else:
            r["screen"].append(a)
        if b is None:
            r["near_moving"] += 1
        else:
            r["near"].append(b)
    return [{"page": p, "kind": k, **v} for (p, k), v in sorted(rows.items())]


def _fmt(v: list[int]) -> str:
    return f"{statistics.median(v):.0f} / {max(v)}" if v else "-"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("roots", nargs="+", type=Path)
    rows = summarize(ap.parse_args(argv).roots)
    if not rows:
        print("没有连拍：先设 HIRO_TAP_BURST=1 跑一局")
        return 1
    print(
        "| 页面 | 动作 | 次数 | 被打断 | 整屏停 中位 / 最长 ms | 点击处停 中位 / 最长 ms | 整屏没停 | 点击处没停 |\n|---|---|---|---|---|---|---|---|"
    )
    for r in rows:
        print(
            f"| {r['page']} | {r['kind']} | {r['n']} | {r['cut']} | {_fmt(r['screen'])} | {_fmt(r['near'])} | {r['moving']} | {r['near_moving']} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
