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
