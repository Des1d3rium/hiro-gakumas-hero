"""决策前的读数要等画面停稳：连着两帧关键内容一样才算。

12-25 连拍（本战）：相談整页还在淡入时货架已经「读全」，但卡名后面的「+」没读到、「削除」读成不能用；
换卡页点了卡以后光圈盖住类别字母，那一格整个不见；列表滑动中被切掉一半的卡认成了别的卡。"""

from types import SimpleNamespace as NS

from hiro.contracts import TraceWriter
from hiro.loop.session import Session, settle_key
from hiro.produce import card_ops, shop
from hiro.vision import deck

import numpy as np
import pytest
from test_deck_scan_gaps import DeckList

pytestmark = pytest.mark.synthetic
CHANGE = card_ops.CHANGE2_CARD_AREA


# ---------------------------------------------------------------- 会话：连着两帧一样
def _consult(plus, delete, conf=0.9):
    return {
        "shelf": [{"index": 0, "card_id": "x", "upgrade": plus, "confidence": conf, "center": [1, 2]}],
        "services": {"delete": {"available": delete}},
    }


def _session(tmp_path, frames):
    from hiro.vision import observe as ob

    now, q = [0.0], list(frames)

    def sleep(s):
        now[0] += s

    s = Session(TraceWriter(root=tmp_path, name="t"), shoot=lambda: np.zeros((1280, 720, 3), np.uint8), sleep=sleep,
                extract=lambda scene, img: (q.pop(0) if len(q) > 1 else q[0], 1.0), clock=lambda: now[0])  # fmt: skip
    ob.register_adapter("DEMO_SHELF", dict)
    return s, now, q


@pytest.fixture(autouse=True)
def _no_adapter_left():
    card_ops.forget_stage2()
    yield
    card_ops.forget_stage2()
    from hiro.vision import observe as ob

    ob.FIELD_ADAPTERS.pop("DEMO_SHELF", None)


def test_fading_page_is_read_again_until_two_frames_agree(tmp_path):
    fading = [_consult(0, False), _consult(1, False)]
    s, now, _ = _session(tmp_path, [*fading, _consult(1, True), _consult(1, True, conf=0.8)])
    obs = s.observe_complete("DEMO_SHELF", ("shelf",), settled=True)
    assert obs.fields["shelf"][0]["upgrade"] == 1 and obs.fields["services"]["delete"]["available"] is True
    assert s.state.page_fields["services"]["delete"]["available"] is True and now[0] < 3


def test_never_settling_page_goes_on_with_a_note(tmp_path):
    frames = [_consult(i, True) for i in range(40)]
    s, now, q = _session(tmp_path, frames)
    obs = s.observe_complete("DEMO_SHELF", ("shelf",), settled=True)
    assert obs.fields["shelf"] and len(q) > 30 and now[0] < 5  # 有上限，不会一直等
    assert s.recoveries["missing_fields"] == 1


def test_not_settled_by_default(tmp_path):
    s, _, _ = _session(tmp_path, [_consult(0, False), _consult(1, True)])
    assert s.observe_complete("DEMO_SHELF", ("shelf",)).fields["shelf"][0]["upgrade"] == 0


def test_settle_key_ignores_noise_only():
    a, b = _consult(1, True, 0.9), _consult(1, True, 0.7)
    b["shelf"][0]["center"] = [3, 4]
    assert settle_key(a) == settle_key(b)
    assert settle_key(a) != settle_key(_consult(0, True)) and settle_key(a) != settle_key(_consult(1, False))


class _Decided(Exception):
    pass


@pytest.mark.parametrize("page", ["CONSULT", "HIF_ROUND_INTERVAL"])
def test_shop_pages_decide_on_settled_reads(tmp_path, monkeypatch, page):
    """相談 / 轮间：淡入那帧货架已经读全，决策拿到的要是停稳以后的。"""
    from hiro.produce import hif

    def raw(up, ok):
        f = _consult(up, ok)
        return f if page == "CONSULT" else {"interval": f}

    s, _, _ = _session(tmp_path, [raw(0, False), raw(1, True), raw(1, True)])
    from hiro.vision import observe as ob

    monkeypatch.setitem(ob.FIELD_ADAPTERS, page, dict)
    monkeypatch.setattr(hif, "sleep", lambda t: None)
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: np.zeros((1280, 720, 3), np.uint8), click=lambda *a: None))
    got = []

    def decide(p, st, **k):
        got.append(st.page_fields)
        raise _Decided

    core = hif.HifCore.__new__(hif.HifCore)
    core.s, core.deciders, core.rec = s, NS(decide=decide), NS(log=lambda *a, **k: None)
    with pytest.raises(_Decided):
        core._consult_visit(None) if page == "CONSULT" else core.on_hif_round_interval()
    f = got[0] if page == "CONSULT" else got[0]["interval"]
    assert f["shelf"][0]["upgrade"] == 1 and f["services"]["delete"]["available"] is True


# ---------------------------------------------------------------- 卡格：连着两次一样
def test_moving_grid_misread_is_not_taken(monkeypatch):
    """滑动刚停时读得「全认出」，但有一格认成了别的卡：再读一次不一样就不算。"""

    def grid(first):
        return [{"index": i, "row": 0, "col": i, "card_id": c, "upgrade": 0, "customized": False, "rect": (81 + 147 * i, 700, 118, 118)}
                for i, c in enumerate([first, "b", "c", "d"])]  # fmt: skip

    frames = [grid("第一印象"), grid("a"), grid("a")]
    n = [0]

    def shoot():
        n[0] += 1
        return min(n[0], 3) - 1

    monkeypatch.setattr(deck, "read_card_dialog", lambda im, region, **k: {"cards": frames[im], "selected": None})
    _, d = card_ops.read_loaded(shoot, CHANGE, lambda s: None, gaps=True)
    assert d["cards"][0]["card_id"] == "a"


def test_better_looking_frame_needs_a_second_look(monkeypatch):
    """有格子没加载好时，一帧回弹中认错的「全认出」不能直接用。"""

    def grid(first):
        return [{"index": i, "row": 0, "col": i, "card_id": c, "upgrade": 0, "customized": False, "rect": (81 + 147 * i, 700, 118, 118)}
                for i, c in enumerate([first, "b", "c", "d"])]  # fmt: skip

    frames = [grid(None), grid(None), grid("第一印象"), grid(None), grid("a")]
    n = [-1]

    def shoot():
        n[0] += 1
        return min(n[0], 4)

    monkeypatch.setattr(deck, "read_card_dialog", lambda im, region, **k: {"cards": frames[im], "selected": None})
    _, d = card_ops.read_loaded(shoot, CHANGE, lambda s: None, gaps=True)
    assert d["cards"][0]["card_id"] == "a"


@pytest.mark.parametrize("every, read_s", [(0.15, 0.0), (0.2, 0.2), (0.1, 0.2)])
def test_art_loading_one_by_one_is_waited_for(monkeypatch, every, read_s):
    """卡图一张张出来：每次读都比上次多几张，要一直等到出全，不能当成「没停稳」放弃。"""
    t = [0.0]

    def read(im, region, **k):
        now = im
        t[0] += read_s
        return {"selected": None, "cards": [
            {"index": i, "row": i // 4, "col": i % 4, "card_id": f"c{i}" if now >= i * every else None, "upgrade": 0,
             "customized": False, "rect": (81 + 147 * (i % 4), 400 + 147 * (i // 4), 118, 118)} for i in range(20)]}  # fmt: skip

    def sleep(s):
        t[0] += s

    monkeypatch.setattr(deck, "read_card_dialog", read)
    _, d = card_ops.read_loaded(lambda: t[0], CHANGE, sleep, clock=lambda: t[0], gaps=True)
    assert sum(c["card_id"] is not None for c in d["cards"]) == 20


# ---------------------------------------------------------------- 换卡 / 事件页：读整副
def _patch(monkeypatch, d):
    monkeypatch.setattr(deck, "read_card_dialog", d.read)
    monkeypatch.setattr(
        deck, "dialog_scroll", lambda im, region, *a: {"scrollable": d.max_off > 0, "thumb": None, "at_top": d.off < 5}
    )
    monkeypatch.setattr(card_ops, "_save_scan_frames", lambda *a: None)
    return d


def _scan(monkeypatch, d, expected=True):
    _patch(monkeypatch, d)
    return card_ops.scan_dialog_deck(
        d.region, expected=d.n if expected else None, shoot=lambda: None, swipe=d.swipe, sleep=d.sleep
    )


@pytest.mark.parametrize("kind", ["change", "remove", "enhance"])
@pytest.mark.parametrize("n", [19, 24, 30])
@pytest.mark.parametrize("fling", [1.0, 1.6, 2.2])
def test_scan_reads_whole_deck_and_returns_to_top(monkeypatch, kind, n, fling):
    d = DeckList(n, kind=kind, fling=fling)
    out = _scan(monkeypatch, d)
    assert out["complete"] and [c["card_id"] for c in out["cards"]] == [f"c{i}" for i in range(n)] and d.off < 5
    assert [c["index"] for c in out["cards"]] == list(range(n))


@pytest.mark.parametrize("kind", ["change", "remove"])
def test_scan_with_a_covered_cell(monkeypatch, kind):
    d = DeckList(19, kind=kind)
    x, y = d.cells()[7]["center"]
    d.covers = [(x, y, 0, 1.0)]
    out = _scan(monkeypatch, d)
    assert out["complete"] and [c["card_id"] for c in out["cards"]] == [f"c{i}" for i in range(19)]


# ---------------------------------------------------------------- 换卡阶段 2：点哪一格
def _change(monkeypatch, d, card_id, **kw):
    from hiro.vision import ui_templates

    _patch(monkeypatch, d)
    clicks, gone = [], []

    def click(x, y):
        clicks.append((x, y))
        d.click(x, y)

    monkeypatch.setattr(card_ops, "_poll", lambda cond, timeout: True)
    monkeypatch.setattr(card_ops, "_sleep", d.sleep)
    monkeypatch.setattr(card_ops, "_change_run", lambda: NS(snap=lambda *a, **k: None))
    monkeypatch.setattr(card_ops, "change2_layout", lambda img: {"event": False, "area": d.region})
    monkeypatch.setattr(card_ops, "protected_card_ids", lambda: set())
    monkeypatch.setattr(card_ops, "confirm_change_dialog", lambda img, run=None: False)
    monkeypatch.setattr(card_ops, "_tap_change2_confirm", lambda img, event: gone.append(d.nth) and False)
    monkeypatch.setattr(card_ops, "rank_by_target_art", lambda *a, **k: [])
    monkeypatch.setattr(card_ops, "guess_unread_target", lambda *a, **k: None)
    monkeypatch.setattr(ui_templates, "tpl", lambda name: NS(exists=lambda img: False))
    monkeypatch.setattr(card_ops, "device", NS(screenshot=lambda: np.zeros((1280, 720, 3), np.uint8), click=click,
                                               swipe=lambda *a, **k: d.swipe(*a)))  # fmt: skip
    card_ops._STAGE2_CANCELS.clear()
    ok = card_ops.change_stage2(None, 0, card_id=card_id, **kw)
    return ok, (gone[0] if gone else None), clicks


def test_change_covered_target_is_still_found(monkeypatch):
    """要换的那格被光圈盖住一会儿：等它露出来再点，不当成找不到。"""
    d = DeckList(12, kind="change")
    d.covers = [(*d.cells()[6]["center"], 0, 1.0)]
    ok, nth, clicks = _change(monkeypatch, d, "c6")
    assert ok and nth == 6 and card_ops.CHANGE_CANCEL_TAP not in clicks


@pytest.mark.parametrize("other", [("x", 1, False), ("x", 0, True)])
def test_change_looks_further_for_the_exact_copy(monkeypatch, other):
    """第一屏的同名卡强化过 / 定制过，决策要换的普通那张在下面：翻下去找，不拿第一屏的顶替、也不取消。"""
    d = DeckList(24, kind="change", cards={2: other, 21: ("x", 0, False)})
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
    assert ok and nth == 21


def test_change_never_takes_a_customized_copy(monkeypatch):
    d = DeckList(24, kind="change", cards={2: ("x", 0, True)})
    ok, nth, clicks = _change(monkeypatch, d, "x", remove_upgrade=0)
    assert not ok and nth is None and clicks[-1] == card_ops.CHANGE_CANCEL_TAP


def test_change_selected_customized_copy_is_not_confirmed(monkeypatch):
    """点歪了、选中的是定制过的同名卡：不点「チェンジ」。"""
    d = DeckList(12, kind="change", cards={2: ("x", 0, True), 6: ("x", 0, False)})
    click = d.click

    def off(x, y):
        click(x, y)
        d.nth = 2 if d.nth == 6 else d.nth

    d.click = off
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
    assert not ok and nth is None


X0, X1, XN, XC = ("x", 0, False), ("x", 1, False), ("x", None, False), ("x", 0, True)


@pytest.mark.parametrize(
    "n, cards, up, want",
    [
        (24, {2: XN, 14: X1}, 0, 2),  # 「+」认不准的那张，不是下面明确强化过的
        (24, {2: X1, 21: XN}, 0, 21),
        (24, {2: X1, 21: XN}, None, 21),  # 决策选的那张「+」没读清：不拿第一张强化过的顶替
        (24, {2: X1}, 0, None),  # 只有强化过的：先不换
        (12, {2: X1}, 0, None),
        (12, {2: X1}, None, 2),  # 没说强化几次、又只有这一张
        (24, {14: X1}, None, 14),
    ],
)
def test_change_picks_the_right_copy(monkeypatch, n, cards, up, want):
    d = DeckList(n, kind="change", cards=cards)
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=up)
    assert (ok, nth) == (want is not None, want)
    assert card_ops.LAST_MISSING is None  # 同名卡在，只是强化对不上：不算「找不到」
    assert d.swipes <= 12


def test_change_takes_lowest_upgrade_after_repeated_cancels(monkeypatch):
    """一直只有强化过的：取消满次数后换强化最低的那张，即使它在下面几屏。"""
    d = DeckList(24, kind="change", cards={2: ("x", 2, False), 21: X1})
    monkeypatch.setattr(card_ops, "_STAGE2_CANCELS", type("D", (dict,), {"clear": lambda self: None})({("x", 0): 9}))
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
    assert ok and nth == 21


@pytest.mark.parametrize("n", [12, 24])
def test_only_customized_copy_is_reported_missing(monkeypatch, n):
    """只剩定制过的同名卡：记成找不到，调用方才会改换别的卡，不然每次都取消、绕回同一个决策。"""
    ok, nth, _ = _change(monkeypatch, DeckList(n, kind="change", cards={2: XC}), "x", remove_upgrade=0)
    assert not ok and nth is None and card_ops.LAST_MISSING == "x"


def test_change_index_pointing_at_customized_copy(monkeypatch):
    d = DeckList(12, kind="change", cards={2: XC, 6: X0})
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0, remove_index=2)
    assert ok and nth == 6


def test_change_retry_never_lands_on_customized_copy(monkeypatch):
    """点第 6 格、详情栏说是别的卡，改点到定制过的同名卡上：详情栏看不出定制，也不能换。"""
    d = DeckList(12, kind="change", cards={2: XC, 6: X0})
    real = d.read

    def read(img, region, **kw):
        out = real(img, region, **kw)
        if d.nth == 6:
            out["selected_card"] = {"card_id": "c2", "upgrade": 0}
        return out

    d.read = read
    c2 = d.cells()[2]
    monkeypatch.setattr(card_ops, "twin_of", lambda *a, **k: c2)
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
    assert not ok and nth is None


def _detail_says_upgraded(d, nths):
    """卡格「+」没认准、详情栏明确写着强化过的格子。"""
    real = d.read

    def read(img, region, **kw):
        out = real(img, region, **kw)
        if d.nth in nths:
            out["selected_card"] = {"card_id": "x", "upgrade": 1}
        return out

    d.read = read
    return d


def test_detail_showing_upgraded_copy_moves_on_to_the_next(monkeypatch):
    d = _detail_says_upgraded(DeckList(12, kind="change", cards={2: XN, 6: XN}), {2})
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
    assert ok and nth == 6


def test_detail_showing_upgraded_copy_is_not_changed(monkeypatch):
    d = _detail_says_upgraded(DeckList(12, kind="change", cards={2: XN}), {2})
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
    assert not ok and nth is None and card_ops.LAST_MISSING is None


@pytest.mark.parametrize(
    "n, cards, upgraded, tries, want",
    [
        (24, {2: X0, 21: X0}, {2}, 2, 21),  # 第一屏那张漏读了「+」：第二次往下翻，换真正没强化的
        (24, {2: XN, 21: XN}, {21}, 2, 2),  # 「+」都没认准、分在两屏：被详情栏否掉的不再选
        (12, {2: X0}, {2}, 3, 2),  # 只有这一张：取消满次数后放宽，不会一直取消
    ],
)
def test_detail_verdict_is_remembered_within_one_change(monkeypatch, n, cards, upgraded, tries, want):
    kept, learnt = {}, []
    monkeypatch.setattr(card_ops, "_STAGE2_CANCELS", kept)
    monkeypatch.setattr(card_ops, "_STAGE2_SEEN_UP", learnt)
    for k in range(tries):
        monkeypatch.setattr(card_ops, "_STAGE2_CANCELS", type("D", (dict,), {"clear": lambda self: None})(kept))
        d = _detail_says_upgraded(DeckList(n, kind="change", cards=cards), upgraded)
        ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
        kept = card_ops._STAGE2_CANCELS
        assert ok is (k == tries - 1)
    assert nth == want


@pytest.mark.parametrize("gone", ["unread", "missing"])
def test_detail_verdict_survives_a_misread_neighbour(monkeypatch, gone):
    """点完那一帧邻格没认出 / 整格没读到：记住的强化次数照样对得上号。"""
    kept: dict = {}
    for k in range(3):
        monkeypatch.setattr(card_ops, "_STAGE2_CANCELS", type("D", (dict,), {"clear": lambda self: None})(kept))
        d = _detail_says_upgraded(DeckList(12, kind="change", cards={2: X0}), {2})
        cells = d.cells

        def picked(d=d, cells=cells):
            if d.nth is None:
                return cells()
            if gone == "unread":
                return [{**c, "card_id": None} if c["nth"] == 3 else c for c in cells()]
            return [{**c, "index": i} for i, c in enumerate(x for x in cells() if x["nth"] != 3)]

        d.cells = picked
        ok, _nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
        kept = card_ops._STAGE2_CANCELS
        assert ok is (k == 2)


def test_never_cancels_forever_when_the_cell_cannot_be_matched(monkeypatch):
    """记住的格子怎么都对不上号：放宽以后还不行就报找不到，调用方改换别的卡。"""
    monkeypatch.setattr(card_ops, "_seen_upgrade", lambda *a: None)
    monkeypatch.setattr(card_ops, "_STAGE2_CANCELS", type("D", (dict,), {"clear": lambda self: None})())
    missing = []
    for _ in range(3):
        d = _detail_says_upgraded(DeckList(12, kind="change", cards={2: X0}), {2})
        assert not _change(monkeypatch, d, "x", remove_upgrade=0)[0]
        missing.append(card_ops.LAST_MISSING)
    assert missing == [None, None, "x"]


def test_ring_on_the_picked_cell_does_not_blame_its_neighbour(monkeypatch):
    """点完以后光圈盖住那一格、读数里没有它：不拿旁边定制过的卡当成选中的。"""
    d = DeckList(12, kind="change", cards={2: ("c2", 0, True), 6: X0})
    click = d.click

    def ring(x, y):
        click(x, y)
        d.covers = [(x, y, d.t, d.t + 1.0)]

    d.click = ring
    ok, nth, _ = _change(monkeypatch, d, "x", remove_upgrade=0)
    assert ok and nth == 6 and card_ops.LAST_MISSING is None


@pytest.mark.parametrize("green", [True, False])
def test_picked_cell_without_a_name_is_judged_by_its_picture(green):
    """卡名没认出的格子（customized 是 None）、整格没读到的：直接看那块图上的定制标记。"""
    img = np.zeros((1280, 720, 3), np.uint8)
    if green:
        img[700:818, 81:199] = (0, 200, 0)
    cell = {"index": 0, "card_id": None, "customized": None, "rect": (81, 700, 118, 118), "center": (140, 759)}
    far = {**cell, "index": 1, "customized": not green, "rect": (81, 553, 118, 118), "center": (140, 612)}
    assert card_ops.picked_customized(img, {"cards": [cell], "selected": 0}, (140, 759)) is green
    assert card_ops.picked_customized(img, {"cards": [far], "selected": None}, (140, 759)) is green


def test_cancel_count_is_forgotten_after_a_change(monkeypatch):
    """换成一次以后，下一次换卡重新按「强化对得上」的找，不沿用上次的放宽。"""
    d = DeckList(12, kind="change", cards={6: X0})
    keep = type("D", (dict,), {})({("x", 0): 2})
    monkeypatch.setattr(card_ops, "_STAGE2_CANCELS", keep)
    clear = keep.clear
    calls = []
    keep.clear = lambda: calls.append(1) or (clear() if len(calls) > 1 else None)  # 第一次是 _change 里的准备动作
    assert _change(monkeypatch, d, "x", remove_upgrade=0)[0] and not keep


# ---------------------------------------------------------------- 购买确认框
@pytest.mark.parametrize(
    "reads, bad",
    [
        ("ba", False),
        ("bb", True),
        ("a", False),
        ("b-a", False),
        ("b---", True),
        ("b???", True),
        ("----", False),
        ("-bb", True),
        ("-ba", False),
        ("?bb", True),
    ],
)
def test_confirm_dialog_misread_once_is_read_again(reads, bad):
    """第一帧认成别的商品：要再正面读到是要买的才点，之后一直读不出（-：没有框，?：没读到商品）就取消。
    从头到尾都读不出、没见过别的商品：照点（认不出名字的商品不能永远买不到）。"""
    item = {"card_id": "a", "name": "A"}
    look = {"a": {"kind": "exchange", "item": {"card_id": "a"}}, "b": {"kind": "exchange", "item": {"card_id": "b"}},
            "-": None, "?": {"kind": "exchange", "item": None}}  # fmt: skip
    q = list(reads)
    r = NS(shoot=lambda: "img", sleep=lambda s: None)
    assert bool(shop.settled_mismatch(r, item, lambda im: look[q.pop(0)], "img")) is bad


# ---------------------------------------------------------------- 特別指導：卡格停稳才决策
def test_guidance_decides_on_a_settled_grid(monkeypatch):
    """进页淡入时第一帧把能定制的卡读成不能：等连着两帧一样再决策。"""
    from hiro.contracts import Action, ActionKind
    from hiro.produce import hif
    from hiro.produce import special_guidance as sg

    grids = [[{"index": 0, "card_id": "a", "available": ok}] for ok in (False, True)]
    n, seen = [0], []
    core = hif.HifCore.__new__(hif.HifCore)
    core.s = NS(state=NS(page_fields={}), left_page=lambda *a: None, record=lambda *a, **k: None, note=lambda *a: None)

    def observe(**k):
        core.s.state.page_fields["cards"] = grids[min(n[0], 1)]
        n[0] += 1
        return NS(fields={"cards": core.s.state.page_fields["cards"], "cards_left": 1})

    def decide(page, st):
        seen.append(st.page_fields["cards"][0]["available"])
        return NS(action=Action(ActionKind.CUSTOMIZE_END, {}), source="rule", reason="")

    core.s.observe = observe
    core.deciders = NS(decide=decide)
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    monkeypatch.setattr(sg, "leave", lambda: NS(ok=True))
    core._special_guidance(None, entered=True)
    assert seen == [True]


def test_single_screen_scan_replaces_first_read(monkeypatch):
    """一屏放得下：进页那帧漏读一格时，决策用扫描到的整副；扫描认出的更少就留着原来的。"""
    from hiro.produce import hif

    d = _patch(monkeypatch, DeckList(12, kind="change"))
    monkeypatch.setattr(card_ops, "_sleep", d.sleep)
    monkeypatch.setattr(card_ops, "device", NS(screenshot=lambda: None))
    core = hif.HifCore.__new__(hif.HifCore)
    core._deck_size = lambda: 12
    full = d.cells()
    for first, n in ((full[:7] + full[8:], 12), ([*full, {"index": 12, "card_id": "extra"}], 13)):
        core.s = NS(state=NS(page_fields={"cards": first}))
        assert core._scan_change_deck(region=CHANGE) is False
        assert len(core.s.state.page_fields["cards"]) == n and core.s.state.page_fields["deck_complete"]
