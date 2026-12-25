"""特別指導一次问出整份方案：能选的全给 LLM、方案超出的部分去掉、同一张卡在一个菜单里做几项、没做完的接着做、滑动读全卡。"""

import json
from types import SimpleNamespace as NS

from hiro.brain import guidance_plan as gp
from hiro.brain.deciders import ProduceDeciders
from hiro.brain.llm import MockLLM
from hiro.brain.state import CAMPUS_HIRO
from hiro.contracts import Action, ActionKind, ExecutionResult, GameState
from hiro.loop.events import events_from_step, executed_action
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

    def __init__(self, lost=()):
        self.page, self.toast, self.sel, self.t = "grid", False, None, 0.0
        self.spent, self.taps, self.lost = [], 0, set(lost)

    def ocr(self, img):
        if self.page == "grid":
            return [_box("カスタマイズ可能スキルカードあと2枚", 100, 1010, 500, 1040)]
        out = [_box("カスタマイズメニュー", 200, 740, 520, 770), _box("一覧に戻る", 140, 1066, 290, 1100), _box("実行する", 450, 1066, 545, 1100)]  # fmt: skip
        for i, x in enumerate(sg.MENU_COLS):
            out.append(_box(f"項目{'あいう'[i]}", x - 40, 821, x + 40, 849))
            if i in self.spent:
                out.append(_box("カスタマイズ上限", x - 60, 900, x + 60, 916))
        return [*out, _box("カードをカスタマイズしました", 120, 976, 600, 1000)] if self.toast else out

    def click(self, x, y):
        if (x, y) == sg.CUSTOMIZE_TAP:
            self.page = "menu"
        elif (x, y) == sg.EXEC_TAP and self.sel is not None:
            self.spent.append(self.sel)
            self.toast = True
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

    def scroll(self, region, down, swipe):
        self.top = max(0, min(len(self.rows) - 2, self.top + (1 if down else -1)))


def _scroll_core(monkeypatch, ids):
    from hiro.produce import card_ops

    g = _Grid(ids)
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
