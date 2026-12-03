"""N192（12-03 Mac 第 42 张【学園生活】十王星南 初 MASTER，13:13）：活動支給的饮料三选一决定「不拿」，点「受け取らない」后弹
「報酬スキップ」确认框；确认决策读的 overflow_skip 还是 40 秒前另一次饮料溢出（PDRINK_MAX）留下的「丢旧收新」，于是点了キャンセル。
SELECT_DRINK 的决策也要更新 overflow_skip：不拿 → 确认跳过；拿 → 不跳过。"""

from hiro.brain.deciders import ProduceDeciders, action_key
from hiro.brain.state import CAMPUS_HIRO
from hiro.contracts import Action, ActionKind, Decision, GameState


def _deciders(monkeypatch, select_decision):
    d = ProduceDeciders(CAMPUS_HIRO, None)
    monkeypatch.setattr(d, "select_drink", lambda state, **kw: select_decision)
    d.overflow_skip = False  # 之前一次 PDRINK_MAX 决定了丢旧收新，没有确认框来消费
    return d


def test_select_drink_skip_then_confirm_yes(monkeypatch):
    skip = Decision(Action(ActionKind.EXCLUDE_CARD, {"pick_index": 0}), "不拿", "rule", 0.9, decider="select_drink")
    d = _deciders(monkeypatch, skip)
    d.decide("SELECT_DRINK", GameState(page_fields={"candidates": []}))
    assert action_key(d.decide("PDRINK_MAX_CONFIRM", GameState()).action) == "dialog:reward_skip:yes"


def test_select_drink_take_then_confirm_no(monkeypatch):
    take = Decision(Action.activate_effect(1), "拿第 2 瓶", "rule", 0.9, decider="select_drink")
    d = _deciders(monkeypatch, take)
    d.overflow_skip = True
    d.decide("SELECT_DRINK", GameState(page_fields={"candidates": []}))
    assert action_key(d.decide("PDRINK_MAX_CONFIRM", GameState()).action) == "dialog:reward_skip:no"


def test_select_drink_reentry_under_confirm_hands_off(monkeypatch):
    """点过「受け取らない」后确认框盖上来、背景又判成选饮料页：交给确认处理，不重新决策、不抛异常。"""
    from types import SimpleNamespace as NS

    import hiro.produce.hif as hif

    strat = hif.HifCore.__new__(hif.HifCore)
    strat._skip_incoming_drink = True
    confirms = []
    strat.on_pdrink_max_confirm = lambda ctx: confirms.append(1)
    monkeypatch.setattr(strat, "_drink_full_skip", lambda: False, raising=False)
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: None))
    monkeypatch.setattr(hif, "_confirm_on_top", lambda img: True)
    strat.on_select_drink(None)
    assert confirms == [1]


def test_skip_commit_without_dont_claim_returns_false(monkeypatch):
    from types import SimpleNamespace as NS

    from hiro.produce import card_ops

    monkeypatch.setattr(card_ops, "device", NS(screenshot=lambda: None, click=lambda *a: None))
    monkeypatch.setattr("hiro.vision.ui_templates.tpl", lambda name: NS(find=lambda img: None))
    assert card_ops.drink_select_commit(None, sleep=lambda s: None) is False
