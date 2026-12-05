"""支援卡列表按钮读空时重读；详情页码 1/2 不应触发库存列表翻页。"""

import importlib.util
import sys
from pathlib import Path


def _load():
    p = Path(__file__).resolve().parents[1] / "tools" / "support_inventory.py"
    spec = importlib.util.spec_from_file_location("support_inventory_t", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Dev:
    def __init__(self):
        self.taps = []

    def screenshot(self):
        return None

    def tap(self, x, y):
        self.taps.append((x, y))

    def swipe(self, *a, **k):
        pass


def _run(monkeypatch, reads):
    m = _load()
    dev = Dev()
    it = iter(reads)
    monkeypatch.setitem(sys.modules, "hiro.tool_device", type(sys)("td"))
    sys.modules["hiro.tool_device"].LIST_HOLD_S = 0
    sys.modules["hiro.tool_device"].open_tool_device = lambda: dev
    import hiro.vision.support_screens as ss

    monkeypatch.setattr(ss, "read_support_list", lambda img: next(it))
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    return m.list_scan(), dev


CTRL = {"next": (600, 1100), "cancel": (200, 1200)}


def page(cards, controls=CTRL, pages=2):
    return {"pages": pages, "cards": [{"support_card_id": c, "name": c, "level": 1, "breaks": 0, "partial": False} for c in cards],
            "controls": controls}  # fmt: skip


def test_missing_controls_are_reread(monkeypatch):
    # page() 默认 pages=2 是选中卡详情栏的页码（1/2），不是库存分页，不应触发翻页
    reads = [page(["a"]), page(["a"]), page([]), page([], None), page([])]
    _screens, dev = _run(monkeypatch, reads)
    assert dev.taps == [(200, 1200)]


def test_controls_never_read_stops_cleanly(monkeypatch, capsys):
    reads = [page(["a"]), page(["a"]), page([], None)] + [page([], None)] * 10
    screens, dev = _run(monkeypatch, reads)
    assert dev.taps == [] and screens
    assert "读不到キャンセル" in capsys.readouterr().out


def test_none_frame_is_reread_too(monkeypatch):
    """#170 review：那一帧整屏认不出（None）也重读，不直接当成「不在列表」结束这一页。"""
    reads = [page(["a"]), page(["a"]), None, page([]), page([])]
    _screens, dev = _run(monkeypatch, reads)
    assert dev.taps == [(200, 1200)]


def test_aggregate_list_has_no_inventory_pages_field():
    """read_support_list 的 page 是选中卡详情栏的页码，不是库存分页，不记进每张卡的 pages。"""
    m = _load()
    out = m.aggregate_list([page(["a"]), page(["a", "b"])])
    assert set(out["cards"]) == {"a", "b"}
    assert all("pages" not in c for c in out["cards"].values())
