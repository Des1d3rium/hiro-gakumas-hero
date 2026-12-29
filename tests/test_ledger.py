"""续跑记账：拿卡 / 买卡 / 换入加，换出 / 删除减（用户规则 3e）。"""

from hiro.loop.ledger import owned_cards

A, B, C, D = "p_card-a", "p_card-b", "p_card-c", "p_card-d"


def _st(page, kind, args, pf=None, ok=True, produce=None):
    return {
        "observation": {"page": {"name": page}},
        "state": {"page": {"name": page}, "page_fields": pf or {}, "produce": produce or {}},
        "decision": {"action": {"kind": kind, "args": args}},
        "execution": {"ok": ok},
    }


def test_ledger_adds_and_removes():
    steps = [
        _st("SELECT_CARD", "ActivateEffect", {"pick_indexes": [1]}, {"candidates": [{"card_id": C}, {"card_id": A}]}),
        _st(
            "SELECT_CARD", "ActivateEffect", {"pick_indexes": [0]}, {"candidates": [{"card_id": B}]}, ok=False
        ),  # 没生效不算
        _st("CONSULT", "ShopBuy", {"index": 0}, {"shelf": [{"card_id": B}]}),
        _st("SKILL_CARD_CHANGE_1", "ChangeCard", {"stage": 1, "pick_index": 0}, {"candidates": [{"card_id": C}]}),
        _st("SKILL_CARD_CHANGE_2", "ChangeCard", {"stage": 2, "remove_card_id": A}),
        _st("SKILL_CARD_REMOVAL", "RemoveCard", {"card_id": B}),
        _st("CONSULT", "ShopBuy", {"service": "delete", "card_index": 0}, produce={"deck": [{"card_id": D}]}),
    ]
    assert set(owned_cards(steps, memory_cards=[D])) == {C}


def test_change_cancel_keeps_cards():
    steps = [
        _st("SKILL_CARD_CHANGE_1", "ChangeCard", {"stage": 1, "pick_index": 0}, {"candidates": [{"card_id": C}]}),
        _st("SKILL_CARD_CHANGE_2", "ChangeCard", {"cancel": True}),
    ]
    assert set(owned_cards(steps, memory_cards=[A])) == {A}


def test_late_confirmed_change_is_counted_on_resume():
    """换卡确认框晚弹出那一步没有决策，只有 CARD_CHANGE 事件：续跑记账也要算上，普通换卡不重复算。"""

    def step(page, args=None, events=(), **state):
        act = {"decision": {"action": {"kind": "ChangeCard", "args": args}}} if args else {}
        return {
            "observation": {"page": {"name": page}, "fields": {}},
            "state": state,
            "execution": {"ok": True},
            "events": list(events),
            **act,
        }

    pick = step("SKILL_CARD_CHANGE_1", {"pick_index": 0}, page_fields={"candidates": [{"card_id": "new"}]})
    booked = {"kind": "CARD_CHANGE", "args": {"remove_card_id": "old", "card_id": "new"}}
    failed = {**step("SKILL_CARD_CHANGE_2", {"remove_card_id": "old"}), "execution": {"ok": False}}
    late = step("SKILL_CARD_CHANGE_2", None, [booked])
    assert owned_cards([pick, failed, late], memory_cards=["old", "keep"]) == {"keep": 1, "new": 1}
    normal = step("SKILL_CARD_CHANGE_2", {"remove_card_id": "old"}, [booked])
    assert owned_cards([pick, normal], memory_cards=["old", "keep"]) == {"keep": 1, "new": 1}


def _seen(cards, **fields):
    deck = [{"card_id": c} for c in cards]
    return {"page": {"name": "DECK_LIST"}, "fields": {"deck": deck, "deck_size": len(deck), "complete": True, **fields}}


def test_deck_list_seen_around_a_step_resets_the_ledger():
    """主动看牌组的一览只落在前后观测里，从不是某一步的主观测：原来从不重置，漏记的卡一直错到本局结束。"""
    pick = _st("SELECT_CARD", "ActivateEffect", {"pick_indexes": [0]}, {"candidates": [{"card_id": C}]})
    day = _st("ACTION_SELECT", "ProduceNext", {})
    assert owned_cards([pick, {**day, "observations_after": [_seen([A, B, B])]}]) == {A: 1, B: 2}
    assert owned_cards([pick, {**day, "observations_before": [_seen([A])]}, pick]) == {A: 1, C: 1}
    # 同一步里：之前看到的先重置、再算这一步拿的；之后看到的已经包含这一步拿的
    assert owned_cards([{**pick, "observations_before": [_seen([A])]}]) == {A: 1, C: 1}
    assert owned_cards([{**pick, "observations_after": [_seen([A, C])]}]) == {A: 1, C: 1}
    # 这一步没生效 / 没有动作也照样重置
    assert owned_cards([pick, {**day, "execution": None, "observations_after": [_seen([A])]}]) == {A: 1}


def test_partial_deck_list_does_not_reset_the_ledger():
    pick = _st("SELECT_CARD", "ActivateEffect", {"pick_indexes": [0]}, {"candidates": [{"card_id": C}]})
    for bad in (
        _seen([A], complete=False),
        _seen([A], deck_size=5),
        _seen([A, None]),
        _seen([]),
        _seen([A], complete=None, deck_size=None),
        {**_seen([A]), "page": {"name": "ACTION_SELECT"}},
        {"page": {"name": "DECK_LIST"}, "fields": None},
    ):
        assert owned_cards([{**pick, "observations_after": [bad]}]) == {C: 1}, bad
    guessed = _seen([A], complete=None)  # 只有强化看不清、按上次补全的：张数和卡都对，可以用
    assert owned_cards([{**pick, "observations_after": [guessed]}]) == {A: 1}
