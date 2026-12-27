"""P 道具账本 produce.items（8a3a1e7 / 协调 11-18：实机账本一直是空的，搜索引擎里没有 P 道具）：事件真的写进局面、开局放固有道具、
初 / N.I.A 的 P 道具三选一记获得；另：支援能力横幅「Pアイテム獲得時…」不再被判成 SELECT_PITEM。"""

from pathlib import Path
from types import SimpleNamespace as NS

from hiro.contracts import Event, GameState
from hiro.loop.events import apply_event

import cv2
import pytest


def _ev(kind, seq=1, origin="observed", **args):
    return Event(seq=seq, kind=kind, origin=origin, args=args)


def test_acquire_written_to_items():
    st, _ = apply_event(GameState(produce={"mode": "produce-002"}), _ev("PITEM_ACQUIRE", pitem_id="pitem_00-3-001-0"))
    assert st.produce["items"] == ["pitem_00-3-001-0"] and st.sources["produce.items"].origin == "screen"
    st, _ = apply_event(st, _ev("PITEM_ACQUIRE", seq=2, origin="action", item_id="pitem_00-3-001-0"))
    assert st.produce["items"] == ["pitem_00-3-001-0"]  # 同一件不重复记
    st, _ = apply_event(st, _ev("PITEM_ACQUIRE", seq=3, pitem_id=None, pitem_ids=["a", "b"]))
    assert st.produce["items"] == ["pitem_00-3-001-0"]  # 同名分不清：不猜


def test_customize_replaces_previous_stage():
    st = GameState(produce={"items": ["pitem_02-3-076-0", "customize_pitem-red"]})
    st, _ = apply_event(
        st, _ev("PITEM_CUSTOMIZE", origin="action", item_id="customize_pitem-red-bear", replaces="customize_pitem-red")
    )
    assert st.produce["items"] == ["pitem_02-3-076-0", "customize_pitem-red-bear"]


def test_named_pitem_pick_emits_acquire():
    from hiro.loop.events import events_from_step

    pf = {
        "pitems": [
            {"name": "はつぼしブレスレット", "pitem_id": "pitem_00-3-001-0"},
            {"name": "はつぼしマスコット", "pitem_id": "pitem_00-3-002-0"},
        ]
    }
    evs = events_from_step(
        "SELECT_PITEM", {"kind": "ActivateEffect", "args": {"pick_indexes": [0]}}, True, pf, {}, seq=5
    )
    assert [(e.kind, e.args.get("item_id")) for e in evs] == [("PITEM_ACQUIRE", "pitem_00-3-001-0")]


@pytest.mark.sim_master
def test_seed_idol_unique_item():
    from hiro.produce.hif import HifCore

    core = NS(profile=NS(idol_id="i_card-shro-3-007"), s=NS(state=GameState(produce={"mode": "produce-002"})))
    HifCore._seed_idol_item(core)
    assert core.s.state.produce["items"] == ["pitem_02-3-076-0"]  # 広（Campus mode!!）的固有道具
    core.s.state.produce["items"] = ["x"]
    HifCore._seed_idol_item(core)
    assert core.s.state.produce["items"] == ["x"]  # 已有账本（续跑打底）不动


def test_banner_not_select_pitem():
    p = Path(__file__).parent / "fixtures" / "pages" / "hajime-pitem-banner-dialogue.jpg"
    if not p.exists():
        pytest.skip("需要实机截图 pages/hajime-pitem-banner-dialogue.jpg")
    from hiro.vision.classify import classify
    from hiro.vision.offline import load

    assert classify(load(cv2.imread(str(p)))).name != "SELECT_PITEM"


POUCH, MOJA = "customize_pitem-03-04-3-003", "customize_pitem-03-04-3-003_00-04-2-004_03-03-1-001"


def _go(st, step_type, step, seq, ok=True):
    """日程页选了一天的行动并做成了。"""
    from hiro.loop.events import events_from_step

    st.produce["step"] = step
    act = {"kind": "ProduceNext", "args": {"step_type": step_type}}
    for e in events_from_step("ACTION_SELECT", act, ok, {}, st.produce, seq=seq):
        st, _ = apply_event(st, e)
    return st


def test_custom_pitem_triggers_counted_by_day():
    """12-25 选拔 2：ポーチ「レッスン終了時、次の試験開始時…」拿到后上了 2 节课，账本没记触发过几次。"""
    st = GameState(produce={"items": ["pitem_x"]})
    st = _go(st, "OpenLessonVocalSp", 5, 1)
    assert "pitem_triggers" not in st.produce  # 还没有背包
    st, _ = apply_event(st, _ev("PITEM_CUSTOMIZE", seq=2, item_id=POUCH))
    for i, (kind, day, ok) in enumerate([
        ("Present", 8, True), ("OpenLessonVocalNormal", 9, True), ("OpenLessonVocalNormal", 9, True),  # 续跑重选同一天
        ("EventSchoolVisual", 10, True), ("OpenLessonVocalSp", 11, False), ("OpenLessonVocalSp", 11, True), ("Shop", 12, True),
    ]):  # fmt: skip
        st = _go(st, kind, day, 3 + i, ok)
    assert st.produce["pitem_triggers"] == ["present@8", "lesson@9", "lesson@11", "shop@12"]
    st, _ = apply_event(st, _ev("PITEM_CUSTOMIZE", seq=20, item_id=MOJA, replaces=POUCH))
    assert st.sources["produce.pitem_triggers"].seq == 20
    assert st.produce["pitem_triggers"] == [] and st.produce["items"] == ["pitem_x", MOJA]


def test_day_changed_plan_keeps_only_the_last_action():
    """点了相談没生效、改去上课：那天只算上课；改去授業就什么都不算。"""
    st = GameState(produce={"items": [POUCH], "pitem_triggers": []})
    st = _go(_go(st, "Shop", 9, 1), "OpenLessonVocalSp", 9, 2)
    assert st.produce["pitem_triggers"] == ["lesson@9"]
    st = _go(_go(st, "OpenLessonVocalSp", 10, 3), "EventSchoolVocal", 10, 4)
    assert st.produce["pitem_triggers"] == ["lesson@9"]


def test_old_ledger_is_marked_incomplete():
    """旧版本记的账本没有触发记录，续跑后选了行动也要留着「之前没记全」的标记；下一段清掉。"""
    st = _go(GameState(produce={"items": [POUCH]}), "OpenLessonVocalSp", 11, 1)
    assert st.produce["pitem_triggers"] == ["unrecorded", "lesson@11"]
    st = _go(st, "EventSchoolVocal", 11, 2)
    assert st.produce["pitem_triggers"] == ["unrecorded"]
    st, _ = apply_event(st, _ev("PITEM_CUSTOMIZE", seq=3, item_id=MOJA, replaces=POUCH))
    assert st.produce["pitem_triggers"] == []


def test_unread_customize_choice_keeps_item_and_stops_counting():
    """12-16 seq 1233：选中的那项名字没读到（只有颜色），原来按颜色记回ポーチ。留着原来那件，这一段的加成不算（不知道是哪种）。"""
    from hiro.loop.events import events_from_step

    st = GameState(produce={"items": ["pitem_x", POUCH], "pitem_triggers": ["lesson@9"]})
    pf = {
        "pitems": [
            {"name": "羽ロボ（黄）", "color": "yellow", "custom": True},
            {"name": None, "color": "yellow", "custom": True},
        ]
    }
    act = {"kind": "ActivateEffect", "args": {"pick_indexes": [1]}}
    for e in events_from_step("SELECT_PITEM", act, True, pf, st.produce, seq=5):
        st, _ = apply_event(st, e)
    assert st.produce["items"] == ["pitem_x", POUCH] and st.produce["pitem_triggers"] is None
    st = _go(st, "OpenLessonVocalSp", 15, 6)
    assert st.produce["pitem_triggers"] is None
    assert events_from_step("SELECT_PITEM", act, True, pf, {"items": ["pitem_x"]}, seq=7) == []  # 没有上一段：不猜
