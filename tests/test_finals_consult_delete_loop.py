"""12-04 千奈 H.I.F 本战（job 20261204-121857-c04b）：相談规则选删 積み重ね+（回忆带来的定制卡），删卡框读到定制、不删、取消；
回到相談又选同一个删卡，3 次后被重复保护停机。① 牌组一览读到的「定制」要记进账；② 同一次相談删卡没做成就不再选删卡。"""

from hiro.contracts import Event, GameState
from hiro.loop.events import _apply_deck

import pytest

KCNA = "i_card-kcna-3-019"
TSUMI = "p_card-03-act-1_042"  # 積み重ね（千奈回忆带来的定制卡）


def test_deck_review_keeps_customized_mark():
    s = GameState(produce={"deck": []})
    deck = [{"card_id": TSUMI, "upgrade": 1, "customized": True}, {"card_id": "x", "upgrade": 0, "customized": False}]
    _apply_deck(s, Event(seq=1, kind="DECK_REVIEW", origin="observed", args={"deck": deck}))
    assert s.produce["deck"][0].get("customized") is True
    assert not s.produce["deck"][1].get("customized")


def _finals(deck, p=300):
    from hiro.state.produce import FINALS

    return {"idol_card_id": KCNA, "mode": FINALS, "step": 6, "stamina": 30, "max_stamina": 40, "produce_point": p, "star": 0,
            "params": {"Vo": 900, "Da": 2400, "Vi": 1200}, "growth_permil": {}, "rerolls_left": 0, "excludes_left": 0,
            "deck": deck}  # fmt: skip


def test_finals_consult_does_not_repeat_failed_delete(monkeypatch):
    from hiro.brain.deciders import SLEEP_ID, ProduceDeciders, action_key
    from hiro.brain.state import profile_for

    pd = ProduceDeciders(profile_for(KCNA), None)
    monkeypatch.setattr(ProduceDeciders, "_hif_other", lambda self, state, ps=None: False)
    deck = [{"card_id": SLEEP_ID, "upgrade": 0}, {"card_id": TSUMI, "upgrade": 1}]
    pf = {"shelf": [], "services": {"delete": {"price": 125, "available": True}}}
    d1 = pd.decide("CONSULT", GameState(produce=_finals(deck), page_fields=pf))
    assert action_key(d1.action) == "buy:delete:0"
    # 删卡框里没删成（取消）：P 没少、价格没涨，同一次相談再决定时不能又选删卡
    d2 = pd.decide("CONSULT", GameState(produce=_finals(deck), page_fields=pf))
    assert not action_key(d2.action).startswith("buy:delete"), d2.reason


def _pd(monkeypatch):
    from hiro.brain.deciders import ProduceDeciders
    from hiro.brain.state import profile_for

    monkeypatch.setattr(ProduceDeciders, "_hif_other", lambda self, state, ps=None: False)
    return ProduceDeciders(profile_for(KCNA), None)


def _consult_after_deck_review(monkeypatch, customized):
    s = GameState(produce=_finals([]))
    review = {"deck": [{"card_id": TSUMI, "upgrade": 1, "customized": customized}]}
    _apply_deck(s, Event(seq=1, kind="DECK_REVIEW", origin="observed", args=review))
    pf = {"shelf": [], "services": {"delete": {"price": 125, "available": True}}}
    return _pd(monkeypatch).decide("CONSULT", GameState(produce=s.produce, page_fields=pf))


def test_customized_card_from_deck_review_is_not_deleted(monkeypatch):
    """一览页读到的定制经 DECK_REVIEW 记进账后，相談不再选这张删（同删卡框的判断）。不依赖主数据库。"""
    from hiro.brain.deciders import action_key

    d = _consult_after_deck_review(monkeypatch, True)
    assert not action_key(d.action).startswith("buy:delete"), d.reason


@pytest.mark.master
def test_plain_card_from_deck_review_is_still_deleted(monkeypatch):
    """对照：没定制的同一张卡照常选删（要查主数据库里的卡信息，没有主数据库的 CI 跳过）。"""
    from hiro.brain.deciders import action_key

    d = _consult_after_deck_review(monkeypatch, False)
    assert action_key(d.action).startswith("buy:delete"), d.reason


def test_finals_consult_keeps_deleting_after_success(monkeypatch):
    """删成功（P 减少、价格上涨）后，同一次相談还能接着删下一张：只有没做成才不再开删卡框。"""
    from hiro.brain.deciders import SLEEP_ID, action_key

    pd = _pd(monkeypatch)
    deck = [{"card_id": SLEEP_ID, "upgrade": 0}, {"card_id": SLEEP_ID, "upgrade": 0}]
    d1 = pd.decide(
        "CONSULT",
        GameState(
            produce=_finals(deck, p=300),
            page_fields={"shelf": [], "services": {"delete": {"price": 125, "available": True}}},
        ),
    )
    assert action_key(d1.action).startswith("buy:delete")
    d2 = pd.decide(
        "CONSULT",
        GameState(
            produce=_finals(deck[1:], p=175),
            page_fields={"shelf": [], "services": {"delete": {"price": 150, "available": True}}},
        ),
    )
    assert action_key(d2.action).startswith("buy:delete"), d2.reason
