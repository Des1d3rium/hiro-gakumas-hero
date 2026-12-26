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


# ---------------------------------------------------------------- 真的会话：防抖、页面中途换掉
def _live(tmp_path, monkeypatch, page, frames, *, then="LOADING", start=None):
    """真的 Session 按帧给字段；不指定页面观测（重新判页）时判成 then。start：进来之前状态里的页和字段。"""
    from hiro.contracts import TraceWriter
    from hiro.loop.session import Session
    from hiro.vision import observe as ob

    q = list(frames)
    now = [0.0]

    def extract(scene, img):
        if scene != page:
            return {}, 1.0
        return dict(q.pop(0) if len(q) > 1 else q[0]), 1.0

    def sleep(t):
        now[0] += t

    core, _ = _core(monkeypatch, [{}], page)
    monkeypatch.setitem(ob.FIELD_ADAPTERS, page, dict)
    s = Session(TraceWriter(root=tmp_path, name="t"), shoot=lambda: IMG, classify=lambda: (then, "produce"),
                extract=extract, sleep=sleep, clock=lambda: now[0])  # fmt: skip
    if start is not None:
        monkeypatch.setitem(ob.FIELD_ADAPTERS, start[0], dict)
        s.observe(scene=start[0], fields=start[1])
    got = []

    def decide(p, state, **k):
        got.append((state.page.name, dict(state.page_fields)))
        raise _Decided

    core.s, core.deciders, core.now = s, NS(decide=decide), now
    core._drink_full_skip = lambda: False
    core._maybe_probe_schedule = core._maybe_review_deck = lambda: None
    monkeypatch.setattr(card_ops, "drink_select_can_skip", lambda img: False)
    return core, got


STATS = {"stamina": 30, "produce_point": 100, "params": {"Vo": 1}}
OPTS = [{"option": "a"}, {"option": "b"}]
RUN = {
    "SELECT_DRINK": (lambda c: c.on_select_drink(), "candidates", _drinks("b")),
    "STUDY": (lambda c: c._event_page("STUDY", lambda i: True, 1), "choices", {"choices": [{"index": 0, "text": "x"}], "complete": True}),
    "ACTION_SELECT": (lambda c: c.on_action_select(), "options", {**STATS, "options": OPTS}),
}  # fmt: skip


@pytest.mark.parametrize("page", RUN)
@pytest.mark.parametrize("then", ["LOADING", "same"])
def test_page_gone_while_settling_goes_back_to_main_loop(tmp_path, monkeypatch, page, then):
    """第一帧是残留 / 随后被弹窗盖住：等停稳时内容没了，不拿空的去决策（会停机），交回主循环重新判页。"""
    run, key, good = RUN[page]
    core, got = _live(tmp_path, monkeypatch, page, [good, {**good, key: []}], then=page if then == "same" else then)
    out = run(core)
    from hiro.runtime.loop import STAY

    assert not got and out is STAY and core.now[0] < 15


@pytest.mark.parametrize("page", RUN)
def test_decides_on_the_settled_frame(tmp_path, monkeypatch, page):
    run, key, good = RUN[page]
    fading = {**good, key: [{**good[key][0], "index": 0, "odd": 1}]}
    core, got = _live(tmp_path, monkeypatch, page, [fading, good, good])
    with pytest.raises(_Decided):
        run(core)
    assert got[0][0] == page and got[0][1][key] == good[key]


def test_last_page_fields_are_not_taken_as_settled(tmp_path, monkeypatch):
    """新页面还在防抖：状态里留着上一页的字段，两帧当然一样，不能算停稳。"""
    run, key, good = RUN["STUDY"]
    core, got = _live(tmp_path, monkeypatch, "STUDY", [good], start=("SPECIAL_GUIDANCE", {"cards": [{"index": 0}], "choices": [{"index": 9}]}))  # fmt: skip
    with pytest.raises(_Decided):
        run(core)
    assert got[0][0] == "STUDY" and got[0][1][key] == good[key]


@pytest.mark.parametrize(
    "early",
    [
        {"choices": []},
        {"choices": [{"index": 0, "text": None}], "complete": False},
        {"choices": [{"index": 0, "text": "x"}], "complete": True, "selected": 0, "effect": None},
    ],
)
def test_event_page_waits_for_text(tmp_path, monkeypatch, early):
    """選択肢还没出来、文字没读到、选中项的效果晚出来：连着两帧都这样也不算停稳。"""
    good = {"choices": [{"index": 0, "text": "x"}], "complete": True, "selected": 0, "effect": "効果"}
    core, got = _live(tmp_path, monkeypatch, "STUDY", [early, early, good, good])
    with pytest.raises(_Decided):
        RUN["STUDY"][0](core)
    assert got[0][1]["effect"] == "効果"


def _cards(*ups):
    return {"options": [{"slot": i, "card_id": f"c{i}", "upgrade": u, "confidence": 0.9} for i, u in enumerate(ups)]}


def _pick_card(monkeypatch, frames, recs=None, overlay_from=None):
    """选卡：第 k 次截图给 frames[k]（用完了给最后一个），おすすめ 给 recs[k]。返回 (core, 决策看到的, 截图次数)。"""
    from hiro.vision import card_select, extract

    core, got = _core(monkeypatch, [{}], "SELECT_CARD")
    shots, taps = [-1], []

    def shoot():
        shots[0] += 1
        return shots[0]

    def nth(xs, k):
        return xs[min(k, len(xs) - 1)]

    monkeypatch.setattr(hif, "device", NS(screenshot=shoot, click=lambda *a: taps.append(a)))
    monkeypatch.setattr(hif, "_acquire_overlay", lambda im: {"name": "x"} if overlay_from is not None and im >= overlay_from else None)  # fmt: skip
    monkeypatch.setattr(extract, "extract", lambda scene, im: (dict(nth(frames, im)), 1.0))
    monkeypatch.setattr(card_select, "select_card_options", lambda im: [NS(img=im)] * len(nth(frames, im)["options"]))
    monkeypatch.setattr(card_select, "recommended_index", lambda im, o: nth(recs or [0], im))
    monkeypatch.setattr(core.s, "observe", lambda **k: core.s.__setattr__("state", GameState(page_fields={**k["fields"], "candidates": k["fields"]["options"]})))  # fmt: skip
    core.taps = taps
    return core, got, shots


@pytest.mark.parametrize("first", [_cards(0, 0, 1), _cards(1, 1), _cards(1, 0, 1)])
def test_card_choice_waits_for_the_popup(monkeypatch, first):
    """「+」没读到、少一张：三张都「认得出」也要再看一帧。"""
    core, got, _ = _pick_card(monkeypatch, [first, _cards(1, 1, 1)])
    with pytest.raises(_Decided):
        core.on_select_card()
    assert [c["upgrade"] for c in got[0]["candidates"]] == [1, 1, 1]


def test_card_choice_waits_for_the_recommended_mark(monkeypatch):
    core, got, _ = _pick_card(monkeypatch, [_cards(1, 1, 1)], recs=[None, None, 2])
    with pytest.raises(_Decided):
        core.on_select_card()
    assert got[0]["recommended"] == 2


def test_card_choice_compares_reroll_counts(monkeypatch):
    core, got, _ = _pick_card(monkeypatch, [{**_cards(1, 1, 1), "rerolls_left": n} for n in (2, 0, 2, 2)])
    with pytest.raises(_Decided):
        core.on_select_card()
    assert got[0]["rerolls_left"] == 2


def test_card_choice_prefers_two_equal_frames_over_one_fuller_frame(monkeypatch):
    """第一帧三张都「认出」但第三张认错，之后稳定读成认不出：用稳定的。"""
    wrong, steady = _cards(1, 1, 1), _cards(1, 1, 1)
    steady["options"][2]["card_id"] = None
    core, got, _ = _pick_card(monkeypatch, [wrong, steady])
    with pytest.raises(_Decided):
        core.on_select_card()
    assert got[0]["candidates"][2]["card_id"] is None


def test_card_choice_gone_while_settling(monkeypatch):
    from hiro.runtime.loop import STAY

    core, got, _ = _pick_card(monkeypatch, [_cards(1, 1, 1), {"options": []}])
    assert core.on_select_card() is STAY and not got and not core.taps


def test_card_choice_covered_by_acquire_overlay_while_settling(monkeypatch):
    core, got, _ = _pick_card(monkeypatch, [_cards(1, 1, 1), _cards(1)], overlay_from=1)
    core.on_select_card()
    assert not got and core.taps == [core.RESIDUAL_TAP]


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
