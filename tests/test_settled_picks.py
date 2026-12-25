"""选饮料、选卡、选行动、授業選択：按停稳的读数决策。

12-25 连拍（本战）：点完上一页后弹窗还在淡入 / 弹跳时，三选一饮料把 センブリソーダ 认成 ほうじ茶、
选卡漏读「+」和第三张、选行动少一项，但都不是空的，原来拿第一帧就决策。"""

from types import SimpleNamespace as NS

from hiro.contracts import GameState
from hiro.produce import card_ops, hif
from hiro.vision import deck

import numpy as np
import pytest

pytestmark = pytest.mark.synthetic
IMG = np.zeros((1280, 720, 3), np.uint8)


class _Decided(Exception):
    pass


def _drinks(second):
    return {"candidates": [{"index": i, "drink_id": d, "confidence": 0.9} for i, d in enumerate(("a", second, "c"))]}


class Screen:
    """按次给字段的会话。"""

    def __init__(self, frames, page):
        self.frames, self.page, self.n, self.state = list(frames), page, 0, GameState()

    def observe(self, scene=None, **k):
        f = k.get("fields") if isinstance(k.get("fields"), dict) else self.frames[min(self.n, len(self.frames) - 1)]
        self.n += 1
        self.state = GameState(page_fields=dict(f))
        return NS(fields=f)

    def recover(self, *a):
        pass

    note = recover


def _core(monkeypatch, frames, page):
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: IMG, click=lambda *a: None))
    core = hif.HifCore.__new__(hif.HifCore)
    core.s, got = Screen(frames, page), []

    def decide(p, state, **k):
        got.append(state.page_fields)
        raise _Decided

    core.deciders = NS(decide=decide)
    return core, got


@pytest.mark.parametrize(
    "first", [_drinks("wrong"), {"candidates": []}, {"candidates": _drinks("b")["candidates"][:2]}]
)
def test_drink_choice_waits_for_the_popup(monkeypatch, first):
    core, got = _core(monkeypatch, [first, _drinks("wrong2"), _drinks("b"), _drinks("b")], "SELECT_DRINK")
    core._drink_full_skip = lambda: False
    monkeypatch.setattr(card_ops, "drink_select_can_skip", lambda img: False)
    with pytest.raises(_Decided):
        core.on_select_drink()
    assert [c["drink_id"] for c in got[0]["candidates"]] == ["a", "b", "c"]


def test_drink_choice_that_never_settles_still_goes_on(monkeypatch):
    core, got = _core(monkeypatch, [_drinks(f"d{i}") for i in range(99)], "SELECT_DRINK")
    core._drink_full_skip = lambda: False
    monkeypatch.setattr(card_ops, "drink_select_can_skip", lambda img: False)
    with pytest.raises(_Decided):
        core.on_select_drink()
    assert len(got) == 1 and core.s.n <= 10


def test_event_choices_wait_for_the_page(monkeypatch):
    def page(effect):
        return {"choices": [{"index": 0, "name": "x"}], "effect": effect}

    core, got = _core(monkeypatch, [page(None), page("効果"), page("効果")], "STUDY")
    with pytest.raises(_Decided):
        core._event_page("STUDY", lambda i: True, 1)
    assert got[0]["effect"] == "効果"


def test_action_select_asks_for_settled_reads(monkeypatch):
    core, _ = _core(monkeypatch, [{}], "ACTION_SELECT")
    asked = []

    def observe_complete(scene, required, **k):
        asked.append((scene, k.get("settled")))
        raise _Decided

    core.s.observe_complete, core._maybe_probe_schedule = observe_complete, lambda: None
    with pytest.raises(_Decided):
        core.on_action_select()
    assert asked == [("ACTION_SELECT", True)]


def _cards(*ups):
    return {"options": [{"slot": i, "card_id": f"c{i}", "upgrade": u, "confidence": 0.9} for i, u in enumerate(ups)]}


@pytest.mark.parametrize("first", [_cards(0, 0, 1), _cards(1, 1), _cards(1, 0, 1)])
def test_card_choice_waits_for_the_popup(monkeypatch, first):
    """「+」没读到、少一张：三张都「认得出」也要再看一帧；おすすめ 也按停稳那帧算。"""
    from hiro.vision import card_select, extract

    good = _cards(1, 1, 1)
    core, got = _core(monkeypatch, [{}], "SELECT_CARD")
    shots = [0]

    def shoot():
        shots[0] += 1
        return shots[0]

    monkeypatch.setattr(hif, "device", NS(screenshot=shoot, click=lambda *a: None))
    raws = {}

    def ex(scene, img):
        raws.setdefault(img, first if not raws else good)
        return dict(raws[img]), 1.0

    monkeypatch.setattr(extract, "extract", ex)
    opts = {}
    monkeypatch.setattr(card_select, "select_card_options", lambda im: opts.setdefault(im, [NS(img=im)] * 3))
    monkeypatch.setattr(card_select, "recommended_index", lambda im, o: min(im, 2))
    for name in ("acquired_card", "acquire_overlay"):
        if hasattr(card_select, name):
            monkeypatch.setattr(card_select, name, lambda *a, **k: None)
    monkeypatch.setattr(core.s, "observe", lambda **k: core.s.__setattr__("state", GameState(page_fields={"candidates": k["fields"]["options"], "rec": k["fields"]["recommended"]})))  # fmt: skip
    with pytest.raises(_Decided):
        core.on_select_card()
    assert [c["upgrade"] for c in got[0]["candidates"]] == [1, 1, 1] and got[0]["rec"] == 2


@pytest.mark.parametrize("method", ["on_legend_card_pick", "on_skill_card_copy"])
def test_grid_picks_wait_for_a_covered_cell(monkeypatch, method):
    """「SELECT 獲得」/「コピー」：光圈盖住一格时整格不见，认出的都有名字也不能当读全。"""

    def grid(skip):
        cells = [{"row": 0, "col": i, "card_id": f"c{i}", "name": f"c{i}", "upgrade": 0, "customized": False,
                  "rect": (81 + 147 * i, 700, 118, 118), "center": (140 + 147 * i, 759)} for i in range(4) if i != skip]  # fmt: skip
        return {"cards": [{**c, "index": k} for k, c in enumerate(cells)], "selected": None, "selected_card": None}

    core, got = _core(monkeypatch, [{}], "X")
    reads = [grid(1), grid(None)]
    monkeypatch.setattr(deck, "read_card_dialog", lambda *a, **k: reads.pop(0) if len(reads) > 1 else reads[0])
    monkeypatch.setattr(card_ops, "_sleep", lambda s: None)
    monkeypatch.setattr(core.s, "observe", lambda **k: core.s.__setattr__("state", GameState(page_fields={"candidates": k["fields"]["options"]})))  # fmt: skip
    core._no_dup = lambda cid: False
    with pytest.raises(_Decided):
        getattr(core, method)()
    assert [c["card_id"] for c in got[0]["candidates"]] == ["c0", "c1", "c2", "c3"]
