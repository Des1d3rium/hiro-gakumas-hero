"""遮挡批量检查：在选卡框截图上叠点击光圈，看卡格会不会漏读、漏了能不能自己发现。

    python tools/audit/occlusion.py --page remove <截图或目录>...
    python tools/audit/occlusion.py --page enhance <截图或目录>... --effect 有光圈.jpg 没光圈.jpg --at 535 968 --shift -10

缺省的光圈是程序画的；--effect 从两张实机截图相减抠一个真的（--at 是光圈中心，--shift 是第二张里同一内容的 y 偏移）。
截图只在本机读，不进仓库。目录递归找 jpg / png；读不出 6 张卡以上的截图跳过。

漏格分两种：中间漏（行没排满，看得出来）和最后一张漏（看不出来，要靠重扫 / 张数核对）。
"""

from __future__ import annotations

import argparse
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import cv2
import numpy as np

HALF = 64  # 光圈块的半边长
CENTER = (-37, 29)  # 光圈中心相对类别字母左上角（12-24 实机：字母 (572, 939)、点击 (535, 968)）
SUFFIXES = (".jpg", ".jpeg", ".png")


def imread(path) -> np.ndarray | None:
    data = np.fromfile(str(path), np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def holes(cards: list[dict]) -> int:
    """卡格从左到右排满：不是最后一行却不满 4 张、或最后一行中间断开，缺了几格。"""
    rows: dict[int, set[int]] = {}
    for c in cards:
        rows.setdefault(c["row"], set()).add(c["col"])
    last = max(rows, default=0)
    return sum((max(cols) + 1 if r == last else 4) - len(cols) for r, cols in rows.items())


def drawn_ring() -> np.ndarray:
    """程序画的光圈（提亮量）：一圈白环加几颗星。"""
    a = np.zeros((2 * HALF, 2 * HALF, 3), np.uint8)
    cv2.circle(a, (HALF, HALF), 50, (230, 230, 230), 4, cv2.LINE_AA)
    for dx, dy in ((37, -29), (-30, -34), (12, 40), (-26, 30)):
        cv2.drawMarker(a, (HALF + dx, HALF + dy), (255, 255, 255), cv2.MARKER_STAR, 22, 3, cv2.LINE_AA)
    return a.astype(np.int16)


def cut_ring(with_fx: np.ndarray, clean: np.ndarray, x: int, y: int, shift: int = 0) -> np.ndarray:
    """两张实机截图相减得到的光圈（提亮量）。"""

    def box(img, cy):
        if not (HALF <= x <= img.shape[1] - HALF and HALF <= cy <= img.shape[0] - HALF):
            raise ValueError(f"光圈中心 ({x}, {cy}) 离画面边太近")
        return img[cy - HALF : cy + HALF, x - HALF : x + HALF].astype(np.int16)

    return np.clip(box(with_fx, y) - box(clean, y + shift), 0, 255)


def overlay(img: np.ndarray, ring: np.ndarray, x: int, y: int) -> np.ndarray:
    """把光圈中心放到 (x, y)，出画面的部分裁掉。"""
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(0, x - HALF), max(0, y - HALF), min(w, x + HALF), min(h, y + HALF)
    out = img.astype(np.int16)
    out[y0:y1, x0:x1] += ring[y0 - y + HALF : y1 - y + HALF, x0 - x + HALF : x1 - x + HALF]
    return np.clip(out, 0, 255).astype(np.uint8)


def check_image(img: np.ndarray, ring: np.ndarray, read, *, per_frame: int = 5) -> dict | None:
    """一张截图：挑几格盖上光圈重读。返回 {cards, false_holes, results: Counter}；不是选卡框（读不出 6 张）返回 None。"""
    base = read(img)
    if len(base) < 6:
        return None
    where = {(c["row"], c["col"]) for c in base}
    res: Counter = Counter()
    if not (bad := holes(base)):
        picks = [*base[:: max(1, len(base) // (per_frame - 1))][: per_frame - 1], base[-1]]
        for c in {(c["row"], c["col"]): c for c in picks}.values():
            x, y = c["rect"][0] + 51 + CENTER[0], c["rect"][1] + 100 + CENTER[1]  # 字母在卡格里的位置：deck.GEOMETRY
            got = read(overlay(img, ring, x, y))
            if not where - {(k["row"], k["col"]) for k in got}:
                res["没漏"] += 1
            else:
                res["漏了，发现" if holes(got) else "漏了，没发现"] += 1
    return {"cards": len(base), "false_holes": bad, "results": res}


def _one(path: Path, page: str, ring: np.ndarray) -> dict | None:
    from hiro.produce.card_ops import CARD_OP_REGION
    from hiro.vision.deck import read_card_grid

    img = imread(path)
    if img is None or img.shape[:2] != (1280, 720):
        return None
    return check_image(img, ring, lambda im: read_card_grid(im, CARD_OP_REGION[page]))


def find_images(paths: list[Path]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        out += sorted(f for f in p.rglob("*") if f.suffix.lower() in SUFFIXES) if p.is_dir() else [p]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--page", choices=("remove", "enhance"), required=True)
    ap.add_argument("--effect", nargs=2, type=Path, metavar=("有光圈", "没光圈"))
    ap.add_argument("--at", nargs=2, type=int, metavar=("X", "Y"), default=(535, 968))
    ap.add_argument("--shift", type=int, default=0)
    ap.add_argument("--max", type=int, default=60, help="最多查几张（均匀抽）")
    a = ap.parse_args(argv)
    ring = drawn_ring()
    if a.effect:
        pair = [imread(p) for p in a.effect]
        if any(p is None for p in pair):
            ap.error("--effect 的图读不出来")
        ring = cut_ring(pair[0], pair[1], *a.at, a.shift)
    files = find_images(a.paths)
    files = files[:: -(-len(files) // a.max) or 1]
    total: Counter = Counter()
    used, false = 0, []
    with ProcessPoolExecutor(max(1, min(5, (os.cpu_count() or 2) - 1))) as ex:
        for f, r in zip(files, ex.map(partial(_one, page=a.page, ring=ring), files, chunksize=2), strict=True):
            if r is None:
                continue
            used += 1
            total += r["results"]
            if r["false_holes"]:
                false.append(f)
    print(f"截图 {len(files)} 张，能用 {used} 张；原图就判缺格 {len(false)} 张")
    for f in false:
        print(f"  {f}")
    for k in ("没漏", "漏了，发现", "漏了，没发现"):
        print(f"{k}：{total[k]}")
    return 0 if used else 1


if __name__ == "__main__":
    raise SystemExit(main())
