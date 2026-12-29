"""特別指導一次问出整份方案：能选的全给 LLM、方案超出的部分去掉、同一张卡在一个菜单里做几项、没做完的接着做、滑动读全卡。"""

import json
import random
from types import SimpleNamespace as NS

from hiro.brain import guidance_plan as gp
from hiro.brain.deciders import ProduceDeciders
from hiro.brain.llm import MockLLM
from hiro.brain.state import CAMPUS_HIRO
from hiro.contracts import Action, ActionKind, Event, ExecutionResult, GameState
from hiro.loop.events import apply_event, events_from_step, executed_action
from hiro.produce import hif
from hiro.produce import special_guidance as sg

import numpy as np
import pytest

A, B = "p_card-03-men-2_076", "p_card-03-men-2_066"


def _opt(i, prices, **kw):
    return {"id": f"p_card_custom-t{i}", "item_index": i, "price": prices[0], "levels": prices, **kw}


def _card(index, cid, *opts, **kw):
    return {"index": index, "card_id": cid, "upgrade": 1, "customizations": list(opts), **kw}


def _state(cards, p=400, left=2):
    return GameState(page_fields={"produce_point": p, "cards_left": left, "cards": cards})


def _dec(monkeypatch, *replies):
    monkeypatch.setenv("HIRO_PRODUCE_LLM", "special_guidance")
    llm = MockLLM(replies=list(replies))
    return ProduceDeciders(CAMPUS_HIRO, llm), llm


def _plan(*cards):
    return {"plan": [{"card": c, "items": [{"item": i, "levels": n} for i, n in items]} for c, *items in cards]}


# ---- 检查方案
def _offers(monkeypatch, *cards, room=3):
    monkeypatch.setattr(gp, "card_room", lambda cid, up: room)
    return gp.offers(list(cards))


def _got(res):
    return None if res[0] is None else [(o["card"]["index"], [(x["opt"]["item_index"], n) for x, n in its]) for o, its in res[0]]  # fmt: skip


def test_check_trims_over_budget_plan(monkeypatch):
    off = _offers(monkeypatch, _card(0, A, _opt(0, [40, 40, 70]), _opt(1, [70])), _card(1, B, _opt(0, [20])), room=3)
    plan = lambda *c: _plan(*c)["plan"]  # noqa: E731
    assert _got(gp.check(plan((0, (0, 2), (1, 1)), (1, (0, 1))), off, 400, 2)) == [(0, [(0, 2), (1, 1)]), (1, [(0, 1)])]
    assert _got(gp.check(plan((0, (0, 3), (1, 1))), off, 400, 2)) == [(0, [(0, 3)])]  # 一张卡合计最多 3 级
    assert _got(gp.check(plan((0, (1, 5))), off, 400, 2)) == [(0, [(1, 1)])]  # 这一项只有 1 级
    assert _got(gp.check(plan((0, (0, 3)), (1, (0, 1))), off, 100, 2)) == [
        (0, [(0, 2)]),
        (1, [(0, 1)]),
    ]  # P 不够第 3 级
    assert _got(gp.check(plan((0, (0, 1)), (1, (0, 1))), off, 400, 1)) == [(0, [(0, 1)])]  # 只能定制 1 张
    assert _got(gp.check(plan((0, (0, 1)), (0, (1, 1))), off, 400, 1)) == [
        (0, [(0, 1), (1, 1)])
    ]  # 同一张卡写了两次：合起来
    assert _got(gp.check([], off, 400, 2)) == []
    for bad in (None, "x", [{"card": 9, "items": [{"item": 0}]}], [{"card": 0}], [{"card": 0, "items": [{"item": True}]}], [3]):  # fmt: skip
        assert gp.check(bad, off, 400, 2)[0] is None, bad


def test_offers_room_and_remaining_levels(monkeypatch):
    """记过账的卡：这一项从下一级的价格算，总次数减去做过的；回忆带来的只知道做过，按至少 1 级算。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    card = _card(0, A, _opt(0, [40, 40, 70], source="master"), _opt(1, [70], source="master"), customized=True)
    deck = [NS(card_id=A, customize={"p_card_custom-t0": 2})]
    (o,) = gp.offers([card], deck)
    assert (o["room"], o["room_known"], [x["costs"] for x in o["opts"]]) == (1, True, [[70], [70]])
    (o,) = gp.offers([card], [NS(card_id=A, customize={})])
    assert (o["room"], o["room_known"]) == (2, False)


@pytest.mark.master
def test_offers_use_master_limit_and_readable_text():
    """12-24 实机：仕切り直し「合計あと1回」、盛り上げ上手「合計あと2回」。说明是文字，不是内部 ID。"""
    from hiro.vision.customize import master_offers

    assert (gp.card_room("p_card-00-men-3_005", 1), gp.card_room(A, 1)) == (1, 2)
    for cid in ("p_card-00-men-3_005", A, "p_card-02-act-1_037"):
        for x in master_offers(cid, 1):
            texts = gp.level_texts(x["id"])
            assert len(texts) == len(x["levels"]) and all(texts) and "p_card" not in "".join(texts)
    assert gp.level_texts("p_card_custom-020-g_effect-cost_reduce-2") == ["コスト値-2"]


# ---- 决策
def test_llm_sees_every_option_and_one_card_gets_several_items(monkeypatch):
    """12-24：20 项里只给 LLM 看了 4 项、每张只能选一级。现在全给，一张卡的几项放在一个动作里。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 2)
    cards = [
        _card(k, c, _opt(0, [70]), _opt(1, [70]), _opt(2, [70])) for k, c in enumerate([A, B, "p_card-03-men-3_058"])
    ]
    dec, llm = _dec(monkeypatch, _plan((0, (0, 1), (2, 1))))
    d = dec.decide("SPECIAL_GUIDANCE", _state(cards))
    user = json.loads(llm.calls[0][1])
    assert sum(len(c["定制项"]) for c in user["可定制的卡"]) == 9
    assert [(it["item_index"], it["levels"]) for it in d.action.args["items"]] == [(0, 1), (2, 1)]
    assert d.action.args["item_index"] == 0 and d.source == "llm"
    assert dec.decide("SPECIAL_GUIDANCE", _state(cards, 260, 1)).action.kind is ActionKind.CUSTOMIZE_END
    assert len(llm.calls) == 1


def _table_cards():
    opt = lambda: _opt(0, [40]) | {"id": "p_card_custom-040-g_effect-lesson_depend_block_add-200"}  # noqa: E731
    return [_card(0, "p_card-02-act-3_039", opt()), _card(1, B, _opt(0, [70]))]


def test_table_is_only_a_suggestion(monkeypatch):
    """优先表的方案作为「默认方案」给 LLM，LLM 可以换掉；LLM 输出无效时按优先表做。"""
    dec, llm = _dec(monkeypatch, {"plan": []})
    dec.decide("SPECIAL_GUIDANCE", _state(_table_cards()))
    (row,) = json.loads(llm.calls[0][1])["默认方案"]
    listed = json.loads(llm.calls[0][1])["可定制的卡"]
    assert row["items"] == [{"item": 0, "levels": 1}]
    b = next(c["序号"] for c in listed if c["序号"] != row["card"])
    dec, _ = _dec(monkeypatch, _plan((b, (0, 1))))
    assert dec.decide("SPECIAL_GUIDANCE", _state(_table_cards())).action.args["card_id"] == B

    dec, _ = _dec(monkeypatch, {"foo": 1})
    d = dec.decide("SPECIAL_GUIDANCE", _state(_table_cards()))
    assert d.source == "fallback" and d.action.args["card_id"] == "p_card-02-act-3_039" and "无效" in d.warnings[0]


def test_unfinished_items_continue_without_asking_again(monkeypatch):
    """第一张两项只做成一项：剩下那项放回去再做一次（不占新名额，「あと0枚」也做），不重新问 LLM；第二次还不行就算了。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 2)
    cards = [_card(0, A, _opt(0, [70]), _opt(1, [70]))]
    dec, llm = _dec(monkeypatch, _plan((0, (0, 1), (1, 1))))
    dec.decide("SPECIAL_GUIDANCE", _state(cards, 400, 1))
    dec.retry_customize(A, {"done": 1, "done_items": [[0, 1]], "maxed": []})
    d = dec.decide("SPECIAL_GUIDANCE", _state(cards, 330, 0))
    assert d.action.args["item_index"] == 1 and d.action.args["resume"] is True and "items" not in d.action.args
    dec.retry_customize(A, {"done": 0, "done_items": []})
    assert dec.decide("SPECIAL_GUIDANCE", _state(cards, 330, 0)).action.kind is ActionKind.CUSTOMIZE_END
    assert len(llm.calls) == 1


def test_replans_once_when_planned_card_is_gone(monkeypatch):
    dec, llm = _dec(monkeypatch, _plan((0, (0, 1)), (1, (0, 1))), _plan((0, (0, 1))), _plan((0, (0, 1))))
    cards = [_card(0, A, _opt(0, [70])), _card(1, B, _opt(0, [70]))]
    first = dec.decide("SPECIAL_GUIDANCE", _state(cards)).action.args["card_id"]
    other = "p_card-03-men-3_058"
    d = dec.decide("SPECIAL_GUIDANCE", _state([_card(0, first, _opt(0, [70])), _card(1, other, _opt(0, [70]))], 330, 1))
    assert d.action.args["card_id"] == other and len(llm.calls) == 2


# ---- 执行：同一个菜单里换着做
def _box(text, x1, y1, x2, y2):
    return (text, 1.0, (x1, y1, x2, y2))


class _Menu:
    """有 3 个定制项的假画面。lost：第几次点定制项丢了（从 1 数）。做完一项后它还选中着、「実行する」还亮着。"""

    levels = 1  # 每项能做几级

    def __init__(self, lost=(), silent=(), dead=()):
        self.page, self.toast, self.sel, self.t = "grid", False, None, 0.0
        self.silent, self.dead, self.execs = set(silent), set(dead), 0  # 第几次「実行する」生效但没提示 / 完全没生效
        self.spent, self.taps, self.lost = [], 0, set(lost)

    def ocr(self, img):
        if self.page == "grid":
            return [_box("カスタマイズ可能スキルカードあと2枚", 100, 1010, 500, 1040)]
        out = [_box("カスタマイズメニュー", 200, 740, 520, 770), _box("一覧に戻る", 140, 1066, 290, 1100), _box("実行する", 450, 1066, 545, 1100)]  # fmt: skip
        for i, x in enumerate(sg.MENU_COLS):
            out.append(_box(f"項目{'あいう'[i]}", x - 40, 821, x + 40, 849))
            out.append(_box("40", x - 10, 871, x + 20, 895))
            if self.spent.count(i) >= self.levels:
                out.append(_box("カスタマイズ上限", x - 60, 900, x + 60, 916))
        return [*out, _box("カードをカスタマイズしました", 120, 976, 600, 1000)] if self.toast else out

    def click(self, x, y):
        if (x, y) == sg.CUSTOMIZE_TAP:
            self.page = "menu"
        elif (x, y) == sg.EXEC_TAP and self.sel is not None:
            self.execs += 1
            if self.execs not in self.dead:
                self.spent.append(self.sel)
                self.toast = self.execs not in self.silent
        elif (x, y) == sg.TOAST_TAP:
            self.toast = False
        elif (x, y) == sg.BACK_TAP and not self.toast:
            self.page = "grid"
        elif y == sg.MENU_BLOCK_Y and self.page == "menu":
            self.taps += 1
            if self.taps not in self.lost:
                self.sel = sg.MENU_COLS.index(x)

    def run(self, monkeypatch, items):
        def sleep(s):
            self.t += s

        lit = lambda im, roi, *a: roi != sg.EXEC_BTN_ROI or self.sel is not None  # noqa: E731
        monkeypatch.setattr(sg, "orange_lit", lit)
        monkeypatch.setattr(sg, "selected_item", lambda im: self.sel)
        r = sg.customize(0, items[0]["item_index"], items=items, shoot=lambda: np.zeros((1280, 720, 3), np.uint8),
                         click=self.click, clock=lambda: self.t, sleep=sleep, ocr=self.ocr, calib=False)  # fmt: skip
        return r, r.action.args["customize"]


ITEMS = [{"item_index": 0, "levels": 1}, {"item_index": 2, "levels": 1}]


def test_two_items_done_in_one_menu(monkeypatch):
    m = _Menu()
    r, cz = m.run(monkeypatch, ITEMS)
    assert r.ok and m.spent == [0, 2] and cz["done"] == 2 and cz["done_items"] == [[0, 1], [2, 1]] and m.page == "grid"


def test_lost_tap_never_spends_on_previous_item(monkeypatch):
    """换到第 3 项的点击丢了，第 1 项还选中、「実行する」还亮着：补点一次；还不行就跳过，不能再花在第 1 项上。"""
    m = _Menu(lost={2})
    assert m.run(monkeypatch, ITEMS)[0].ok and m.spent == [0, 2]
    m = _Menu(lost={2, 3})
    r, cz = m.run(monkeypatch, ITEMS)
    assert not r.ok and m.spent == [0] and cz["done_items"] == [[0, 1]] and cz["on_grid"] is True


def test_selected_item_reads_orange_corners():
    from hiro.vision.customize import MENU_COLS

    img = np.full((1280, 720, 3), 255, np.uint8)
    assert sg.selected_item(img) is None
    x1, x2, y1, y2 = MENU_COLS[1][0] + 8, MENU_COLS[1][1] - 8, sg.MENU_HEADER_Y + 22, sg.MENU_HEADER_Y + 140
    for x in (x1, x2):
        for y in (y1, y2):
            img[y - 12 : y + 12, x - 12 : x + 12] = (30, 150, 250)
    assert sg.selected_item(img) == 1


class _Menu3(_Menu):
    levels = 3


def _settle(m, cz, before=400):
    """外层核对：选卡页上读到的 P = 开始时的 P − 实际花掉的。"""
    core = hif.HifCore.__new__(hif.HifCore)
    core.s = NS(observe=lambda **k: NS(fields={"produce_point": before - 40 * len(m.spent)}))
    core._settle_uncertain(cz, before)
    return cz


TWO = [{"item_index": 0, "levels": 2}]


@pytest.mark.parametrize(
    ("kw", "spent", "done_items", "again"),
    [({"silent": {2}}, 2, [[0, 2]], None), ({"dead": {2}}, 1, [[0, 1]], 1)],
)
def test_unconfirmed_level_is_checked_against_p(monkeypatch, kw, spent, done_items, again):
    """第 2 级点了「実行する」没看到提示：P 少了 = 已生效，记上、绝不再做；P 没少 = 没生效，才放回去再做一次。"""
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    m = _Menu3(**kw)
    r, cz = m.run(monkeypatch, TWO)
    assert not r.ok and cz["uncertain"] == [0, 40] and cz["done_items"] == [[0, 1]] and len(m.spent) == spent
    _settle(m, cz)
    assert cz["uncertain"] is None and cz["done_items"] == done_items
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    cards = [_card(0, A, _opt(0, [40, 40, 70]))]
    dec, _ = _dec(monkeypatch, _plan((0, (0, 2))))
    dec.decide("SPECIAL_GUIDANCE", _state(cards, 400, 1))
    dec.retry_customize(A, cz)
    assert dec.decide("SPECIAL_GUIDANCE", _state(cards, 320, 0)).action.args.get("levels") == again


def test_unconfirmed_level_is_never_redone_when_p_unknown(monkeypatch):
    """核对不了 P（弹了演出、没回到选卡页，或读数对不上）：这一项不重做，别的项照做。"""
    cz = {"done": 1, "done_items": [[0, 1]], "uncertain": [0, 40], "spent": 40, "on_grid": False}
    assert _settle(NS(spent=[0, 0]), cz)["uncertain"] == [0, 40]
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    assert _settle(NS(spent=[0] * 5), {**cz, "on_grid": True})["uncertain"] == [0, 40]
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    cards = [_card(0, A, _opt(0, [40, 40, 70]), _opt(1, [70]))]
    dec, _ = _dec(monkeypatch, _plan((0, (0, 2), (1, 1))))
    dec.decide("SPECIAL_GUIDANCE", _state(cards, 400, 1))
    dec.retry_customize(A, cz)
    assert dec.decide("SPECIAL_GUIDANCE", _state(cards, 320, 0)).action.args["item_index"] == 1


def test_several_levels_then_switch_item(monkeypatch):
    m = _Menu3()
    r, cz = m.run(monkeypatch, [{"item_index": 0, "levels": 2}, {"item_index": 1, "levels": 1}])
    assert r.ok and m.spent == [0, 0, 1] and cz["done_items"] == [[0, 2], [1, 1]] and cz["spent"] == 120


# ---- 审查意见
TABLE = ("p_card-02-act-3_039", "p_card-02-act-2_062", "p_card-02-act-1_037")


def _table_card(i, cid, **kw):
    key = "p_card-02-act-1_037-enc" if cid == TABLE[2] else "lesson_depend_block_add"
    return _card(i, cid, {"id": f"p_card_custom-040-{key}", "item_index": 0, "price": 40}, **kw)


def test_table_moves_on_to_next_card_after_failures():
    """没有 LLM：前两张各失败两次，还有名额就接着做表里第三张；画面上找不到的也一样。"""
    cards = [_table_card(i, c) for i, c in enumerate(TABLE)]
    dec, got = ProduceDeciders(CAMPUS_HIRO, None), []
    for _ in range(5):
        got.append(dec.decide("SPECIAL_GUIDANCE", _state(cards)).action.args.get("card_id"))
        dec.retry_customize(got[-1], {"done": 0, "done_items": []})
    assert got == [TABLE[0], TABLE[0], TABLE[1], TABLE[1], TABLE[2]]
    dec = ProduceDeciders(CAMPUS_HIRO, None)
    dec.decide("SPECIAL_GUIDANCE", _state(cards))
    rest = [cards[0], cards[2]]
    assert dec.decide("SPECIAL_GUIDANCE", _state(rest, left=1)).action.args["card_id"] == TABLE[2]


def test_must_be_full_card_is_dropped_when_not_affordable(monkeypatch):
    """えいえいおー 只有做满 3 级才值：P 不够时 LLM 要 3 级也不做半截；够就做满。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    opt = {"id": "p_card_custom-040_040_070-g_effect-aggressive_add-1", "item_index": 1, "price": 40, "levels": [40, 40, 70]}  # fmt: skip
    cards = [_card(0, "p_card-02-men-1_031", opt), _card(1, B, _opt(0, [20]))]
    for p, want in ((100, B), (150, "p_card-02-men-1_031")):
        dec, llm = _dec(monkeypatch, _plan((0, (0, 3)), (1, (0, 1))))
        monkeypatch.setattr("hiro.brain.deciders.card_value", lambda cid, up: 1 if cid != B else 0)
        d = dec.decide("SPECIAL_GUIDANCE", _state(cards, p))
        assert d.action.args["card_id"] == want
        assert "做满 3 级" in json.loads(llm.calls[0][1])["可定制的卡"][0]["定制项"][0]["注意"]


def test_same_name_card_picks_the_uncustomized_one_after_shift(monkeypatch):
    """两张同名卡，方案要做没定制过的那张：前面的卡消失、序号前移后，不能按旧序号点到定制过的那张。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 2)
    monkeypatch.setattr("hiro.brain.deciders.card_value", lambda cid, up: 1 if cid == B else 0)
    fresh, used = _card(1, A, _opt(0, [70]), customized=False), _card(2, A, _opt(0, [70]), customized=True)
    dec, llm = _dec(monkeypatch, _plan((0, (0, 1)), (1, (0, 1))))
    assert dec.decide("SPECIAL_GUIDANCE", _state([_card(0, B, _opt(0, [20])), fresh, used])).action.args["card_id"] == B
    assert "已经定制过" not in json.loads(llm.calls[0][1])["可定制的卡"][1]["备注"]
    d = dec.decide("SPECIAL_GUIDANCE", _state([{**fresh, "index": 0}, {**used, "index": 1}], 380, 1))
    assert d.action.args["card_index"] == 0


def test_resume_stays_on_the_started_card(monkeypatch):
    """两张同名卡，第 0 张做了一半（「カスタマイズ中」盖住，强化读成 0，12-24 seq 1136）：接着做还是第 0 张，不会花到另一张上。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 2)
    opts = [_opt(0, [70]), _opt(1, [70])]
    cards = [_card(0, A, *opts, customized=False), _card(1, A, *opts, customized=False)]
    dec, _ = _dec(monkeypatch, _plan((0, (0, 1), (1, 1))))
    assert dec.decide("SPECIAL_GUIDANCE", _state(cards)).action.args["card_index"] == 0
    dec.retry_customize(A, {"done": 1, "done_items": [[0, 1]]})
    now = [{**cards[0], "upgrade": 0, "customized": True}, cards[1]]
    a = dec.decide("SPECIAL_GUIDANCE", _state(now, 330, 1)).action.args
    assert (a["card_index"], a["item_index"], a["resume"]) == (0, 1, True)


def test_uncertain_first_item_keeps_the_rest_even_with_no_cards_left(monkeypatch):
    """第 1 项可能已生效（没核对出来）、第 2 项没做：画面「あと0枚」也接着做第 2 项，第 1 项不重做。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 2)
    cards = [_card(0, A, _opt(0, [70]), _opt(1, [70]))]
    dec, _ = _dec(monkeypatch, _plan((0, (0, 1), (1, 1))))
    dec.decide("SPECIAL_GUIDANCE", _state(cards, 400, 1))
    dec.retry_customize(A, {"done": 0, "done_items": [], "uncertain": [0, 70]})
    a = dec.decide("SPECIAL_GUIDANCE", _state(cards, 330, 0)).action.args
    assert a["item_index"] == 1 and "items" not in a and a["resume"] is True


def test_uncertain_card_with_a_twin_is_not_resumed(monkeypatch):
    """不确定做没做成（没有徽章可认）、又有一张以前定制过的同名卡：剩下的项不做，不会花到那张上。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 2)
    opts = [_opt(0, [70]), _opt(1, [70])]
    cards = [_card(0, A, *opts, customized=False), _card(1, A, *opts, customized=True)]
    dec, _ = _dec(monkeypatch, _plan((0, (0, 1), (1, 1))))
    dec.decide("SPECIAL_GUIDANCE", _state(cards, left=1))
    dec.retry_customize(A, {"done": 0, "done_items": [], "uncertain": [0, 70]})
    assert dec.decide("SPECIAL_GUIDANCE", _state(cards, 400, 1)).action.kind is ActionKind.CUSTOMIZE_END


def test_popup_settle_waits_for_a_steady_p(monkeypatch):
    core, g = _scroll_core(monkeypatch, ["c0"])
    events, g.last = [], None
    g.emit = events.append
    args = {"card_id": "c0", "customize_id": "b", "item_index": 2, "levels": 1}
    core._guidance_pending = {"cz": {"spent": 0, "uncertain": [2, 70]}, "p": 400, "args": args}
    core._settle_after_popup(None)
    assert not events and core._guidance_pending is not None
    core._settle_after_popup(330)
    assert len(events) == 1 and core._guidance_pending is None


def test_record_uses_the_state_at_decision_time(monkeypatch):
    """滑过去找卡会再观测几帧：记录里的局面还是决策那一刻的。观测会清掉 _decision_state（同真的 Session）。"""
    core, g = _scroll_core(monkeypatch, [f"c{i}" for i in range(9)])
    observe, recorded, decided = g.observe, [], []

    def obs(**k):
        g._decision_state, g.state = None, NS(page_fields=dict(g.state.page_fields), produce={})
        return observe(**k)

    def decide(page, st):
        decided.append(st)
        c = next(c for c in st.page_fields["cards"] if c["card_id"] == "c8")
        act = Action(ActionKind.CUSTOMIZE_CARD, {"card_index": c["index"], "card_id": "c8", "item_index": 0})
        return NS(action=act if len(decided) == 1 else Action(ActionKind.CUSTOMIZE_END, {}), source="rule", reason="")

    res = ExecutionResult(action=Action(ActionKind.CONTINUE, {"customize": {"done": 1}}), ok=True, page_after=sg.PAGE)
    g.observe, g.left_page, g.note = obs, (lambda *a: None), (lambda *a: None)
    g.record = lambda *a, execution=None, **k: recorded.append(g._decision_state) if execution else None
    core.deciders = NS(decide=decide)
    monkeypatch.setattr(sg, "customize", lambda *a, **k: res)
    monkeypatch.setattr(sg, "leave", lambda: NS(ok=True))
    core._special_guidance(None, entered=True)
    assert recorded == [decided[0]] and recorded[0] is decided[0]


def test_replans_once_when_scrolling_cannot_find_the_card(monkeypatch):
    dec, llm = _dec(monkeypatch, _plan((0, (0, 1))), _plan((0, (0, 1))), _plan((0, (0, 1))))
    cards = [_card(0, A, _opt(0, [70])), _card(1, B, _opt(0, [70])), _card(2, "p_card-03-men-3_058", _opt(0, [70]))]
    for _ in range(2):
        dec.decide("SPECIAL_GUIDANCE", _state(cards))
        dec.guidance_card_missing()
    assert len(llm.calls) == 2
    assert dec.decide("SPECIAL_GUIDANCE", _state(cards)).action.kind is ActionKind.CUSTOMIZE_END and len(llm.calls) == 2


def test_offers_ledger_not_applied_to_uncustomized_twin(monkeypatch):
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    card = _card(0, A, _opt(0, [40, 40, 70]), customized=False)
    (o,) = gp.offers([card], [NS(card_id=A, customize={"p_card_custom-t0": 2})])
    assert (o["room"], o["opts"][0]["costs"]) == (3, [40, 40, 70])


def test_infinity_in_plan_does_not_crash(monkeypatch):
    off = _offers(monkeypatch, _card(0, A, _opt(0, [40])))
    assert gp.check([{"card": float("inf"), "items": []}], off, 400, 2)[0] is None


# ---- 记账
def test_ledger_records_each_item_done():
    items = [{"customize_id": "a", "item_index": 0, "levels": 2}, {"customize_id": "b", "item_index": 2, "levels": 1}]
    act = Action(ActionKind.CUSTOMIZE_CARD, {"card_index": 0, "card_id": A, **items[0], "items": items})

    def ev(done_items, ok):
        cz = {"done": sum(n for _, n in done_items), "done_items": done_items}
        res = ExecutionResult(action=Action(ActionKind.CONTINUE, {"customize": cz}), ok=ok, page_after=sg.PAGE)
        a, good = executed_action(act, res)
        return [(e.args["customize_id"], e.args["levels"]) for e in events_from_step(sg.PAGE, a, good, {}, None, seq=1)]

    assert ev([[0, 2], [2, 1]], True) == [("a", 2), ("b", 1)]
    assert ev([[2, 1]], False) == [("b", 1)]
    assert ev([], False) == []


# ---- 滑动读全卡
class _Grid:
    """每行 4 张、一屏 2 行的假卡格；滑一次一行。"""

    def __init__(self, ids):
        self.rows = [ids[i : i + 4] for i in range(0, len(ids), 4)]
        self.top, self.state = 0, NS(page_fields={}, produce={})

    def observe(self, **k):
        cards = []
        for r, row in enumerate(self.rows[self.top : self.top + 2]):
            for c, cid in enumerate(row):
                cards.append({"index": len(cards), "row": r, "col": c, "card_id": cid, "name": cid, "upgrade": 1,
                              "available": not cid.startswith("dim"), "center": [c, r], "customizations": []})  # fmt: skip
        f = {"cards": cards, "scrollable": len(self.rows) > 2, "at_top": self.top == 0, "cards_left": 2}
        self.state.page_fields.update(f)
        return NS(fields=f)

    def scroll(self, region, down, swipe, px=None):
        self.top = max(0, min(len(self.rows) - 2, self.top + (1 if down else -1)))


class _PixelGrid(_Grid):
    """按像素算的卡格：行距 160、整格在卡格区里才读得到（customize.GRID_REGION）；fling：滑动带惯性，实际走的是手指的几倍。"""

    def __init__(self, ids, fling=1.0, miss=()):
        super().__init__(ids)
        self.off, self.fling, self.miss = 0.0, fling, set(miss)
        self.max_off = max(0, 637 + 160 * len(self.rows) - 19 - 1000)

    def observe(self, **k):
        cards, seen = [], {}
        for r, row in enumerate(self.rows):
            y = 637 + 160 * r - self.off
            if y < 596 or y + 141 > 1008:
                continue
            for c, cid in enumerate(row):
                if cid in self.miss:
                    continue
                cards.append({"index": len(cards), "row": seen.setdefault(r, len(seen)), "col": c, "card_id": cid, "name": cid,
                              "upgrade": 1, "available": not cid.startswith("dim"), "center": [c, y], "customizations": []})  # fmt: skip
        f = {"cards": cards, "scrollable": self.max_off > 0, "at_top": self.off == 0, "cards_left": 2}
        self.state.page_fields.update(f)
        return NS(fields=f)

    def scroll(self, region, down, swipe, px=None):
        d = (px or 160) * self.fling
        self.off = max(0, min(self.max_off, self.off + (d if down else -d)))


def _scroll_core(monkeypatch, ids, grid=None):
    from hiro.produce import card_ops

    g = grid or _Grid(ids)
    monkeypatch.setattr(card_ops, "_dialog_swipe", g.scroll)
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    core = hif.HifCore.__new__(hif.HifCore)
    core.s = g
    return core, g


def test_reads_customizable_cards_below_first_screen(monkeypatch):
    """12-24：能定制的 9 张只读到 8 张（翔び立て！在第 3 行）。往下滑读到它，再滑回最上面；要点它时再滑过去。"""
    ids = [f"c{i}" for i in range(9)] + ["dim0", "dim1", "dim2"]
    core, g = _scroll_core(monkeypatch, ids)
    more = core._guidance_all_cards(g.observe().fields["cards"])
    assert [c["card_id"] for c in more] == ["c8"] and more[0]["index"] >= 100 and g.top == 0
    at = core._guidance_locate("c8")
    assert g.top == 1 and g.state.page_fields["cards"][at]["card_id"] == "c8"
    assert core._guidance_locate("nope") is None


def test_does_not_scroll_when_everything_is_visible(monkeypatch):
    core, g = _scroll_core(monkeypatch, [f"c{i}" for i in range(6)] + ["dim0", "dim1", "dim2"])
    monkeypatch.setattr(core, "_guidance_scroll", lambda down: pytest.fail("不该滑"))
    assert core._guidance_all_cards(g.observe().fields["cards"]) == []


@pytest.mark.parametrize(
    ("reads", "want"), [([77, 770, 770], 770), ([680, None, 750, 760], None), ([None] * 4, None), ([5, None, 5, 5], 5)]
)
def test_p_needs_two_equal_frames_in_a_row(monkeypatch, reads, want):
    core, g = _scroll_core(monkeypatch, ["c0"])
    rest = reads[1:]
    g.observe = lambda **k: NS(fields={"produce_point": rest.pop(0)})
    assert core._guidance_p(NS(fields={"produce_point": reads[0]})) == want


@pytest.mark.parametrize(("p_after", "recorded"), [(330, ["b"]), (400, []), (365, [])])
def test_level_hidden_by_popup_is_settled_on_reentry(monkeypatch, p_after, recorded):
    """整个循环：点了「実行する」就弹获得演出，没看到提示也没回到选卡页。主循环点过后重进，按 P 核对：少了它的价才补一条记账。"""
    core, g = _scroll_core(monkeypatch, ["c0"])
    p, page, events = [400], [None, "ACQUIRE", None], []
    observe = g.observe

    def obs(**k):
        o = observe(**k)
        o.fields["produce_point"] = g.state.page_fields["produce_point"] = p[0]
        return o

    def customize(ci, ii, levels=1, cards=None, items=None):
        p[0] = p_after
        cz = {"done": 0, "done_items": [], "maxed": [], "spent": 0, "uncertain": [2, 70], "on_grid": False}
        return ExecutionResult(action=Action(ActionKind.CONTINUE, {"customize": cz}), ok=False, page_after=sg.PAGE)

    args = {"card_index": 0, "card_id": "c0", "customize_id": "b", "item_index": 2, "levels": 1}
    todo = [Action(ActionKind.CUSTOMIZE_CARD, args)]
    g.observe, g.last, g.emit = obs, None, events.append
    g.left_page, g.record, g.recover, g.note = (lambda *a: page.pop(0)), (lambda *a, **k: None), (lambda *a: None), (lambda *a: None)  # fmt: skip
    core.deciders = NS(begin_special_guidance=lambda: None, retry_customize=lambda *a: None,
                       decide=lambda *a: NS(action=todo.pop() if todo else Action(ActionKind.CUSTOMIZE_END, {}), source="rule", reason=""))  # fmt: skip
    monkeypatch.setattr(sg, "enter", lambda pf: NS(ok=True, error=None))
    monkeypatch.setattr(sg, "customize", customize)
    monkeypatch.setattr(sg, "leave", lambda: NS(ok=True))
    monkeypatch.setattr(core, "_guidance_card_limit", lambda: 2)
    assert core._special_guidance(None) is True and events == []  # 换页了，交回主循环
    core._special_guidance(None, entered=True)
    assert [(e.kind, e.args["customize_id"], e.args["levels"]) for e in events] == [("CARD_CUSTOMIZE", c, 1) for c in recorded]  # fmt: skip
    assert core._guidance_pending is None


def test_reentry_reads_from_the_top(monkeypatch):
    """做完下面一屏的卡、弹演出后重进，卡格停在下面：先滑回最上面再读，上面的卡不会当成找不到。"""
    core, g = _scroll_core(monkeypatch, [f"c{i}" for i in range(9)])
    g.top, seen = 1, []
    g.left_page, g.record, g.recover, g.note = (lambda *a: None), (lambda *a, **k: None), (lambda *a: None), (lambda *a: None)  # fmt: skip
    core.deciders = NS(decide=lambda page, st: seen.append([c["card_id"] for c in st.page_fields["cards"]])
                       or NS(action=Action(ActionKind.CUSTOMIZE_END, {}), source="rule", reason=""))  # fmt: skip
    monkeypatch.setattr(sg, "leave", lambda: NS(ok=True))
    core._special_guidance(None, entered=True)
    assert seen == [[f"c{i}" for i in range(9)]]


def test_card_below_first_screen_is_customized_at_its_real_position(monkeypatch):
    """整个循环：方案里的卡在下面一屏，滑过去后按那一屏的格子序号点。"""
    core, g = _scroll_core(monkeypatch, [f"c{i}" for i in range(9)])
    seen, calls = [], []
    g.left_page, g.record, g.recover, g.note = (lambda *a: None), (lambda *a, **k: None), (lambda *a: None), (lambda *a: None)  # fmt: skip

    def decide(page, st):
        seen.append(st.page_fields["cards"])
        if len(seen) > 1:
            return NS(action=Action(ActionKind.CUSTOMIZE_END, {}), source="rule", reason="")
        c = next(c for c in seen[0] if c["card_id"] == "c8")
        return NS(action=Action(ActionKind.CUSTOMIZE_CARD, {"card_index": c["index"], "card_id": "c8", "item_index": 0}), source="rule", reason="")  # fmt: skip

    def customize(ci, ii, levels=1, cards=None):
        calls.append(next(c["card_id"] for c in cards if c["index"] == ci))
        cz = {"done": 1, "done_items": [[0, 1]], "on_grid": True}
        return ExecutionResult(action=Action(ActionKind.CONTINUE, {"customize": cz}), ok=True, page_after=sg.PAGE)

    core.deciders = NS(decide=decide, begin_special_guidance=lambda: None, retry_customize=lambda *a: None)
    monkeypatch.setattr(sg, "enter", lambda pf: NS(ok=True, error=None))
    monkeypatch.setattr(sg, "customize", customize)
    monkeypatch.setattr(sg, "leave", lambda: NS(ok=True))
    g.state.produce = {}
    core._special_guidance(None)
    assert calls == ["c8"]


@pytest.mark.parametrize("fling", [1.0, 1.3, 1.4, 1.55])
def test_overshoot_on_guidance_page_still_reads_the_rest(monkeypatch, fling):
    """12-24 选拔：滑一次走了 200–250 像素，第 2 屏只剩第 3 行、和第 1 屏没有重叠 → 只用了第一屏的 8 张。往回滑半行就接得上。"""
    ids = [f"c{i}" for i in range(11)] + ["dim0"] + [f"dim{i}" for i in range(1, 9)]
    core, g = _scroll_core(monkeypatch, ids, _PixelGrid(ids, fling))
    first = g.observe().fields["cards"]
    assert [c["card_id"] for c in first] == ids[:8]
    assert [c["card_id"] for c in core._guidance_all_cards(first)] == ["c8", "c9", "c10"] and g.off == 0
    for cid in ("c8", "c5", "c10"):
        at = core._guidance_locate(cid)
        assert at is not None and g.state.page_fields["cards"][at]["card_id"] == cid


def test_locate_finds_a_row_that_every_big_step_jumps_over(monkeypatch):
    ids = [f"c{i}" for i in range(28)]
    core, g = _scroll_core(monkeypatch, ids, _PixelGrid(ids, 2.3))
    for i in range(20):
        at = core._guidance_locate(f"c{i}")
        assert at is not None and g.state.page_fields["cards"][at]["card_id"] == f"c{i}"


def test_guidance_cell_covered_by_ring_does_not_break_the_scan(monkeypatch):
    ids = [f"c{i}" for i in range(11)] + ["dim0"]
    grid = _PixelGrid(ids, miss=["c6"])
    core, g = _scroll_core(monkeypatch, ids, grid)
    first = g.observe().fields["cards"]
    grid.miss = set()
    assert [c["card_id"] for c in core._guidance_all_cards(first)] == ["c8", "c9", "c10"]


def test_last_cell_of_first_screen_missing_is_read_again(monkeypatch):
    """第一屏最右下那格没读到：从排列上看不出来，拼不上就回到最上面重新读第一屏。"""
    ids = [f"c{i}" for i in range(11)] + ["dim0"]
    grid = _PixelGrid(ids, miss=["c7"])
    core, g = _scroll_core(monkeypatch, ids, grid)
    first = g.observe().fields["cards"]
    scroll = g.scroll

    def clear(*a, **k):
        g.miss = set()
        scroll(*a, **k)

    from hiro.produce import card_ops

    monkeypatch.setattr(card_ops, "_dialog_swipe", clear)
    assert [c["card_id"] for c in core._guidance_all_cards(first)] == ["c8", "c9", "c10"] and g.off == 0


@pytest.mark.parametrize(
    "n, fling, lost", [(12, 1.4, 1), (16, 1.4, 1), (20, 1.4, 1), (16, 1.4, 3), (20, 1.4, 3), (20, 0.8, 0)]
)
def test_one_lost_swipe_is_not_the_bottom(monkeypatch, n, fling, lost):
    """滑动丢了一次 / 走得不到一行，这一屏没有新行：再滑一次确认，不当成到底。"""
    from hiro.produce import card_ops

    ids = [f"c{i}" for i in range(n)]
    core, g = _scroll_core(monkeypatch, ids, _PixelGrid(ids, fling))
    scroll, count = card_ops._dialog_swipe, []

    def drop(*a, **k):
        count.append(1)
        if len(count) != lost:
            scroll(*a, **k)

    monkeypatch.setattr(card_ops, "_dialog_swipe", drop)
    got = [c["card_id"] for c in core._guidance_all_cards(g.observe().fields["cards"])]
    assert got == ids[8:n] and g.off == 0


@pytest.mark.parametrize("fling", [1.0, 1.25, 1.5, 1.56])
@pytest.mark.parametrize("n", [12, 16, 20, 24, 28])
def test_many_customizable_cards_keep_what_was_joined(monkeypatch, n, fling):
    """能定制的卡很多、中途有一屏接不上：前面接好的照用，不退回只用第一屏。"""
    ids = [f"c{i}" for i in range(n)]
    core, g = _scroll_core(monkeypatch, ids, _PixelGrid(ids, fling))
    got = [c["card_id"] for c in core._guidance_all_cards(g.observe().fields["cards"])]
    assert got == ids[8:n] and g.off == 0


# ---- 同名同强化的两张卡（12-25：两张「巻き返し+」，第二张在下面一屏，被当成重复的去掉）
class _Real(_PixelGrid):
    """会变的卡格：做满的卡消失、后面的往前移，没做满的留在原位带徽章。cards = [{id, up, room, done}]，不能定制的（room=0）排最后。"""

    def __init__(self, cards, fling=1.0, badge=True):
        super().__init__([], fling)
        self.all = [{"up": 1, "room": 1, "done": 0, "old": False, **c, "uid": i} for i, c in enumerate(cards)]
        self.badge, self.left, self.p = badge, 2, 600
        self.misread, self.tapped = {}, 0  # 做过第一张之后，这几张（uid）读成什么
        self.acts: list = []  # 每次定制实际做成几级（0 = 点击丢了，-n = 做成 n 级后弹获得演出）；不够时全做成
        self.reads_wrong = lambda: True
        self.left_unread, self.wrong_taps = False, []  # 「あと N枚」读不出；点错的（按每次点击判断）
        self._decision_state, self.last = None, None

    def layout(self):
        live = [c for c in self.all if c["room"] > c["done"]]
        cards = live + [c for c in self.all if c["room"] <= c["done"]]
        self.rows = [cards[i : i + 4] for i in range(0, len(cards), 4)]
        self.max_off = max(0, 637 + 160 * len(self.rows) - 19 - 1000)
        self.off = min(self.off, self.max_off)

    def observe(self, **k):
        self.layout()
        cards, seen = [], {}
        for r, row in enumerate(self.rows):
            y = 637 + 160 * r - self.off
            if y < 596 or y + 141 > 1008:
                continue
            for c, x in enumerate(row):
                on = x["room"] > x["done"] and bool(self.left > 0 or x.get("part"))  # 做了一半的「あと0枚」时还亮着
                cards.append({"index": len(cards), "row": seen.setdefault(r, len(seen)), "col": c, "card_id": x["id"], "name": x["id"],
                              "upgrade": x["up"], "customized": x["old"] or bool(self.badge and x["done"]), "available": on, "center": [c, y],
                              "customizations": [_opt(0, [40] * 3)] if on else [], "uid": x["uid"]})  # fmt: skip
                cards[-1].update(self.misread.get(x["uid"], {}) if self.tapped and self.reads_wrong() else {})
                if not cards[-1]["card_id"] or (not cards[-1]["upgrade"] and x["up"]):
                    cards[-1]["customizations"] = []  # 没认出 / 强化读错：查不到定制项
        f = {"cards": cards, "scrollable": self.max_off > 0, "at_top": self.off == 0, "cards_left": None if self.left_unread else self.left, "produce_point": self.p}  # fmt: skip
        self.state = GameState(page_fields={**self.state.page_fields, **f}, produce=self.state.produce)
        return NS(fields=f)

    left_page = staticmethod(lambda *a: None)
    record = recover = note = staticmethod(lambda *a, **k: None)


def _twin_run(monkeypatch, g, *replies, deck=None):
    """整个循环 + 真的决策器。返回 (依次定制了哪几张 [(uid, 级数)], LLM 收到的卡, llm)。"""
    core, _ = _scroll_core(monkeypatch, [], g)
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    dec, llm = _dec(monkeypatch, *replies)
    g.state.produce = {
        "deck": [{"card_id": c["id"], "upgrade": c["up"], "customized": c["old"]} for c in g.all]
        if deck is None
        else deck
    }
    monkeypatch.setattr(ProduceDeciders, "produce_state", lambda self, st: None)
    monkeypatch.setattr("hiro.vision.customize.master_offers", lambda cid, up: [] if cid.startswith("d") else [{}])
    monkeypatch.setattr("hiro.brain.deciders.card_value", lambda cid, up: 0)
    core.deciders, did = dec, []

    def customize(ci, ii, levels=1, cards=None, items=None):
        cell = next(c for c in cards if c["index"] == ci)
        x, g.tapped = g.all[cell["uid"]], g.tapped + 1
        # 新开的一张这次没动过；接着做的必须就是上次点的那张
        if (g.args.get("resume") and x["uid"] != g.last_uid) or (not g.args.get("resume") and x.get("part")):
            g.wrong_taps.append((x["uid"], g.args.get("resume")))
        g.last_uid = x["uid"]
        act = g.acts.pop(0) if g.acts else levels
        # 小数：做成整数那几级之后，下一级点了没看到结果（.5 其实做成了，.25 没做成）
        k = min(levels, int(abs(act)))
        unsure = abs(act) % 1 if k < levels else 0
        n = k + (unsure == 0.5)
        if g.left <= 0 and not x.get("part"):
            k = n = unsure = 0  # 压暗的点了没反应
        if n:
            did.append((x["uid"], n))
            g.left -= not x.get("part")
            x["done"], x["part"], g.p = x["done"] + n, True, g.p - 40 * n
        if act < 0:
            g.popup = True
        cz = {"done": k, "done_items": [[ii, k]] if k else [], "on_grid": act >= 0}
        if unsure:
            cz["uncertain"] = [ii, 40]
            g.unsure = True
        return ExecutionResult(
            action=Action(ActionKind.CONTINUE, {"customize": cz}), ok=k == levels and act >= 0, page_after=sg.PAGE
        )

    def decide(page, st, ask=dec.decide):
        d = ask(page, st)
        g.args = d.action.args
        return d

    monkeypatch.setattr(dec, "decide", decide)
    g.popup = g.unsure = False
    g.last_uid = None
    g.left_page = lambda *a: "ACQUIRE" if g.popup else None

    def emit(ev):
        g.state = GameState(page_fields=g.state.page_fields, produce=apply_event(g.state, ev)[0].produce)

    def record(*a, decision=None, execution=None, **k):  # 和实机一样：做成的级数记进牌组
        if decision is not None and execution is not None:
            act, ok = executed_action(decision.action, execution)
            for ev in events_from_step(sg.PAGE, act, ok, g.state.page_fields, g.state.produce, seq=1):
                emit(ev)

    g.record, g.emit = record, emit
    monkeypatch.setattr(sg, "enter", lambda pf: NS(ok=True, error=None))
    monkeypatch.setattr(sg, "customize", customize)
    monkeypatch.setattr(sg, "leave", lambda: NS(ok=True))
    monkeypatch.setattr(core, "_guidance_card_limit", lambda: 2)
    core._special_guidance(None)
    while g.popup:  # 主循环点过获得演出后重进
        g.popup = False
        core._special_guidance(None, entered=True)
    if (
        deck is None and not g.misread and not g.unsure and not g.left_unread
    ):  # 记账和实际一样（强化、旧徽章都一样的两张分不开，只比总的）
        booked, real = {}, {}
        for x, c in zip(g.all, g.state.produce["deck"], strict=True):
            booked.setdefault((x["id"], x["up"], x["old"]), []).append(sum((c.get("customize") or {}).values()))
            real.setdefault((x["id"], x["up"], x["old"]), []).append(sum(n for u, n in did if u == x["uid"]))
        assert {k: sorted(v) for k, v in booked.items()} == {k: sorted(v) for k, v in real.items()}
    offered = json.loads(llm.calls[0][1])["可定制的卡"] if llm.calls else []
    return did, offered, llm


def _cards_1225(**second):
    """12-25 的排列：第 0 张和第 8 张都是「巻き返し+」，后面是不能定制的。"""
    ids = ["X", *(f"c{i}" for i in range(1, 8))]
    return [{"id": i, "room": 3 if i == "X" else 1} for i in ids] + [{"id": "X", "room": 3, **second}, {"id": "c9"}] + [
        {"id": f"d{i}", "room": 0} for i in range(9)
    ]  # fmt: skip


@pytest.mark.parametrize("fling", [1.0, 1.4])
def test_twin_below_is_offered_and_tapped(monkeypatch, fling):
    """AI 看得到两张；选中下面那张，点到的就是下面那张。"""
    did, offered, _ = _twin_run(monkeypatch, _Real(_cards_1225(), fling), _plan((8, (0, 3))))
    assert len(offered) == 10 and did == [(8, 3)]


@pytest.mark.parametrize("levels", [3, 1])
@pytest.mark.parametrize("order", [(0, 8), (8, 0)])
def test_both_twins_are_done_once_each(monkeypatch, levels, order):
    """两张都选：做满（消失、后面的前移）或没做满（留在原位），都是一张做一次，不会在同一张上做两次。"""
    did, _, llm = _twin_run(monkeypatch, _Real(_cards_1225()), _plan(*((c, (0, levels)) for c in order)))
    assert sorted(did) == [(0, levels), (8, levels)] and len(llm.calls) == 1


def test_twin_below_after_other_card_vanished(monkeypatch):
    """先做满别的卡、整列前移一格，再做下面那张：还是原来选的那张。"""
    did, _, _ = _twin_run(monkeypatch, _Real(_cards_1225()), _plan((3, (0, 1)), (8, (0, 2))))
    assert did == [(3, 1), (8, 2)]


def test_only_one_twin_chosen_is_not_done_twice(monkeypatch):
    did, _, _ = _twin_run(monkeypatch, _Real(_cards_1225()), _plan((0, (0, 1))))
    assert did == [(0, 1)]


def test_twin_with_other_upgrade_or_badge_is_tapped_exactly(monkeypatch):
    for second in ({"up": 2}, {"old": True}):
        did, _, _ = _twin_run(monkeypatch, _Real(_cards_1225(**second)), _plan((8, (0, 1))))
        assert did == [(8, 1)], second


@pytest.mark.parametrize("fling", [0.6, 1.0, 1.4])
def test_overlapping_rows_are_one_card(monkeypatch, fling):
    """滚动时同一行读到两次：只有一张的卡只算一张。"""
    cards = [{"id": f"c{i}"} for i in range(14)] + [{"id": f"d{i}", "room": 0} for i in range(6)]
    _, offered, _ = _twin_run(monkeypatch, _Real(cards, fling), {"plan": []})
    assert len(offered) == 14


@pytest.mark.parametrize("deck", [[], [{"card_id": c, "upgrade": 1} for c in ("X", *(f"c{i}" for i in range(1, 10)))]])
def test_twin_not_in_the_ledger_is_not_offered(monkeypatch, deck):
    """记账的牌组里没有两张（或没有牌组）：分不清是真有两张还是读了两次，只列第一屏那张。"""
    did, offered, _ = _twin_run(monkeypatch, _Real(_cards_1225()), _plan((8, (0, 1))), deck=deck)
    assert len(offered) == 9 and did == [(9, 1)]


def test_plain_copy_in_the_ledger_is_not_a_second_card(monkeypatch):
    """牌组里是一张 +1、一张 +0（不能定制），+1 那张滚动时被读成两张：强化对不上，只算一张。"""
    core, _ = _scroll_core(monkeypatch, [], _Real([]))
    core.s.state.produce = {"deck": [{"card_id": "X", "upgrade": 1}, {"card_id": "X", "upgrade": 0}]}
    x = {"card_id": "X", "upgrade": 1}
    assert core._guidance_drop_repeats([x], [dict(x), {"card_id": "Y", "upgrade": 1}]) == [
        {"card_id": "Y", "upgrade": 1}
    ]
    core.s.state.produce["deck"][1]["upgrade"] = 1
    assert len(core._guidance_drop_repeats([x], [dict(x), dict(x)])) == 1


def test_unreadable_badge_never_customizes_one_twin_twice(monkeypatch):
    """做了一半的那张徽章没读出来、重新读时下面那张又没读到：分不清是哪张，剩下的不做。"""
    g = _Real(_cards_1225(), badge=False)
    core_scan = hif.HifCore._guidance_all_cards
    n = []

    def scan(self, cards):
        n.append(1)
        if len(n) == 1:
            return core_scan(self, cards)
        self._guidance_scan_ok = False
        return []

    monkeypatch.setattr(hif.HifCore, "_guidance_all_cards", scan)
    did, _, _ = _twin_run(monkeypatch, g, _plan((0, (0, 1)), (8, (0, 1))), _plan((0, (0, 1))))
    assert [u for u, _ in did].count(0) == 1


# 第二轮起，做了一半 / 还没做的那张读错：强化读成 0 / None、没认出、徽章没读到
WRONG = [{"upgrade": 0}, {"upgrade": None}, {"card_id": None}, {"customized": None}, {"customized": False}]


@pytest.mark.parametrize("wrong", [{}, *WRONG], ids=str)
@pytest.mark.parametrize("popup", [False, True])
@pytest.mark.parametrize("uid", [0, 8])
@pytest.mark.parametrize("left", [1, 2])
def test_half_done_twin_never_continues_on_the_other(monkeypatch, wrong, popup, uid, left):
    """选一张做 3 级只做成 1 级（点击丢了 / 弹了获得演出）：接着做只能是同一张，读错了就不做。"""
    g = _Real(_cards_1225())
    g.left, g.misread, g.acts = left, {uid: wrong}, [-1 if popup else 1]
    did, _, _ = _twin_run(monkeypatch, g, _plan((uid, (0, 3))))
    assert did[0] == (uid, 1) and {u for u, _ in did} == {uid}, did
    # 读对了就要接着做完。弹演出后重进、名额又用完了：第一屏有压暗的就不往下滑，下面那张看不到，做不了
    if not wrong and not (popup and left == 1 and uid == 8):
        assert did == [(uid, 1), (uid, 2)]


@pytest.mark.parametrize("popup", [False, True])
def test_half_done_card_continues_beside_a_dimmed_twin(monkeypatch, popup):
    """12-25 有一张 +1、一张不能定制（压暗）的 +0 同名卡：+1 那张只做成 1 级时照样接着做完。"""
    g = _Real([{"id": "X", "room": 3}, {"id": "c1"}, {"id": "X", "up": 0, "room": 0}, {"id": "d1", "room": 0}])
    g.acts = [-1 if popup else 1]
    assert _twin_run(monkeypatch, g, _plan((0, (0, 3))))[0] == [(0, 1), (0, 2)]


@pytest.mark.parametrize(
    "acts, want", [([0, 3, 0, 3], [(0, 3), (8, 3)]), ([1, 2, 1, 2], [(0, 1), (0, 2), (8, 1), (8, 2)])]
)
def test_each_twin_gets_its_own_retry(monkeypatch, acts, want):
    """两张都选、每张第一次都没做完：各自再试一次，不因为第一张试过就不管第二张。"""
    g = _Real(_cards_1225())
    g.acts = acts
    assert _twin_run(monkeypatch, g, _plan((0, (0, 3)), (8, (0, 3))))[0] == want


def test_a_card_is_retried_only_once(monkeypatch):
    g = _Real(_cards_1225())
    g.acts = [0, 0, 0, 0, 0, 0]
    did, _, _ = _twin_run(monkeypatch, g, _plan((3, (0, 1))))
    assert did == [] and len(g.acts) == 4


def test_half_done_twin_with_an_old_badge_on_the_other(monkeypatch):
    """另一张以前就带徽章，做了一半的这张没认出来：带徽章的只剩那一张，也不能当成它。"""
    for wrong in WRONG:
        g = _Real(_cards_1225(old=True))
        g.misread, g.acts = {0: wrong}, [1]
        did, _, _ = _twin_run(monkeypatch, g, _plan((0, (0, 3))))
        assert {u for u, _ in did} == {0}, wrong


@pytest.mark.parametrize("wrong", [{"upgrade": 0}, {"upgrade": None}, {"card_id": None}, {"customized": None}], ids=str)
@pytest.mark.parametrize("second", [{"up": 2}, {"old": True}], ids=str)
def test_planned_twin_misread_later_is_not_swapped(monkeypatch, wrong, second):
    """先做别的卡，再轮到下面那张时它读错了：不会拿它的定制项做到另一张（强化 / 徽章不同）上。"""
    g = _Real(_cards_1225(**second))
    g.misread = {8: wrong}
    did, _, _ = _twin_run(monkeypatch, g, _plan((3, (0, 1)), (8, (0, 2))), {"plan": []})
    assert did in ([(3, 1)], [(3, 1), (8, 2)]), did


@pytest.mark.parametrize("wrong", [{"card_id": None, "customized": None}, {"upgrade": 0}], ids=str)
def test_done_twin_with_unread_badge_is_not_done_again(monkeypatch, wrong):
    """两张都选，第一张做 1 级留在原位、徽章读不出，第二张又读错：第一张不会再做一次。"""
    g = _Real(_cards_1225(), badge=False)
    g.misread = {8: wrong}
    did, _, _ = _twin_run(monkeypatch, g, _plan((0, (0, 1)), (8, (0, 1))), {"plan": []})
    assert did in ([(0, 1)], [(0, 1), (8, 1)]), did


def test_lost_tap_on_a_twin_is_retried_on_the_same_card(monkeypatch):
    for uid in (0, 8):
        g = _Real(_cards_1225())
        g.acts = [0]
        assert _twin_run(monkeypatch, g, _plan((uid, (0, 2))))[0] == [(uid, 2)]


def test_table_only_loop_with_twins(monkeypatch):
    """没有 LLM：优先表照样能做两张同名卡，各一次。"""
    cards = [{**c, "id": TABLE[2]} if c["id"] == "X" else c for c in _cards_1225()]
    monkeypatch.setattr("hiro.state.knowledge.CUSTOMIZE_PRIORITY", [(TABLE[2], "x", ["t0"], "w")])
    monkeypatch.setattr("hiro.brain.deciders._customize_text", lambda i: i)
    monkeypatch.setattr("hiro.brain.deciders.llm_path_on", lambda n: False)
    did, _, _ = _twin_run(monkeypatch, _Real(cards))
    assert sorted(u for u, _ in did) == [0, 8]


def test_table_card_put_back_after_recalculating_does_not_crash(monkeypatch):
    """优先表重算出来的那张点击丢了、放回后强化又没读出来：照常再做一次，不会报异常离开。"""
    dec = ProduceDeciders(CAMPUS_HIRO, None)
    a, b = _table_card(0, TABLE[0]), _table_card(1, TABLE[1])
    dec.decide("SPECIAL_GUIDANCE", _state([a], left=1))
    dec.decide("SPECIAL_GUIDANCE", _state([b], left=1))
    dec.retry_customize(TABLE[1], {"done": 0, "done_items": []})
    d = dec.decide("SPECIAL_GUIDANCE", _state([{**b, "upgrade": None}], left=1))
    assert d.action.args.get("card_id") == TABLE[1]


def _random_run(seed, twins):
    """随机的卡、方案、点击丢失 / 做一半 / 弹演出 / 某张读错，跑完整个循环 → (选的 {uid: 级数}, 实际做的, 是不是一切正常, 点错的, 场面)。"""
    r = random.Random(seed)
    n = r.randint(3, 14)
    cards = [{"id": f"c{i}", "room": r.choice([1, 2, 3]), "old": r.random() < 0.1} for i in range(n)]
    pick, pair = r.sample(range(n), 2), []
    dims = [{"id": f"d{i}", "room": 0} for i in range(r.randint(1, 9))]
    if twins:
        a, b = pair = r.sample(range(n), 2)
        cards[b]["id"], cards[a]["room"], cards[b]["room"] = cards[a]["id"], 3, 3
        cards[b]["up"] = r.choice([1, 1, 1, 2])
        for x in (cards[a], cards[b]):
            x["old"] = r.random() < 0.5
            x["room"] = r.choice([1, 2, 3]) if x["old"] else 3  # 以前做过几级不知道
        if r.random() < 0.3:
            dims.insert(0, {"id": cards[a]["id"], "up": 0, "room": 0})
        if r.random() < 0.7:
            pick = (
                [a, b] if r.random() < 0.5 else [r.choice([a, b]), r.choice([x for x in range(n) if x not in (a, b)])]
            )
        r.shuffle(pick)
    g = _Real(cards + dims, r.choice([0.8, 1.0, 1.3]))
    g.left, g.acts = r.choice([1, 2, 2]), [r.choice([0, 1, 2, -1, 3, 3, 0.25, 1.5, -1.25, -0.5]) for _ in range(6)]
    g.left_unread = r.random() < 0.15
    if r.random() < 0.2:
        g.acts = []  # 每次都做成
    easy = (
        not g.acts and not g.left_unread and not (pair and all(cards[x]["old"] for x in pair))
    )  # 两张都带旧徽章会少做
    if r.random() < 0.4:
        g.misread = {
            r.choice(pick + pair): r.choice([*WRONG, {"available": False}]) for _ in range(r.choice([1, 1, 2]))
        }
    # 带旧徽章的不知道做过几级，按做过 1 级算：最多再做 2 级
    want = {p: r.randint(1, max(1, min(cards[p]["room"], 3 - cards[p]["old"]))) for p in pick[: g.left]}
    scene = f"seed {seed} 同名 {pair} 方案 {want} 每次做成 {g.acts} 读错 {g.misread}"
    with pytest.MonkeyPatch.context() as mp:
        did, _, _ = _twin_run(mp, g, _plan(*((p, (0, k)) for p, k in want.items())), {"plan": []}, {"plan": []})
    return want, did, easy and not g.misread, g.wrong_taps, scene


def test_old_badged_twin_misread_after_the_first_is_done(monkeypatch):
    """两张都带旧徽章（不知道还能做几级）：做完第一张、它还在列表里，第二张读错时不能把第一张当成第二张。"""
    for wrong in WRONG[:3]:
        g = _Real(_cards_1225(old=True))
        g.all[0]["old"], g.misread = True, {8: wrong}
        did, _, _ = _twin_run(monkeypatch, g, _plan((0, (0, 1)), (8, (0, 1))), {"plan": []})
        assert did == [(0, 1)], wrong


def test_last_level_unsure_then_the_other_twin_is_misread(monkeypatch):
    """第一张最后一级不知道做成没有（其实没成，还在列表里），第二张又没认出：不会把第一张当成第二张。"""
    g = _Real(_cards_1225(old=True))
    g.acts, g.misread = [2.25], {8: {"card_id": None}}
    did, _, _ = _twin_run(monkeypatch, g, _plan((0, (0, 3)), (8, (0, 1))), {"plan": []})
    assert did == [(0, 2)]


def test_half_done_twin_out_of_sight_after_popup(monkeypatch):
    """两张都没做满：第二张弹了演出，重进后「あと0枚」、它在下面没读到，亮着的第一张不能当成它接着做。"""
    g = _Real(_cards_1225())
    g.acts = [1, -1]
    did, _, _ = _twin_run(monkeypatch, g, _plan((0, (0, 1)), (8, (0, 3))), {"plan": []})
    assert did == [(0, 1), (8, 1)]


def test_random_runs_never_touch_the_wrong_card():
    """不管点击丢了、做一半、弹演出还是读错：只做方案里选的卡、不超过选的级数；没有同名卡的局也一样。"""
    for seed in range(1200):
        want, did, easy, wrong, scene = _random_run(seed, twins=seed % 4 != 0)
        total: dict = {}
        for uid, k in did:
            total[uid] = total.get(uid, 0) + k
        assert not wrong and all(k <= want.get(uid, 0) for uid, k in total.items()), (scene, did, wrong)
        assert not easy or total == want, (scene, did)  # 没读错、每次都做成：选的都要做完


def test_full_twin_from_last_time_is_not_matched(monkeypatch):
    """上一次特別指導一张做满、一张做了 1 级：能选的只会是没做满的那张，次数和记账都按它算。"""
    from hiro.state.produce import DeckCard

    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    o = _opt(0, [40, 40, 70])
    levels = [{o["id"]: 3}, {o["id"]: 1}]
    card = _card(0, A, o, customized=True)
    assert gp.deck_index(card, [{"card_id": A, "upgrade": 1, "customized": True, "customize": z} for z in levels]) == 1
    assert (
        gp.deck_index(card, [{"card_id": A, "upgrade": 1, "customized": True, "customize": z} for z in levels[::-1]])
        == 0
    )
    for zs in (levels, levels[::-1]):
        offer = gp.offers([card], [DeckCard(A, 1, True, z) for z in zs])[0]
        assert offer["room"] == 2 and offer["opts"][0]["done"] == 1
    # 徽章没读到：按做过算（宁可少算次数）
    assert gp.offers([{**card, "customized": None}], [DeckCard(A, 1), DeckCard(A, 1, True, levels[1])])[0]["room"] == 2


def test_ledger_follows_the_half_done_twin(monkeypatch):
    """第一张做满、第二张做了一半再接着做：级数都记在各自那张上；弹演出后补记的也一样。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    deck = [{"card_id": A, "upgrade": 1}, {"card_id": A, "upgrade": 1}]
    st = lambda cards, left: GameState(page_fields={"produce_point": 600, "cards_left": left, "cards": cards}, produce={"deck": deck})  # noqa: E731  # fmt: skip
    o = _opt(0, [40, 40, 70])
    dec, _ = _dec(monkeypatch, _plan((0, (0, 3)), (1, (0, 3))))
    monkeypatch.setattr(ProduceDeciders, "produce_state", lambda self, st: None)
    first = dec.decide(
        "SPECIAL_GUIDANCE", st([_card(0, A, o, customized=False), _card(100, A, o, customized=False)], 2)
    )
    deck[0].update(customized=True, customize={o["id"]: 3})
    second = dec.decide("SPECIAL_GUIDANCE", st([_card(7, A, o, customized=False)], 1))
    dec.retry_customize(A, {"done": 1, "done_items": [[0, 1]]})
    deck[1].update(customized=True, customize={o["id"]: 1})
    third = dec.decide("SPECIAL_GUIDANCE", st([_card(7, A, o, customized=True)], 0))
    ev = lambda d: events_from_step(sg.PAGE, {"kind": "CustomizeCard", "args": d.action.args}, True, {}, {"deck": deck}, seq=1)  # noqa: E731  # fmt: skip
    assert third.action.args["resume"] and [ev(d)[0].args["deck_index"] for d in (first, second, third)] == [0, 1, 1]
    core, g = _scroll_core(monkeypatch, ["c0"])
    events = []
    g.last, g.emit = None, events.append
    core._guidance_pending = {"cz": {"spent": 0, "uncertain": [0, 70]}, "p": 400, "args": second.action.args}
    core._settle_after_popup(330)
    assert events[0].args["deck_index"] == 1


def test_resume_with_two_badged_twins_stops(monkeypatch):
    """两张同名卡都带徽章，分不清做了一半的是哪张：剩下的不做。"""
    monkeypatch.setattr(gp, "card_room", lambda cid, up: 3)
    cards = [_card(0, A, _opt(0, [40, 40, 70])), _card(1, A, _opt(0, [40, 40, 70]))]
    dec, _ = _dec(monkeypatch, _plan((0, (0, 2))))
    dec.decide("SPECIAL_GUIDANCE", _state(cards))
    dec.retry_customize(A, {"done": 1, "done_items": [[0, 1]]})
    now = [{**c, "customized": True} for c in cards]
    assert dec.decide("SPECIAL_GUIDANCE", _state(now, 360, 1)).action.kind is ActionKind.CUSTOMIZE_END


def test_ledger_books_each_twin_on_its_own_card():
    """牌组里两张同名卡：没徽章的记到还没定制过的那张，带徽章的记到定制过的那张，先认强化一样的。"""
    x = lambda **k: {"card_id": A, "upgrade": 1, **k}  # noqa: E731
    deck = [{"card_id": "Z", "upgrade": 1}, x(), x()]
    assert gp.deck_index(_card(100, A, customized=False), deck) == 1
    deck[1].update(customized=True, customize={"a": 1})
    assert gp.deck_index(_card(100, A, customized=False), deck) == 2
    assert gp.deck_index(_card(0, A, customized=True), deck) == 1
    assert gp.deck_index({**_card(0, A, customized=False), "upgrade": 2}, [x(), x(upgrade=2)]) == 1
    assert gp.deck_index(_card(0, A), [x()]) is None  # 只有一张：记账时按卡 ID 找


# ---- 换卡 / 删卡的记账：同名卡要去掉对的那张，不然特別指導按牌组张数认不出两张同名卡
def _x(up=1, **k):
    return {"card_id": "X", "upgrade": up, **k}


def _booked_after(kind, deck, **args):
    st = GameState(page_fields={}, produce={"deck": [dict(c) for c in deck]})
    ev = Event(seq=1, kind=kind, origin="action", args=args, basis="observe_only", ref={})
    return apply_event(st, ev)[0]


def _take_out(kind, deck, up):
    """换走 / 删掉一张强化为 up 的 X → 牌组里剩下的 X。"""
    args = {"remove_card_id": "X", "remove_upgrade": up, "card_id": "N", "upgrade": 0} if kind == "CARD_CHANGE" else {"card_id": "X", "upgrade": up}  # fmt: skip
    return [c for c in _booked_after(kind, deck, **args).produce["deck"] if c["card_id"] == "X"]


@pytest.mark.parametrize("kind", ["CARD_CHANGE", "CARD_DELETE"])
def test_the_copy_with_the_same_upgrade_leaves_the_ledger(kind):
    done = {"customized": True, "customize": {"a": 2}}
    assert _take_out(kind, [_x(), _x(), _x(0)], 0) == [_x(), _x()]
    assert _take_out(kind, [_x(0), _x(0), _x()], 1) == [_x(0), _x(0)]
    # 定制过的不会被换走 / 删掉：同强化的几张里去掉没定制的，定制记录留着
    assert _take_out(kind, [_x(**done), _x()], 1) == [_x(**done)]
    assert _take_out(kind, [_x(customized=True), _x()], 1) == [_x(customized=True)]
    assert _take_out(kind, [_x(**done), _x(0)], 1) == [_x(0)]  # 强化一致的只有定制过的
    # 账本里没有这个强化（记错了）：去掉没定制的；事件没给强化：去掉强化最低的（和执行侧一样）
    assert _take_out(kind, [_x(0, **done), _x(0)], 1) == [_x(0, **done)]
    assert _take_out(kind, [_x(), _x(0)], None) == [_x()]
    assert _take_out(kind, [_x(), _x(0)], "?") == [_x()]  # 插件给的强化不是数字：当成没给，不报错


def test_change_with_unread_incoming_card_asks_for_a_deck_review():
    """换入的卡没认出：账本少一张，要标成待核对；读过牌组就清掉。认出来的、没有牌组的不标。"""
    out = {"remove_card_id": "X", "remove_upgrade": 0}
    st = _booked_after("CARD_CHANGE", [_x(0), _x()], **out)
    assert st.produce["deck"] == [_x()] and st.pending_review == ["produce.deck"]
    review = Event(
        seq=2, kind="DECK_REVIEW", origin="review", args={"deck": [_x(), _x(0)]}, basis="observe_only", ref={}
    )
    assert apply_event(st, review)[0].pending_review == []
    assert _booked_after("CARD_CHANGE", [_x(0)], **out, card_id="N", upgrade=0).pending_review == []
    no_deck = GameState(page_fields={}, produce={})
    ev = Event(seq=1, kind="CARD_CHANGE", origin="action", args=out, basis="observe_only", ref={})
    assert apply_event(no_deck, ev)[0].pending_review == []


@pytest.mark.parametrize("kind", ["CARD_CHANGE", "CARD_DELETE"])
def test_both_twins_still_offered_after_a_third_copy_left(monkeypatch, kind):
    """牌组有两张 X+ 和一张 X，换走 / 删掉没强化的那张：之后的特別指導两张 X+ 都列得出、点得到。"""
    cards = _cards_1225()
    deck = [{"card_id": c["id"], "upgrade": 1} for c in cards]
    gone = {"remove_card_id": "X", "remove_upgrade": 0, "card_id": "d9", "upgrade": 1} if kind == "CARD_CHANGE" else {"card_id": "X", "upgrade": 0}  # fmt: skip
    after = _booked_after(kind, [*deck, _x(0)], **gone).produce["deck"]
    did, offered, _ = _twin_run(monkeypatch, _Real(cards), _plan((8, (0, 3))), deck=after)
    assert len(offered) == 10 and did == [(8, 3)]


@pytest.mark.parametrize("kind", ["CARD_CHANGE", "CARD_DELETE"])
def test_ledger_that_does_not_match_asks_for_a_deck_review(kind):
    """账本里没有这个强化、或对得上的只剩定制过的（qualifymao2-20261121-182816 seq 235）：照样去掉一张，同时标成待核对。"""

    def pending(deck, up):
        args = {"remove_card_id": "X", "remove_upgrade": up, "card_id": "N", "upgrade": 0} if kind == "CARD_CHANGE" else {"card_id": "X", "upgrade": up}  # fmt: skip
        st = _booked_after(kind, deck, **args)
        assert len([c for c in st.produce["deck"] if c["card_id"] == "X"]) == len(deck) - 1
        return st.pending_review

    assert pending([_x(0)], 1) == ["produce.deck"]
    assert pending([_x(0), _x(0, customized=True)], 1) == ["produce.deck"]
    assert pending([_x(customized=True, customize={"a": 2}), _x(0)], 1) == ["produce.deck"]
    # 对得上的、事件没给强化的：不多读牌组
    assert pending([_x(), _x(0)], 1) == [] and pending([_x(customized=True), _x()], 1) == []
    assert pending([_x(), _x(0)], None) == []
