"""相談 / 轮间的「強化」要记进牌组账本（12-28 选拔 18a1 13:46：相談花 100P 强化 軌道修正 后账本仍是两张 +0，选拔 2 整场用旧牌组）。"""

from hiro.contracts import Event, GameState
from hiro.loop.events import apply_event, events_from_step

import pytest

KIDOU = "p_card-01-act-1_068"  # 軌道修正
OTHER = "p_card-01-act-0_027"

STEPS = [
    ("CONSULT", {"kind": "ShopUpgradeCard", "args": {"card_index": 1, "card_id": KIDOU, "upgrade": 0}}),
    ("CONSULT", {"kind": "ShopBuy", "args": {"service": "upgrade", "card_id": KIDOU}}),
    ("HIF_ROUND_INTERVAL", {"kind": "IntervalUpgradeCard", "args": {"card_id": KIDOU}}),
]
FIELDS = {
    "services": {"upgrade": {"price": 100, "available": True}},
    "interval": {"upgrade": {"price": 50, "available": True, "left": 1}},
}


def _state(*copies, **produce):
    deck = [{"card_id": OTHER, "upgrade": 0, "customized": False}, *copies]
    return GameState(produce={"deck": deck, **produce})


def _plain(**kw):
    return {"card_id": KIDOU, "upgrade": 0, "customized": False, **kw}


def _run(state, page, action, ok=True):
    events = events_from_step(page, action, ok, FIELDS, state.produce, seq=1260)
    for e in events:
        state, _ = apply_event(state, e)
    return state, events


def _ups(state):
    return [c["upgrade"] for c in state.produce["deck"] if c["card_id"] == KIDOU]


@pytest.mark.parametrize(("page", "action"), STEPS)
def test_upgrade_updates_one_copy(page, action):
    s, events = _run(_state(_plain(), _plain()), page, action)
    assert [(e.kind, e.args["card_id"]) for e in events] == [("CARD_UPGRADE", KIDOU)]
    assert events[0].args["source"] == ("consult" if page == "CONSULT" else "interval")
    assert events[0].args["price"] == (100 if page == "CONSULT" else 50)
    assert _ups(s) == [1, 0]
    assert s.produce["deck"][0] == {"card_id": OTHER, "upgrade": 0, "customized": False}
    assert s.pending_review == []  # 两张一样：哪张变都一样，不用重读牌组


@pytest.mark.parametrize(("page", "action"), STEPS)
def test_failed_upgrade_records_nothing(page, action):
    s, events = _run(_state(_plain()), page, action, ok=False)
    assert events == [] and _ups(s) == [0]


@pytest.mark.parametrize("page", ["CONSULT", "HIF_ROUND_INTERVAL"])
def test_unknown_card_marks_deck_for_review(page):
    """只给了位置、不知道强化的是哪张：不按账本顺序猜（选卡页的排列和账本不一定一样），标成待核对。"""
    kind = "ShopUpgradeCard" if page == "CONSULT" else "IntervalUpgradeCard"
    s, _ = _run(_state(_plain()), page, {"kind": kind, "args": {"card_index": 1}})
    assert _ups(s) == [0] and s.pending_review == ["produce.deck"]


def test_ledger_without_plain_copy_marks_review():
    s, _ = _run(_state(_plain(upgrade=1)), *STEPS[0])
    assert _ups(s) == [1] and s.pending_review == ["produce.deck"]


def test_twins_with_different_customize_mark_review():
    """两张 +0 一张定制过一张没有：按没定制的记（和选卡页认同名卡的先后一致），但说不准，标成待核对。"""
    made = _plain(customized=True, customize={"x": 1})
    s, _ = _run(_state(made, _plain()), *STEPS[0])
    assert _ups(s) == [0, 1] and s.pending_review == ["produce.deck"]


def test_observed_popup_and_action_count_once():
    """「〜を強化しました」弹窗也认出来时，两边是同一次强化，只记一次。"""
    from hiro.loop.events import find_pair

    seen = Event(seq=1261, kind="CARD_UPGRADE", origin="observed", args={"card_id": KIDOU, "upgrade": 1})
    _, events = _run(_state(_plain(), _plain()), *STEPS[0])
    assert find_pair(events[0], [seen]) is seen


def test_interval_rule_names_the_card(monkeypatch):
    """轮间兜底规则写明强化哪张卡：只给下标时执行层按格子点、账本记不上，而下一次读牌组要等 R2 打完。"""
    from types import SimpleNamespace as NS

    from hiro.brain.deciders import ProduceDeciders
    from hiro.brain.state import CAMPUS_HIRO

    dec = ProduceDeciders(CAMPUS_HIRO, None)
    monkeypatch.setattr(dec, "_upgrade_pick", lambda state, ps: (1, "軌道修正"))
    deck = [NS(card_id=OTHER, upgrade=0, customized=False), NS(card_id=KIDOU, upgrade=0, customized=False)]
    ps = NS(
        produce_point=400,
        stamina=30,
        max_stamina=30,
        deck=deck,
        drinks=[],
        drink_capacity=4,
        mode="produce-008",
        step=9,
    )
    items = {"cards": [], "drinks": [], "recover": {}, "upgrade": {"price": 50, "available": True}}
    d = dec._interval_rule(_state(_plain()), ps, {"drinks"}, items)
    assert d.action.args == {"card_index": 1, "card_id": KIDOU}, d.reason
    # 强化没成（选卡框里找不到这张，已取消）：这次轮间不再给，照常结束；同一动作连续 3 次没效果会整局停机
    assert dec._interval_rule(_state(_plain()), ps, {"drinks"}, items).action.kind.value == "IntervalEnd"
    ps.step = 10  # 换了一次轮间：可以再强化
    assert dec._interval_rule(_state(_plain()), ps, {"drinks"}, items).action == d.action
    state, _ = _run(_state(_plain()), "HIF_ROUND_INTERVAL", d.action.to_dict())
    assert _ups(state) == [1] and "produce.deck" not in state.pending_review
