"""12-27 晚 N.I.A PRO 实机（20261227-193608-6c51 及续跑）看到的几处小问题，外加 H.I.F 翻牌组后选项丢失。

- 选行动：翻完牌组一览，当天的选项（page_fields.options）被换页清掉，决策器拿不到（12 月 H.I.F 实机 256 次里 254 次）；
- 选饮料：「所持上限」红标要点了一瓶才出现，点完「受け取る」不亮还补点 3 次，白等 10 秒；
- 営業结算动画的黄 / 青背景被当成营业场所卡；
- 找偶像：滑一下实际走约 360px，露出一半的那行下一屏已经滑过去，两屏都认不出；
- 未读剧情确认框自己关了，还当成异常记 ERROR。"""

from __future__ import annotations

from types import SimpleNamespace as NS

from hiro.contracts import Action, Decision, ExecutionResult, GameState
from hiro.produce import hif, idol_select, ops
from hiro.runtime import scenes, unread_story
from hiro.vision.ocr import Box, Text

import numpy as np
import pytest

pytestmark = pytest.mark.synthetic

OPTIONS = [{"option": "class", "attr": "Da", "sp": True}]


# ---------------------------------------------------------------- 选行动：翻完牌组要重读选项
def _action_core(monkeypatch, tmp_path, mode, *, opened=True, after=None):
    """真 Session + 真 reduce；牌组一览换成假的（和实机一样写一条 DECK_LIST 观测）。"""
    from hiro.contracts import TraceWriter
    from hiro.loop.session import Session
    from hiro.produce import deck_review
    from hiro.vision.action_buttons import ActionButton

    img = np.zeros((1280, 720, 3), np.uint8)
    reads = []
    session = Session(TraceWriter(name="t", root=tmp_path), shoot=lambda: img, sleep=lambda s: None)
    session.state.produce = {"mode": mode, "deck": [], "step": 3}
    observe = session.observe

    def fake_observe(scene=None, fields=True, **kw):
        if scene == "ACTION_SELECT" and fields is True:
            reads.append(scene)
            gone = after is not None and session.state.produce.get("deck")
            fields = {"options": after if gone else OPTIONS, "stamina": 20, "max_stamina": 30, "produce_point": 50}
            kw["ready"] = True
        return observe(scene=scene, fields=fields, **kw)

    session.observe = fake_observe
    deck = [{"card_id": "c0", "upgrade": 0}]
    monkeypatch.setattr(deck_review, "review_deck", lambda **kw: {
        "deck": deck if opened else None, "deck_size": 1, "problems": [], "opened": opened, "closed": True,
        "page": {"deck": deck, "deck_size": 1, "complete": True} if opened else None})  # fmt: skip
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: img, click=lambda *a: None, swipe=lambda *a: None))
    monkeypatch.setattr(hif, "ACTION_REQUIRED", ["options"])
    btn = ActionButton("class", "Da", None, Box(0, 0, 2, 4), "InProduce.ButtonIconStudyDanceHif")
    monkeypatch.setattr("hiro.vision.action_buttons.available_actions", lambda img: [btn])
    monkeypatch.setattr("hiro.produce.action_select.action_commit", lambda b: None)
    core = hif.HifCore.__new__(hif.HifCore)
    core.exam_count, core._reviewed_at_exam = 0, None
    core.s, core.rec = session, NS(log=lambda *a, **k: None)
    core._maybe_probe_schedule = lambda: None
    core._act = lambda commit, act, **kw: ExecutionResult(action=act, ok=True)
    seen = []

    def decide(page, state, **kw):
        seen.append(list(state.page_fields.get("options") or []))
        return Decision(Action.produce_next("class", attr="Da"), "授業", "rule", 0.9)

    core.deciders = NS(decide=decide)
    return core, seen, reads


@pytest.mark.parametrize("mode", ["produce-007", "produce-008", "produce-004"])
def test_options_survive_the_deck_review(monkeypatch, tmp_path, mode):
    core, seen, _ = _action_core(monkeypatch, tmp_path, mode)
    core.on_action_select()
    assert core.s.state.produce["deck"]  # 真的翻过牌组
    assert seen == [OPTIONS]


def test_page_gone_while_rereading_after_deck_review_hands_back(monkeypatch, tmp_path):
    from hiro.runtime.loop import STAY

    core, seen, _ = _action_core(monkeypatch, tmp_path, "produce-007")
    first = core.s.observe_complete

    def observe_complete(*a, **kw):
        obs = first(*a, **kw)
        core.s.settle_lost = bool(core.s.state.produce.get("deck"))  # 翻完牌组那次重读：页面没了
        return obs

    core.s.observe_complete = observe_complete
    assert core.on_action_select() is STAY and seen == []


def test_no_extra_read_when_deck_was_not_opened(monkeypatch, tmp_path):
    core, seen, reads = _action_core(monkeypatch, tmp_path, "produce-007")
    core.s.state.produce["deck"] = [{"card_id": "c0", "upgrade": 0}]  # 牌组已知：不翻
    core.on_action_select()
    n = len(reads)
    core.on_action_select()
    assert seen == [OPTIONS, OPTIONS] and len(reads) == 2 * n


# ---------------------------------------------------------------- 选饮料：点了才出现「所持上限」
def _drink_core(monkeypatch, *, full: bool, lit: bool):
    from hiro.produce import card_ops
    from hiro.vision import items

    img = np.zeros((1280, 720, 3), np.uint8)
    log = {"slow": 0, "confirm": 0, "records": []}
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: img))
    monkeypatch.setattr(items, "drink_full_badge", lambda im: full)
    monkeypatch.setattr(ops, "fast_acquire", lambda c, **kw: lit)
    monkeypatch.setattr(card_ops, "drink_select_can_skip", lambda im: True)
    monkeypatch.setattr(card_ops, "drink_select_commit", lambda i: log.__setitem__("slow", log["slow"] + 1) or not full)
    st = hif.HifCore.__new__(hif.HifCore)
    st._drink_full_skip = lambda: False  # 第一眼没有红标
    st._note_fallback = lambda *a: None
    st._confirm_acquire = lambda: log.__setitem__("confirm", log["confirm"] + 1)
    st.s = NS(state=GameState(page_fields={"candidates": [{"drink_id": "a"}]}),
              observe=lambda **kw: NS(fields={"candidates": [{"x": 1}]}), note=lambda *a: None,
              record=lambda obs, **k: log["records"].append(k["execution"]), recover=lambda *a: None)  # fmt: skip
    st.deciders = NS(decide=lambda *a, **k: Decision(action=Action.activate_effect(1), reason="", source="rule"))
    st._act = lambda commit, act, **kw: (commit(), ExecutionResult(action=act, ok=True))[1]
    return st, log


def test_full_badge_after_tap_goes_back_to_the_loop(monkeypatch):
    st, log = _drink_core(monkeypatch, full=True, lit=False)
    st.on_select_drink()
    assert log["slow"] == 0 and log["confirm"] == 0  # 不再对着灰按钮补点
    assert [r.ok for r in log["records"]] == [False]  # 没拿到：不能记成拿了


def test_full_drink_bar_does_not_wait(monkeypatch, tmp_path):
    """真的 fast_acquire + _act + Session.verify，假时钟：点一次、看到红标就走，不等满 8 秒的离开核对。"""
    from hiro.contracts import TraceWriter
    from hiro.loop.session import Session

    fast = ops.fast_acquire
    st, log = _drink_core(monkeypatch, full=True, lit=False)
    now, clicks, img = [0.0], [], np.zeros((1280, 720, 3), np.uint8)
    wait = lambda s: now.__setitem__(0, now[0] + s)  # noqa: E731
    monkeypatch.setattr(ops, "fast_acquire", lambda c, **kw: fast(
        c, shoot=lambda: img, click=lambda x, y: clicks.append((x, y)), sleep=wait, clock=lambda: now[0], **kw))  # fmt: skip
    session = Session(TraceWriter(name="t", root=tmp_path), shoot=lambda: img, sleep=wait, clock=lambda: now[0],
                      classify=lambda: ("SELECT_DRINK", "produce"))  # fmt: skip
    st.s.verify = session.verify
    del st._act
    st.on_select_drink()
    assert len(clicks) == 1 and now[0] < 2.0
    assert [r.ok for r in log["records"]] == [False]


@pytest.mark.parametrize("lit", [True, False])
def test_not_full_commits_as_before(monkeypatch, lit):
    st, log = _drink_core(monkeypatch, full=False, lit=lit)
    st.on_select_drink()
    assert log["confirm"] == 1 and log["slow"] == (0 if lit else 1)
    assert [r.ok for r in log["records"]] == [True]


# ---------------------------------------------------------------- 営業结算动画
def _sales_frame(*, pills: bool):
    """两块场所颜色的长条；pills：右边有没有「消費」药丸（同色、压暗）。"""
    import cv2

    hsv = np.zeros((1280, 720, 3), np.uint8)
    for h, y0, y1 in ((25, 520, 640), (87, 660, 780)):
        hsv[y0:y1, :] = (h, 200, 230)
        if pills:
            hsv[y0 + 40 : y0 + 80, 470:650] = (h, 200, 130)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


SALES_TITLE = ("営業", (60, 40, 140, 80))


def test_sales_result_animation_is_not_a_place_page():
    from hiro.vision.nia import read_sales_place

    assert read_sales_place([SALES_TITLE], _sales_frame(pills=False)) is None


def test_sales_place_with_pills_or_prompt_still_read():
    from hiro.vision.nia import read_sales_place

    got = read_sales_place([SALES_TITLE], _sales_frame(pills=True))
    assert [p["kind"] for p in got["places"]] == ["local", "corporate"]
    prompt = ("営業先を選択してください", (200, 540, 520, 560))
    assert read_sales_place([prompt], _sales_frame(pills=False)) is not None


def _line(text, y):
    return (text, (120, y - 12, 420, y + 12))


@pytest.mark.parametrize(
    "ys", [(606, 627, 663), (791, 871, 929), (641, 666, 741), (611, 716), (612, 740, 777, 870, 907)]
)
def test_sales_result_effects_are_not_topics(ys):
    """结算动画上的效果说明（实机行位置）：不是话题按钮。"""
    from hiro.vision.nia import read_sales_event

    assert read_sales_event([SALES_TITLE, *(_line("ダンス上昇", y) for y in ys)]) is None


@pytest.mark.parametrize("ys", [(697, 799, 900), (697, 799), (601, 699, 800, 901), (627, 697, 799, 900)])
def test_sales_topics_still_read(ys):
    from hiro.vision.nia import read_sales_event

    got = read_sales_event([SALES_TITLE, *(_line("学生時代の話", y) for y in ys)])
    assert [c["center"][1] for c in got["choices"]] == [y for y in ys if y > 650]


# ---------------------------------------------------------------- 找偶像：底部露出一半的行
def test_card_cut_by_list_bottom_is_compared_whole(monkeypatch):
    """列表底边（y 992）下面卡片还露着一截：也按整张卡比一次（截到 992 的过不了线）；点的位置仍在列表里。"""

    def query_margin(crop):
        hit = crop.shape[0] == idol_select.CARD_H and crop[0, 0, 0] == 200
        return ("i_card-skin-ttmr-3-007_1.png", 9.9 if hit else 13.0, 17.0 if hit else 13.2)

    monkeypatch.setattr(idol_select.idols, "query_margin", query_margin)
    img = np.zeros((1280, 720, 3), np.uint8)
    _x0, y0, _w, h = idol_select.box("Produce.BoxIdolOverviewIdols").xywh
    bottom = y0 + h
    y = 912  # 实机那张停在 904 附近：底边以上只露 80 多像素
    img[y, idol_select.COLS[0]] = 200
    got = idol_select.find_on_page(img, "i_card-ttmr-3-007", sure=True)
    assert got is not None and got.y1 == y and got.y2 == bottom


@pytest.mark.parametrize("sure", [True, False])
def test_covered_card_needs_a_clear_lead(monkeypatch, sure):
    """底边以下盖着筛选栏：按整张比时浅色卡距离也能小于 8，但只领先一点（实机认错的几格都 < 2），不算。"""
    monkeypatch.setattr(idol_select.idols, "query_margin", lambda crop: (
        "i_card-skin-kllj-1-001_0.png", *((6.9, 7.3) if crop[0, 0, 0] == 200 else (13.0, 13.2))))  # fmt: skip
    img = np.zeros((1280, 720, 3), np.uint8)
    img[912, idol_select.COLS[0]] = 200
    assert idol_select.find_on_page(img, "i_card-kllj-1-001", sure=sure) is None


# 实机（12-27 DMM，9 次）：手指滑 220px，画面走 336–392px。松手后多走的部分按比例、按固定值两种算法都要放得下
MOVED, SWIPED = 392, 220


def test_swipe_never_jumps_over_a_row(monkeypatch):
    """不管卡停在哪，翻页途中总有一屏把它露到认得出（窗口起点在能查的范围里）。"""
    _x0, y0, _w, h = idol_select.box("Produce.BoxIdolOverviewIdols").xywh
    lo, hi = y0 - 8, y0 + h - idol_select.MIN_SHOWN
    moves = []
    monkeypatch.setattr(idol_select, "has_image", lambda skin: True)
    monkeypatch.setattr(idol_select.idols, "query_margin", lambda crop: None)
    frames = iter(np.full((1280, 720, 3), i, np.uint8) for i in range(1, 200))
    idol_select.locate("i_card-ttmr-3-007", shoot=lambda: next(frames), sleep=lambda s: None,
                       swipe=lambda x1, y1, x2, y2, d: moves.append(y1 - y2))  # fmt: skip
    assert max(moves) * MOVED / SWIPED < hi - lo
    assert max(moves) + (MOVED - SWIPED) < hi - lo


# ---------------------------------------------------------------- 未读剧情确认框自己关了
HEAD = [Text("スキップ確認", Box(60, 920, 245, 955)), Text("未読のコミュです", Box(60, 1005, 245, 1035)),
        Text("スキップしますか?", Box(60, 1040, 260, 1070))]  # fmt: skip


@pytest.mark.parametrize("which", ["cancel", "confirm"])
@pytest.mark.parametrize("later", [
    [Text("トークイベント", Box(29, 67, 175, 91)), Text("SKIP", Box(211, 1187, 258, 1212))],
    [Text("営業", Box(87, 49, 134, 75)), Text("ファン投票数", Box(167, 487, 585, 557))],
])  # fmt: skip
def test_dialog_closed_by_itself_is_not_an_error(monkeypatch, caplog, which, later):
    taps, went_on = [], []

    def handle(**kw):
        kw[which]()
        went_on.append(1)  # 框没了还往下走 = 停下等人
        return "left"

    monkeypatch.setenv("HIRO_UNREAD_STORY", "stop")
    monkeypatch.setattr(scenes, "screen_texts", lambda img: later)
    monkeypatch.setattr(unread_story, "handle", handle)
    monkeypatch.setattr(unread_story, "_save_frame", lambda snap: went_on.append("save"))
    rt = NS(session=None, screen=NS(shot=lambda: NS(img="帧")), device=NS(tap=lambda x, y: taps.append((x, y))),
            sleep=lambda s: None)  # fmt: skip
    with caplog.at_level("WARNING"):
        assert scenes.first_run_settings(rt, NS(texts=HEAD)) is True
    assert taps == [] and went_on == [] and caplog.text == ""


# ---------------------------------------------------------------- 搜索日志
def _search(monkeypatch, label, algo=None):
    from hiro.bench_bridge.advisor import BenchAdvisor
    from hiro.brain.state import CAMPUS_HIRO
    from hiro.search import advisor as sa

    monkeypatch.setattr(sa, "_rs", lambda: None)
    monkeypatch.setattr(BenchAdvisor, "decide", lambda self, *a, **k: Decision(Action.skip(), "UINet", "bench", None))
    monkeypatch.setattr(BenchAdvisor, "on_round_start", lambda self, n, c: setattr(self, "label", label))
    monkeypatch.setattr(BenchAdvisor, "on_round_end", lambda self, r: None)
    a = sa.SearchAdvisor(CAMPUS_HIRO, None)
    a.on_round_start(1, {"exam": label})
    a.round_algo = algo if algo is not None else a.algo
    return a


def _step(a):
    return a.decide(NS(hand=[], drinks=[], sim_game=None, sim_exact_exam=False), NS(turn=1), None, [Action.skip()])


def test_no_search_warning_when_search_was_never_meant_to_run(monkeypatch, caplog):
    """中间试镜选了快速出牌：本来就由 UINet 打，步骤上不挂「搜索没用上」。"""
    a = _search(monkeypatch, "mid1")
    with caplog.at_level("INFO"):
        assert _step(a).warnings == []
        a.on_round_end(None)
    assert "这一步不搜" not in caplog.text and "退回" not in caplog.text


def test_search_warning_kept_when_search_was_expected(monkeypatch):
    a = _search(monkeypatch, "r1")
    assert any("搜索没用上" in w for w in _step(a).warnings)


def test_round_end_names_the_algo_that_searched_itself(monkeypatch, caplog):
    class ExamGnrpa: ...

    a = _search(monkeypatch, "final", ExamGnrpa())
    _step(a)
    a._last_by = "ExamGnrpa"  # 替身的 BenchAdvisor.decide 不记是谁出的，照真的那样记上
    a.executed(Action.skip())
    with caplog.at_level("INFO"):
        a.on_round_end(None)
    assert "搜索 0 步" not in caplog.text and "ExamGnrpa" in caplog.text
