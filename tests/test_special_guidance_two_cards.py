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


class _Screen:
    """没有确认框的特別指導假画面。acquire=True：点掉提示后弹获得演出（不在定制页）。menu_opens / name 和 customize 的 lit 控制前几步失败。"""

    def __init__(self, *, acquire=False, menu_opens=True, name="カード"):
        self.page, self.toast, self.level, self.t = "grid", False, 0, 0.0
        self.acquire, self.menu_opens, self.name = acquire, menu_opens, name

    def ocr(self, img):
        if self.page == "grid":
            return [_box("カスタマイズ可能スキルカードあと2枚", 100, 1010, 500, 1040)]
        if self.page == "acquire":
            return [_box("獲得", 300, 600, 400, 640)]
        out = [_box("カスタマイズメニュー", 200, 740, 520, 770), _box("一覧に戻る", 140, 1066, 290, 1100),
               _box("実行する", 450, 1066, 545, 1100), _box(self.name, 200, 180, 400, 210)]  # fmt: skip
        return [*out, _box("カードをカスタマイズしました", 120, 1010, 600, 1040)] if self.toast else out

    def click(self, x, y):
        if (x, y) == sg.CUSTOMIZE_TAP and self.menu_opens:
            self.page = "menu"
        elif (x, y) == sg.EXEC_TAP:
            self.toast, self.level = True, self.level + 1
        elif (x, y) == sg.TOAST_TAP and self.toast:
            self.toast = False
            if self.acquire:
                self.page = "acquire"
        elif (x, y) == sg.BACK_TAP and self.page == "menu" and not self.toast:
            self.page = "grid"

    def customize(self, monkeypatch, *, lit=True, levels=1, **kw):
        def sleep(s):
            self.t += s

        monkeypatch.setattr(sg, "orange_lit", lambda *a: lit)
        r = sg.customize(0, 0, levels=levels, shoot=lambda: np.zeros((1280, 720, 3), np.uint8), click=self.click,
                         clock=lambda: self.t, sleep=sleep, ocr=self.ocr, calib=False, **kw)  # fmt: skip
        cz = r.action.args["customize"]
        return r, cz.get("done"), cz.get("on_grid")


def test_customize_two_levels_without_confirm_dialog(monkeypatch):
    """整套 customize：没有确认框的画面上 2 级都做完，结果带实际级数，回到选卡页。"""
    sc = _Screen()
    r, done, on_grid = sc.customize(monkeypatch, levels=2)
    assert r.ok and sc.level == 2 and sc.page == "grid" and (done, on_grid) == (2, True)


def test_level_counts_once_toast_seen_even_if_acquire_pops_up(monkeypatch):
    """看到完成提示这一级就生效了：点掉后弹获得演出、回不到菜单，也要记成做了 1 级。"""
    r, done, on_grid = _Screen(acquire=True).customize(monkeypatch, levels=2)
    assert not r.ok and (done, on_grid) == (1, False)


def test_card_not_started_but_on_grid_is_reported(monkeypatch):
    """这张卡没开始做（按钮没亮 / 没进菜单 / 菜单卡名不对），画面仍在或已退回选卡页：报 on_grid，外层接着做别的卡。"""
    for sc, kw in (
        (_Screen(), {"lit": False}),
        (_Screen(menu_opens=False), {}),
        (_Screen(), {"card_name": "べつのカード"}),
    ):
        r, done, on_grid = sc.customize(monkeypatch, **kw)
        assert not r.ok and (done, on_grid, sc.page) == (0, True, "grid"), kw


def _left_run(monkeypatch, reads, results, mode=None, entered=True):
    """reads：每次观测读到的「あと N枚」（用完就一直是最后一个）。返回每次决策看到的 cards_left。"""
    seen, calls = [], []
    core = _core(monkeypatch, results, calls)
    reads = list(reads)
    core.s.state.produce = {"mode": mode}
    core.s.observe = lambda **k: NS(fields={"cards_left": reads.pop(0) if len(reads) > 1 else reads[0]})
    core.s.state.page_fields["cards_left"] = 9  # 上一帧的旧值：不能拿来用
    decide = core.deciders.decide

    def spy(page, st):
        seen.append(st.page_fields["cards_left"])
        return decide(page, st)

    core.deciders.decide = spy
    core._special_guidance(None, entered=entered)
    return seen


def test_cards_left_not_taken_from_stale_frame(monkeypatch):
    ok = lambda: _res(True, done=1, on_grid=True)  # noqa: E731
    assert _left_run(monkeypatch, [None, 2, 1], [ok()]) == [2, 1]  # 第一帧没读到：再看一帧
    assert _left_run(monkeypatch, [1, None], [ok()]) == [1, 0]  # 做完那帧没读到：按做成的张数减
    assert _left_run(monkeypatch, [2, 2], [ok()]) == [2, 1]  # 做完还读到旧数字：同上
    assert _left_run(monkeypatch, [2, None], [_res(False, done=0, on_grid=True)]) == [2, 2]  # 没做成不减
    assert _left_run(monkeypatch, [None], []) == [None]  # 中途重进、一直没读到：不知道


@pytest.mark.master
def test_cards_left_falls_back_to_mode_limit(monkeypatch):
    """新进特別指導一直读不到「あと N枚」：按主数据里这个模式一次能定制几张算（N.I.A PRO 1、MASTER 2、H.I.F 2）。"""
    ok = lambda: _res(True, done=1, on_grid=True)  # noqa: E731
    assert _left_run(monkeypatch, [None], [ok()], "produce-005", entered=False) == [2, 1]
    assert _left_run(monkeypatch, [None], [ok()], "produce-007", entered=False) == [2, 1]
    assert _left_run(monkeypatch, [None], [ok()], "produce-004", entered=False) == [1, 0]


def test_session_records_partial_customize_in_deck(tmp_path):
    """Session.record 接线：只做成 1 级（报失败）也写进牌组，级数是实际做成的。"""
    from hiro.contracts import GameState, TraceWriter
    from hiro.loop.session import Session

    s = Session(TraceWriter(root=tmp_path, name="sg"), shoot=lambda: None, classify=lambda: (sg.PAGE, "produce"),
                extract=lambda s, i: ({}, 0.0), sleep=lambda s: None)  # fmt: skip
    s.state = GameState(produce={"deck": [{"card_id": "x", "upgrade": 0}, {"card_id": ARGS["card_id"], "upgrade": 1}]})
    o = s.observe(scene=sg.PAGE, area="produce", img=None, fields={}, ready=True, save_frame=False)
    d = Decision(Action(ActionKind.CUSTOMIZE_CARD, dict(ARGS)), "定制", "rule", 0.8)
    s.record(o, decision=d, execution=_res(False, done=1, on_grid=True))
    assert s.state.produce["deck"][1].get("customize") == {"cz": 1}
