"""本战账本从对应的选拔带定制 P 道具和定制明细（12-28 本战 3d68：两样都缺，引擎开局 items=1、两张定制卡按没定制算）。"""

import json
from types import SimpleNamespace as NS

from hiro.contracts import GameState
from hiro.produce.qualify_carry import MAX_RUNS, carry

IDOL, ITEM, CUSTOM = "i_card-a", "pitem_own", "customize_pitem-02-x"
FX = {"custom-1": 2}


def _deck(details=True, up=1):
    made = {"card_id": "p_made", "upgrade": up, "customized": True}
    return [{"card_id": "p_x", "upgrade": 0, "customized": False}, {**made, "customize": dict(FX)} if details else made]


def _trace(
    root, name, started, *, mode="produce-007", deck=None, items=(ITEM, "pitem_event", CUSTOM), idol=IDOL, account="A"
):
    d = root / name
    d.mkdir()
    (d / "run.json").write_text(json.dumps({"started": started, "idol": idol, "account": account}), encoding="utf-8")
    produce = {"mode": mode, "items": list(items), "deck": deck or _deck(), "pitem_triggers": []}
    steps = [
        {"state": {"produce": {**produce, "deck": [], "items": []}}},
        {"state": {"produce": produce}},
        {"state": {}},
    ]
    (d / "steps.jsonl").write_text("\n".join(map(json.dumps, steps)) + "\n{坏行", encoding="utf-8")
    return d


def _main(root, **kw):
    d = _trace(root, "main", 100.0, mode="produce-008", **kw)
    (d / "steps.jsonl").unlink()
    return d


def _now(**kw):
    return {"mode": "produce-008", "items": [ITEM], "deck": _deck(details=False), **kw}


def test_carries_custom_item_and_details(tmp_path):
    _trace(tmp_path, "q1", 50.0)
    got, note = carry(_main(tmp_path), _now())
    assert got["items"] == [ITEM, CUSTOM] and got["pitem_triggers"] == []  # 培育里才有用的道具不带
    assert got["deck"][1]["customize"] == FX and "customize" not in got["deck"][0]
    assert "q1" in note and "1 件" in note and "1 张" in note


def test_last_segment_of_the_run_wins(tmp_path):
    _trace(tmp_path, "q1", 50.0, items=(ITEM, "customize_pitem-old"))
    _trace(tmp_path, "q1-r1", 60.0)
    assert carry(_main(tmp_path), _now())[0]["items"] == [ITEM, CUSTOM]


def test_nothing_when_no_matching_run(tmp_path):
    main = _main(tmp_path)
    _trace(tmp_path, "other-deck", 50.0, deck=_deck(up=0))
    _trace(tmp_path, "extra-card", 51.0, deck=[*_deck(), {"card_id": "p_y", "upgrade": 0}])
    _trace(tmp_path, "other-idol", 52.0, idol="i_card-b")
    _trace(tmp_path, "other-account", 53.0, account="B")
    _trace(tmp_path, "later", 200.0)
    _trace(tmp_path, "old-main", 54.0, mode="produce-008")
    got, note = carry(main, _now())
    assert got == {} and "没找到" in note


def test_newest_match_wins(tmp_path):
    _trace(tmp_path, "q-old", 40.0, items=(ITEM, "customize_pitem-old"))
    _trace(tmp_path, "q-new", 50.0)
    _trace(tmp_path, "q-newer-other", 60.0, deck=_deck(up=0))
    assert carry(_main(tmp_path), _now())[0]["items"] == [ITEM, CUSTOM]


def test_no_repeat_and_not_for_other_modes(tmp_path):
    _trace(tmp_path, "q1", 50.0)
    main = _main(tmp_path)
    assert carry(main, _now(items=[ITEM, CUSTOM], deck=_deck())) == ({}, "")  # 已经带过
    assert carry(main, _now(mode="produce-007")) == ({}, "")
    assert carry(main, _now(deck=[])) == ({}, "")


def test_deck_order_does_not_matter_and_badge_is_left_to_carry_customize(tmp_path):
    deck = [*_deck()[::-1]]
    deck[0].pop("customized")  # 选拔账本漏记了徽章
    _trace(tmp_path, "q1", 50.0, deck=deck)
    assert carry(_main(tmp_path), _now())[0]["items"] == [ITEM, CUSTOM]


def test_malformed_ledger_is_not_a_match(tmp_path):
    _trace(tmp_path, "q1", 50.0, deck=[{**c, "upgrade": "?"} for c in _deck()])
    assert carry(_main(tmp_path), _now())[0] == {}


def test_other_mode_runs_do_not_use_up_the_window(tmp_path):
    _trace(tmp_path, "q1", 10.0)
    for i in range(MAX_RUNS):
        d = _trace(tmp_path, f"m{i}", 20.0 + i, mode="produce-008")
        run = json.loads((d / "run.json").read_text(encoding="utf-8"))
        (d / "run.json").write_text(json.dumps({**run, "mode": "main"}), encoding="utf-8")
    assert carry(_main(tmp_path), _now())[0]["items"] == [ITEM, CUSTOM]


def test_badge_missing_in_the_old_ledger(tmp_path):
    """选拔账本漏记了最后一次特別指導：P 道具照带，明细没有就不编；画面上没有徽章的卡不给明细。"""
    _trace(
        tmp_path, "q1", 50.0, deck=_deck(details=False)[:1] + [{"card_id": "p_made", "upgrade": 1, "customized": False}]
    )
    main = _main(tmp_path)
    assert set(carry(main, _now())[0]) == {"items", "pitem_triggers"}
    _trace(tmp_path, "q2", 60.0)
    plain = [{**c, "customized": False} for c in _deck(details=False)]
    assert set(carry(main, _now(deck=plain))[0]) == {"items", "pitem_triggers"}


def test_core_carries_once_after_deck_is_known(tmp_path):
    import hiro.produce.hif as hif

    _trace(tmp_path, "q1", 50.0)
    notes, h = [], hif.HifCore.__new__(hif.HifCore)
    h.s = NS(state=GameState(produce=_now(deck=[])), trace=NS(dir=_main(tmp_path)), note=notes.append)
    h._carry_from_qualify()
    assert h.s.state.produce["items"] == [ITEM]  # 牌组还没读到：等下次
    h.s.state.produce = _now()
    h._carry_from_qualify()
    p = h.s.state.produce
    assert p["items"] == [ITEM, CUSTOM] and p["deck"][1]["customize"] == FX and len(notes) == 1
    assert h.s.state.sources["produce.items"].origin == "infer"
    h.s.state.produce = _now()  # 之后牌组变了也不再找
    h._carry_from_qualify()
    assert h.s.state.produce == _now() and len(notes) == 1


def test_core_carry_failure_does_not_stop_the_run(tmp_path, monkeypatch):
    import hiro.produce.hif as hif
    import hiro.produce.qualify_carry as qc

    def boom(*a):
        raise RuntimeError("x")

    monkeypatch.setattr(qc, "carry", boom)
    h = hif.HifCore.__new__(hif.HifCore)
    h.s = NS(state=GameState(produce=_now()), trace=NS(dir=tmp_path), note=lambda t: None)
    h._carry_from_qualify()
    assert h.s.state.produce == _now()


def test_action_select_carries_after_the_deck_review(monkeypatch):
    """选行动页：看完牌组一览、决策之前就要带好（当天的决策和之后的考试都用这份账本）。"""
    import hiro.produce.hif as hif

    import pytest

    calls = []

    class Stop(Exception): ...

    h = hif.HifCore.__new__(hif.HifCore)
    h.s = NS(observe_complete=lambda *a, **k: None, settle_lost=False, state=None)
    h._maybe_probe_schedule = lambda: None
    h._maybe_review_deck = lambda: calls.append("review") or False
    h._carry_from_qualify = lambda: calls.append("carry")
    h._with_page_buttons = lambda b: b

    def decide(*a):
        calls.append("decide")
        raise Stop

    h.deciders = NS(decide=decide)
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: None))
    monkeypatch.setattr("hiro.vision.action_buttons.available_actions", lambda img: [])
    with pytest.raises(Stop):
        h.on_action_select()
    assert calls == ["review", "carry", "decide"]
