"""特別指導一次能定制 2 张：第一张没做满也接着做第二张；新进特別指導才清「做过 / 问过」标记，中途重进不清；只做成一部分按实际级数记账。"""

from types import SimpleNamespace as NS

from hiro.contracts import Action, ActionKind, Decision, ExecutionResult
from hiro.loop.events import events_from_step, executed_action
from hiro.produce import hif
from hiro.produce import special_guidance as sg

import numpy as np
import pytest


def _res(ok, *, done=None, on_grid=None, page_after=sg.PAGE):
    cz = {"card_index": 0, "item_index": 0, "levels": 2}
    if done is not None:
        cz.update(done=done, on_grid=on_grid)
    return ExecutionResult(action=Action(ActionKind.CONTINUE, {"customize": cz}), ok=ok, page_after=page_after)


def _core(monkeypatch, results, calls, enter_ok=True):
    monkeypatch.setattr(sg, "enter", lambda pf: calls.append("enter") or NS(ok=enter_ok, error=None))
    monkeypatch.setattr(sg, "customize", lambda ci, ii, levels=1, cards=None: calls.append(ci) or results.pop(0))
    monkeypatch.setattr(sg, "leave", lambda: calls.append("leave") or NS(ok=True))
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    end = Decision(Action(ActionKind.CUSTOMIZE_END, {}), "结束", "rule", 0.8)
    decisions = [
        Decision(Action(ActionKind.CUSTOMIZE_CARD, {"card_index": i, "item_index": 0}), "定制", "rule", 0.8)
        for i in range(len(results))
    ]
    core = hif.HifCore.__new__(hif.HifCore)
    core.s = NS(state=NS(page_fields={"cards": [{"index": 0}, {"index": 1}]}), observe=lambda **k: NS(fields={}),
                left_page=lambda *a: None, record=lambda *a, **k: None, recover=lambda *a: None, note=lambda *a: None)  # fmt: skip
    core.deciders = NS(
        decide=lambda page, st: decisions.pop(0) if decisions else end,
        begin_special_guidance=lambda: calls.append("begin"),
    )
    return core


def test_partial_first_card_still_does_second(monkeypatch):
    calls = []
    core = _core(monkeypatch, [_res(False, done=1, on_grid=True), _res(True, done=2, on_grid=True)], calls)
    assert core._special_guidance(None) is True
    assert calls == ["begin", "enter", 0, 1, "leave"]


@pytest.mark.parametrize("res", [_res(False, done=1, on_grid=False), _res(False)])
def test_not_back_on_grid_or_not_started_leaves(monkeypatch, res):
    calls = []
    core = _core(monkeypatch, [res, _res(True)], calls)
    core._special_guidance(None)
    assert calls == ["begin", "enter", 0, "leave"]


def test_reentry_keeps_flags(monkeypatch):
    """定制中途弹获得演出、点过后从 on_special_guidance 重进：还是同一次特別指導，不能清「做过」标记。"""
    calls = []
    core = _core(monkeypatch, [_res(True, done=1, on_grid=True)], calls)
    core.on_special_guidance(None)
    assert calls == [0, "leave"]


def test_flags_cleared_even_if_enter_reports_failure(monkeypatch):
    """enter 报没进去、其实已经进了（会从 on_special_guidance 接着做）：标记也已经清过。"""
    calls = []
    core = _core(monkeypatch, [], calls, enter_ok=False)
    assert core._special_guidance(None) is False
    assert calls == ["begin", "enter"]


ARGS = {"card_index": 1, "card_id": "p_card-02-act-1_037", "customize_id": "cz", "item_index": 0, "levels": 2}


@pytest.mark.parametrize(
    ("res", "levels"),
    [(_res(True, done=2, on_grid=True), 2), (_res(False, done=1, on_grid=True), 1), (_res(False, done=0, on_grid=True), None), (_res(False), None)],
)  # fmt: skip
def test_ledger_records_levels_actually_done(res, levels):
    decided = Action(ActionKind.CUSTOMIZE_CARD, dict(ARGS))
    action, ok = executed_action(decided, res)
    ev = events_from_step(sg.PAGE, action, ok, {}, None, seq=1)
    assert [e.args["levels"] for e in ev] == ([] if levels is None else [levels])
    assert decided.args == ARGS  # 决策本身不改


def test_prediction_points_at_the_card_not_the_grid_index():
    """card_index 是选卡页的格子序号，不是牌组序号：预测「已定制」要落在同一张卡上。"""
    from hiro.state.events import _card_customize

    prod = {"deck": [{"card_id": "x"}, {"card_id": "y"}, {"card_id": ARGS["card_id"]}]}
    preds = _card_customize(prod, {"card_id": ARGS["card_id"], "deck_index": 1}, 1)
    assert [f for p in preds for f in p.fields] == ["produce.deck.2.customized"]


def _box(text, x1, y1, x2, y2):
    return (text, 1.0, (x1, y1, x2, y2))


def test_customize_two_levels_without_confirm_dialog(monkeypatch):
    """整套 customize：没有确认框的画面上 2 级都做完，结果带实际级数，回到选卡页。"""
    st = {"page": "grid", "toast": False, "level": 0}
    grid = [_box("カスタマイズ可能スキルカードあと2枚", 100, 1010, 500, 1040)]
    menu = [_box("カスタマイズメニュー", 200, 740, 520, 770), _box("一覧に戻る", 140, 1066, 290, 1100), _box("実行する", 450, 1066, 545, 1100)]  # fmt: skip
    toast = _box("カードをカスタマイズしました", 120, 1010, 600, 1040)

    def ocr(img):
        if st["page"] == "grid":
            return grid
        return [*menu, toast] if st["toast"] else menu

    def click(x, y):
        if (x, y) == sg.CUSTOMIZE_TAP:
            st["page"] = "menu"
        elif (x, y) == sg.EXEC_TAP:
            st.update(toast=True, level=st["level"] + 1)
        elif (x, y) == sg.TOAST_TAP:
            st["toast"] = False
        elif (x, y) == sg.BACK_TAP and not st["toast"]:
            st["page"] = "grid"

    t = [0.0]
    monkeypatch.setattr(sg, "orange_lit", lambda *a: True)
    r = sg.customize(0, 0, levels=2, shoot=lambda: np.zeros((1280, 720, 3), np.uint8), click=click, clock=lambda: t[0],
                     sleep=lambda s: t.__setitem__(0, t[0] + s), ocr=ocr, calib=False)  # fmt: skip
    assert r.ok and st["level"] == 2 and st["page"] == "grid"
    assert (r.action.args["customize"]["done"], r.action.args["customize"]["on_grid"]) == (2, True)
