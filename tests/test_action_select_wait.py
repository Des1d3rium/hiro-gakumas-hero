"""第十九局本战第 1 天：Da 2296 读成 3296 被不变量拦下 → 决策器缺属性抛异常 → Wait → choice None → 交给 KAA，
KAA 按 v0 规则自己进了 Vi 授業。Wait 时要重读再决策；仍是 Wait 就停下，不交给 KAA。"""

from types import SimpleNamespace as NS

import hiro.produce.hif as hif
from hiro.contracts import Action, ActionKind, Decision, GameState
from hiro.produce.hif import HifCore, UnhandledPage

import pytest

WAIT = Decision(Action.ui(ActionKind.WAIT, why="决策器异常"), "ACTION_SELECT 没有可用的兜底模板", "fallback", 0.1)


def _st(monkeypatch, decisions):
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: None))
    monkeypatch.setattr("hiro.vision.ocr.ocr_health", lambda: None)  # Wait 停机前的 OCR 自检（G1-F7）：单测不跑真 OCR
    st = HifCore.__new__(HifCore)
    st.s = NS(state=GameState(), img=None, observe_complete=lambda *a, **k: NS(fields={}), observe=lambda **k: NS(fields={}),
              record=lambda *a, **k: None, recover=lambda *a: None, note=lambda *a: None)  # fmt: skip
    it = iter(decisions)
    calls = []
    st.deciders = NS(decide=lambda page, state, **kw: (calls.append(page), next(it))[1])
    st._maybe_review_deck = lambda: None
    st.rec = NS(log=lambda *a, **k: None)
    committed = []
    from hiro.vision.action_buttons import ActionButton
    from hiro.vision.ocr import Box

    btn = ActionButton("class", "Da", None, Box(0, 0, 2, 4), "InProduce.ButtonIconStudyDanceHif")
    monkeypatch.setattr("hiro.vision.action_buttons.available_actions", lambda img: [btn])
    monkeypatch.setattr("hiro.produce.action_select.action_commit", lambda b: committed.append(b.label))
    st._act = lambda commit, act, **kw: commit()
    return st, None, calls, committed


def test_wait_then_real_decision_after_reread(monkeypatch):
    real = Decision(Action.produce_next("class", attr="Da"), "Da 授業", "rule", 0.9)
    st, ctx, calls, committed = _st(monkeypatch, [WAIT, real])
    st.on_action_select(ctx)
    assert len(calls) == 2 and committed == ["class/Da"]


def test_wait_persists_stops_not_kaa(monkeypatch):
    st, ctx, calls, committed = _st(monkeypatch, [WAIT] * 10)
    with pytest.raises(UnhandledPage):
        st.on_action_select(ctx)
    assert committed == [] and len(calls) == 1 + HifCore.ACTION_WAIT_RETRIES


def _no_buttons(monkeypatch, st):
    monkeypatch.setattr("hiro.vision.action_buttons.available_actions", lambda img: [])
    recovers = []
    st.s.recover = lambda *a: recovers.append(a)
    return recovers


def test_no_buttons_returns_to_loop_not_stop(monkeypatch):
    """N201，12-03 Windows 第 23 张：中间考试后「試験クリア」演出被判成选行动页（審査基準 + P手帳），没有一个行动按钮，
    重读 3 次仍 Wait 就停机了；游戏过一会儿自己走到了 Pアイテム 选择框。画面上没有行动按钮时回主循环重判，不停机。"""
    st, ctx, _calls, committed = _st(monkeypatch, [WAIT] * 10)
    recovers = _no_buttons(monkeypatch, st)
    from hiro.runtime.loop import STAY

    assert st.on_action_select(ctx) is STAY  # 不抛 UnhandledPage；没做事，不算「有操作」
    assert committed == [] and recovers and recovers[-1][0] == "page_misjudged"


def test_no_buttons_too_long_still_stops(monkeypatch):
    """一直认成「没有行动按钮的选行动页」超过 NO_ACTION_PAGE_MAX_S：照旧停机，不无限转圈。"""
    clock = [1000.0]
    monkeypatch.setattr(hif, "active_clock", lambda: clock[0])
    st, ctx, _calls, _committed = _st(monkeypatch, [WAIT] * 20)
    _no_buttons(monkeypatch, st)
    st.on_action_select(ctx)
    clock[0] += HifCore.NO_ACTION_PAGE_MAX_S + 1
    with pytest.raises(UnhandledPage):
        st.on_action_select(ctx)


def test_real_action_resets_no_button_timer(monkeypatch):
    """中途真的选成了一次行动：计时清零，之后再遇到演出不会因为旧的计时直接停。"""
    clock = [1000.0]
    monkeypatch.setattr(hif, "active_clock", lambda: clock[0])
    real = Decision(Action.produce_next("class", attr="Da"), "Da 授業", "rule", 0.9)
    st, ctx, _calls, committed = _st(monkeypatch, [WAIT] * 4 + [real] + [WAIT] * 4)
    from hiro.vision.action_buttons import ActionButton
    from hiro.vision.ocr import Box

    btn = ActionButton("class", "Da", None, Box(0, 0, 2, 4), "InProduce.ButtonIconStudyDanceHif")
    shown = [[]]
    monkeypatch.setattr("hiro.vision.action_buttons.available_actions", lambda img: shown[0])
    st.on_action_select(ctx)  # 没按钮：回主循环，开始计时
    shown[0] = [btn]
    clock[0] += 30
    st.on_action_select(ctx)  # 真选了 Da 授業
    assert committed == ["class/Da"]
    shown[0] = []
    clock[0] += HifCore.NO_ACTION_PAGE_MAX_S - 10  # 距第一次已超过上限，但中间选过行动
    st.on_action_select(ctx)  # 不抛


def test_no_buttons_but_fields_complete_still_stops(monkeypatch):
    """没有行动按钮、但体力 / P 点 / 属性都读到了：像真的选行动页、只是按钮没认出来，照旧停机等补逻辑（N201）。"""
    st, ctx, _calls, committed = _st(monkeypatch, [WAIT] * 10)
    _no_buttons(monkeypatch, st)
    full = NS(fields={"stamina": 23, "produce_point": 388, "params": [513, 300, 200]})
    st.s.observe_complete = lambda *a, **k: full
    with pytest.raises(UnhandledPage):
        st.on_action_select(ctx)
    assert committed == []


def test_other_page_resets_no_button_timer(monkeypatch):
    """#352 review：演出之后主循环处理了别的页面（Pアイテム 选择等）再遇到下一段演出，计时重新算，不沿用上一段的起点。"""
    from hiro.produce.handlers import make_handlers

    clock = [1000.0]
    monkeypatch.setattr(hif, "active_clock", lambda: clock[0])
    st, ctx, _calls, _committed = _st(monkeypatch, [WAIT] * 20)
    _no_buttons(monkeypatch, st)
    st.on_select_pitem = lambda ctx, **kw: None
    handlers = make_handlers(st)
    st.on_action_select(ctx)  # 第一段演出：开始计时
    clock[0] += 30
    handlers["SELECT_PITEM"](None, None, None)  # 处理了别的页面：清零
    clock[0] += HifCore.NO_ACTION_PAGE_MAX_S
    st.on_action_select(ctx)  # 距第一段已超过上限，但中间离开过：不抛
    handlers["ACTION_SELECT"](None, None, None)  # 选行动页本身不清零（同一段演出连续判成选行动页）
    clock[0] += HifCore.NO_ACTION_PAGE_MAX_S + 1
    with pytest.raises(UnhandledPage):
        st.on_action_select(ctx)
