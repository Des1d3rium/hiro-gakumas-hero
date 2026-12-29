"""tools/audit/tap_settle.py、occlusion.py：都用合成数据，不要游戏截图。"""

import json

from tools.audit import occlusion, tap_settle

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.synthetic  # 帧都是现造的，不要截图样例


def _burst(root, name, frames, at=(100, 100), page="CONSULT", full=True):
    d = root / name
    d.mkdir(parents=True)
    (d / "tap.json").write_text(
        json.dumps({"kind": "tap", "at": list(at), "page": page, "t": 0, "full": full}), encoding="utf-8"
    )
    for ms, img in frames:
        (d / f"{ms:04d}.jpg").write_bytes(cv2.imencode(".jpg", img)[1].tobytes())


def _flat(v, ring=False):
    img = np.full((1280, 720, 3), v, np.uint8)
    if ring:
        cv2.circle(img, (100, 100), 50, (255, 255, 255), 8)
    return img


def test_settle_small_ring_is_only_seen_near_the_tap(tmp_path):
    """光圈很小：整屏平均差看不出来，点击处能量到它什么时候散。"""
    _burst(tmp_path, "a", [(0, _flat(80, True)), (200, _flat(80, True)), (400, _flat(80)), (600, _flat(80))])
    (r,) = tap_settle.summarize([tmp_path])
    assert r["screen"] == [0] and r["near"] == [400] and r["moving"] == 0


def test_settle_moving_and_cut(tmp_path):
    _burst(tmp_path, "a", [(i * 200, _flat(40 + 30 * i)) for i in range(5)])
    _burst(tmp_path, "b", [(i * 200, _flat(80)) for i in range(3)], full=False)  # 打断的不能算成「0 ms 就停」
    (r,) = tap_settle.summarize([tmp_path])
    assert (r["n"], r["moving"], r["cut"], r["screen"]) == (2, 1, 1, [])


def test_settle_near_moving_and_tap_outside_the_frame(tmp_path):
    """小光圈一直在闪：整屏算停、点击处单独记没停；点击处不在（横屏）画面里也不崩。"""
    _burst(tmp_path, "a", [(i * 200, _flat(80, ring=i % 2 == 0)) for i in range(5)])
    wide = np.zeros((720, 1280, 3), np.uint8)
    _burst(tmp_path, "b", [(i * 200, wide) for i in range(4)], at=(360, 1100))
    (r,) = tap_settle.summarize([tmp_path])
    assert r["screen"] == [0, 0] and r["near"] == [] and r["near_moving"] == 2
    assert tap_settle.main([str(tmp_path)]) == 0


def test_broken_files_are_skipped(tmp_path):
    _burst(tmp_path, "a", [(i * 200, _flat(80)) for i in range(4)])
    (tmp_path / "a" / "0800.jpg").write_bytes(b"")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "tap.json").write_text("{", encoding="utf-8")
    (r,) = tap_settle.summarize([tmp_path])
    assert r["n"] == 1 and r["screen"] == [0]
    assert occlusion.imread(tmp_path / "a" / "0800.jpg") is None


def _cards(n):
    return [
        {"row": i // 4, "col": i % 4, "rect": (81 + 147 * (i % 4), 398 + 147 * (i // 4), 118, 118)} for i in range(n)
    ]


def test_holes():
    full = _cards(17)
    assert occlusion.holes(full) == 0
    assert occlusion.holes([c for c in full if (c["row"], c["col"]) != (3, 3)]) == 1
    assert occlusion.holes(full[:-1]) == 0  # 最后一张漏了看不出来
    assert occlusion.holes([]) == 0


def test_check_image_counts_found_and_missed():
    """替身读数：字母那一点被提亮就当漏读（和实机一样整格消失）。"""
    cards = _cards(18)

    def read(img):
        return [c for c in cards if img[c["rect"][1] + 100, c["rect"][0] + 51].max() < 100]

    r = occlusion.check_image(np.zeros((1280, 720, 3), np.uint8), occlusion.drawn_ring(), read)
    assert r["cards"] == 18 and r["false_holes"] == 0
    assert r["results"]["漏了，没发现"] == 1 and r["results"]["漏了，发现"] >= 3 and not r["results"]["没漏"]


def test_check_image_skips_other_pages():
    assert (
        occlusion.check_image(np.zeros((1280, 720, 3), np.uint8), occlusion.drawn_ring(), lambda im: _cards(3)) is None
    )


def test_cut_ring_and_overlay_at_the_edge():
    clean = _flat(50)
    fx = _flat(50)
    cv2.circle(fx, (300, 600), 50, (200, 200, 200), 4)
    ring = occlusion.cut_ring(fx, clean, 300, 600)
    assert ring.max() == 150
    out = occlusion.overlay(clean, ring, 5, 1275)
    assert out.shape == clean.shape and out.max() == 200
