"""任务 ②：特別指導记下定制了哪一项（CARD_CUSTOMIZE 带 customize_id / levels），牌组记账存下，搜索起点的牌组带上定制次数。"""

from hiro.contracts import Event, GameState
from hiro.loop.events import _apply_deck, events_from_step

import pytest

CZ = "p_card_custom-040_040_070-g_effect-p_card-02-act-1_037-enc_1-g_effect-p_card-02-act-1_037-enc_2-g_effect-p_card-02-act-1_037-enc_3"


def _state(deck):
    return GameState(produce={"deck": [dict(c) for c in deck]})


def test_customize_action_recorded_and_survives_deck_review():
    args = {"card_index": 1, "card_id": "p_card-02-act-1_037", "customize_id": CZ, "item_index": 0, "levels": 3}
    ev = events_from_step("SPECIAL_GUIDANCE", {"kind": "CustomizeCard", "args": args}, True, {}, None, seq=5)
    assert [e.kind for e in ev] == ["CARD_CUSTOMIZE"] and ev[0].args["levels"] == 3
    s = _state([{"card_id": "x", "upgrade": 0}, {"card_id": "p_card-02-act-1_037", "upgrade": 1}])
    _apply_deck(s, ev[0])
    assert s.produce["deck"][1]["customize"] == {CZ: 3}
    review = Event(
        seq=6,
        kind="DECK_REVIEW",
        origin="observed",
        args={"deck": [{"card_id": "p_card-02-act-1_037", "upgrade": 1}, {"card_id": "x"}]},
    )
    _apply_deck(s, review)
    assert s.produce["deck"][0]["customize"] == {CZ: 3} and "customize" not in s.produce["deck"][1]


@pytest.mark.master
@pytest.mark.sim_master  # customize_counts 经 bench_bridge 读模拟器主数据（vendor/gakumas-player/data/master），没构建时跳过
def test_customize_counts_follow_master_order():
    from hiro.search.loadout import customize_counts, parse_deck_entry

    cid, up, cz = parse_deck_entry(f"p_card-02-act-1_037+1/{CZ}*3")
    assert (cid, up, cz) == ("p_card-02-act-1_037", 1, {CZ: 3})
    counts = customize_counts(cid, up, cz)
    assert counts is not None and sum(counts) == 3 and customize_counts(cid, up, {}) is None


def test_parse_deck_entry_multiple_customizations():
    from hiro.search.loadout import parse_deck_entry

    s = "p_card-03-act-2_070+1/p_card_custom-070-g_effect-effect_change-e_effect-exam_concentration-0001-e_effect-exam_concentration-0002/p_card_custom-040_070-g_effect-lesson_add-6-g_effect-lesson_add-22*2"
    cid, up, cz = parse_deck_entry(s)
    assert (cid, up) == ("p_card-03-act-2_070", 1)
    assert cz == {
        "p_card_custom-070-g_effect-effect_change-e_effect-exam_concentration-0001-e_effect-exam_concentration-0002": 1,
        "p_card_custom-040_070-g_effect-lesson_add-6-g_effect-lesson_add-22": 2,
    }


def test_parse_deck_entry_public_dict():
    from hiro.search.loadout import parse_deck_entry

    d = {
        "id": "p_card-01-act-2_001",
        "upgrade_count": 1,
        "customizes": [{"id": "p_card_custom-040-x", "customize_count": 1}],
    }
    assert parse_deck_entry(d) == ("p_card-01-act-2_001", 1, {"p_card_custom-040-x": 1})
    assert parse_deck_entry({"id": "p_card-00-men-2_012"}) == ("p_card-00-men-2_012", 0, {})


def _reviewed(tmp_path, ledger, read, times=1):
    """真的走一遍主动看牌组：DECK_REVIEW 事件 → DECK_LIST 观测（它自己又会发一次 DECK_REVIEW），返回之后的会话。"""
    from hiro.contracts import TraceWriter
    from hiro.loop.session import Session

    s = Session(TraceWriter(tmp_path), shoot=lambda: None, classify=lambda: ("ACTION_SELECT", "produce"),
                extract=lambda *a: ({}, 0))  # fmt: skip
    s.observe(scene="ACTION_SELECT", img=None, fields={}, save_frame=False)
    s.state.produce = {"deck": [dict(c) for c in ledger]}
    for _ in range(times):
        fields = {"deck": [dict(c) for c in read], "deck_size": len(read)}
        s.emit(Event(seq=s.trace.next_seq(), kind="DECK_REVIEW", origin="review", args=fields, confirmed=True))
        s.observe(scene="DECK_LIST", img=None, fields=dict(fields))
    assert s.state.page.name == "DECK_LIST"  # 观测真的并进了状态，不是还在防抖
    return s


def _row(card="X", up=1, made=None, seen=None):
    c = {"card_id": card, "upgrade": up}
    if made is not None:
        c["customize"] = made
    if made is not None or seen is not None:
        c["customized"] = bool(made) if seen is None else seen
    return c


def _made(s, card="X"):
    return [
        (c["upgrade"], c.get("customized"), c.get("customize")) for c in s.state.produce["deck"] if c["card_id"] == card
    ]


def test_deck_review_keeps_which_items_were_customized(tmp_path):
    """20261223-152717-03f5-r1 seq 286 / 465：读完牌组只剩「定制过」，哪几项、几级没了，搜索起点拿不到。"""
    from hiro.bench_bridge.advisor import deck_entries

    ledger = [_row(made={"a": 2, "b": 1}), _row("Y", 0), _row("Z", made={"c": 3})]
    read = [_row("Z", seen=True), _row("Y", 0, seen=False), _row(seen=True), _row("W", seen=True)]
    s = _reviewed(tmp_path, ledger, read, times=2)
    assert _made(s) == [(1, True, {"a": 2, "b": 1})] and _made(s, "Z") == [(1, True, {"c": 3})]
    assert _made(s, "Y") == [(0, False, None)] and _made(s, "W") == [(1, True, None)]  # 回忆带来的：不知道哪一项
    entries = deck_entries([(c["card_id"], c["upgrade"]) for c in s.state.produce["deck"]], s)
    assert entries == ["Z+1/c*3", "Y", "X+1/a*2/b*1", "W+1"]


def test_twins_keep_their_own_details(tmp_path):
    """两张同名同强化：各留各的明细；一张定制一张没定制时，明细跟着画面上带徽章的那张。"""
    two = [_row(made={"a": 1}), _row(made={"b": 3})]
    assert _made(_reviewed(tmp_path / "1", two, [_row(seen=True), _row(seen=True)], 2)) == [
        (1, True, {"a": 1}),
        (1, True, {"b": 3}),
    ]
    one = [_row(made={"a": 1}), _row()]
    assert _made(_reviewed(tmp_path / "2", one, [_row(seen=False), _row(seen=True)], 2)) == [
        (1, False, None),
        (1, True, {"a": 1}),
    ]
    # 不同强化的两张不混
    mixed = [_row(up=0, made={"a": 1}), _row(up=1, made={"b": 3})]
    assert _made(_reviewed(tmp_path / "3", mixed, [_row(up=1, seen=True), _row(up=0, seen=True)])) == [
        (1, True, {"b": 3}),
        (0, True, {"a": 1}),
    ]


def test_details_of_a_card_that_left_are_not_moved_to_the_one_that_stayed(tmp_path):
    """画面说剩下的那张没定制：定制的那张已经不在了，明细不能挂过来（考试后游戏自动删基本卡删的可能是定制过的）。"""
    assert _made(_reviewed(tmp_path / "1", [_row(made={"a": 1})], [_row(seen=False)])) == [(1, False, None)]
    # 少了一张、两张明细不一样：说不准走的是哪张，只留「定制过」
    two = [_row(made={"a": 1}), _row(made={"b": 3})]
    assert _made(_reviewed(tmp_path / "2", two, [_row(seen=True)], 2)) == [(1, True, None)]
    # 明细一样：走哪张都一样；一张只知道「定制过」的走没走说不准，也不猜
    same = [_row(made={"a": 1}), _row(made={"a": 1})]
    assert _made(_reviewed(tmp_path / "3", same, [_row(seen=True)], 2)) == [(1, True, {"a": 1})]
    vague = [_row(made={"a": 1}), _row(seen=True)]
    assert _made(_reviewed(tmp_path / "4", vague, [_row(seen=True)], 2)) == [(1, True, None)]


def test_details_follow_a_missed_upgrade_only_when_nothing_else_fits(tmp_path):
    """同一张卡漏记了一次强化：张数没变、画面上带徽章，明细跟过去；张数变了或画面上没徽章就不跟。"""
    zero = [_row(up=0, made={"a": 1})]
    assert _made(_reviewed(tmp_path / "1", zero, [_row(up=1, seen=True)], 2)) == [(1, True, {"a": 1})]
    assert _made(_reviewed(tmp_path / "2", zero, [_row(up=1, seen=False)])) == [(1, False, None)]
    pair = [_row(up=0, made={"a": 1}), _row(up=1, seen=True)]
    assert _made(_reviewed(tmp_path / "3", pair, [_row(up=1, seen=True)], 2)) == [(1, True, None)]


def test_unread_badge_keeps_the_ledger(tmp_path):
    """徽章没读到（None）不是「没定制」：张数对得上就照账本。"""
    assert _made(_reviewed(tmp_path / "1", [_row(made={"a": 1})], [{"card_id": "X", "upgrade": 1}], 2)) == [
        (1, True, {"a": 1})
    ]
    two = [_row(made={"a": 1}), _row()]
    s = _reviewed(tmp_path / "2", two, [{"card_id": "X", "upgrade": 1}])
    assert _made(s) in ([(1, False, None)], [(1, None, None)])  # 走了一张，说不准是哪张


@pytest.mark.parametrize("bad", [{"card_id": "X", "upgrade": "+"}, {"card_id": ["X"], "upgrade": 1}])
def test_malformed_deck_from_a_plugin_does_not_break_observe(bad):
    """数据来源插件给的牌组格式不对：照原值写入、记一条说明，不能让每帧都走的 reduce 抛异常。"""
    from hiro.contracts import Observation
    from hiro.contracts.observation import PageObs
    from hiro.loop.reduce import reduce

    st = _state([_row(made={"a": 1})])
    st.page.name = "DECK_LIST"
    page = PageObs("DECK_LIST", "produce", 1.0, 2)
    s = reduce(st, Observation(seq=2, t=0.0, page=page, fields={"deck": [bad], "deck_size": 1}, source="screen"))
    assert s.produce["deck"] == [bad] and s.produce["deck_size"] == 1
    assert any("定制明细" in c for c in s.conflicts)
    # 坏的那张留在账本里也不影响下一次重读
    s.produce["deck"].append(_row("Y", made={"b": 2}))
    read = [_row("X", seen=False), _row("Y", seen=True)]
    _apply_deck(s, Event(seq=3, kind="DECK_REVIEW", origin="review", args={"deck": read}))
    assert s.produce["deck"] == [_row("X", seen=False), _row("Y", made={"b": 2})]
