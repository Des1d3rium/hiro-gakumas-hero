"""アノマリー 的架势（指針）、段数、全力値：从考试画面读出来，填进给 UINet 的 UIObs。
以前 from_screen 写死「无架势」、全力値也没有，強気 / 全力 / 温存 时 UINet 看到的都是同一个局面；強気（橙底）还会被状态栏当成卡牌效果。
图用素材包里的图标和游戏字体合成（位置、字号照 12 月实机帧量的）；实机帧的新旧对比见 PR 说明。"""

import time

from hiro.bench_bridge.screen import ScreenTracker, exam_fields, from_screen
from hiro.vision import assets, stance, status

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.synthetic  # 只用合成图 / 假局面，没有截图样例也跑

BG = {"dark": (60, 40, 30), "white": (250, 250, 250), "sky": (235, 200, 150)}
COLOR = {
    "examconcentration": (40, 140, 250),
    "exampreservation": (235, 215, 60),
    "examoverpreservation": (235, 215, 60),
    "examfullpower": (225, 90, 170),
    "examstancereset": None,  # 半透明，没有底色
}


def _paste(img, alpha, cx, cy, color=(255, 255, 255)):
    h, w = alpha.shape
    y, x = round(cy - h / 2), round(cx - w / 2)
    a = (alpha / 255.0)[..., None]
    img[y : y + h, x : x + w] = (img[y : y + h, x : x + w] * (1 - a) + np.array(color) * a).astype(np.uint8)


def _text(img, text, cx, cy, h=15):
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(str(assets.font_path()), 200)
    im, x = Image.new("L", (600, 300), 0), 60.0
    for ch in text:  # 实机两位数的字距比字体缺省的宽 4%
        ImageDraw.Draw(im).text((x, 30), ch, font=font, fill=255)
        x += font.getlength(ch) + 8
    a = np.array(im)
    ys, xs = np.where(a > 127)
    a = a[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    a = cv2.resize(a, (max(1, round(a.shape[1] * h / a.shape[0])), h), interpolation=cv2.INTER_AREA)
    a = cv2.copyMakeBorder(a, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=0)
    _paste(img, cv2.dilate(a, np.ones((5, 5), np.uint8)), cx, cy, (90, 90, 90))  # 灰描边，约 2 像素
    _paste(img, a, cx, cy)


def _icon(img, key, color, size=38):
    _, templates = status._icon_index()
    if key not in templates or assets.font_path() is None:
        pytest.skip("没有考试效果图标 / 数字字体")
    c, r = (status.SLOT_X, status.SLOT_Y0), 27
    diamond = np.array([[c[0], c[1] - r], [c[0] + r, c[1]], [c[0], c[1] + r], [c[0] - r, c[1]]], np.int32)
    cv2.fillConvexPoly(img, diamond, color or tuple(int(v * 0.85) for v in img[c[1], c[0] - r - 5]))
    _paste(img, templates[key][status.GLYPH_SIZES.index(size)], *c)


def _screen(key, step=None, points=0, bg="dark", capsule=True):
    img = np.full((1280, 720, 3), BG[bg], np.uint8)
    _icon(img, key, COLOR[key])
    if step:
        _text(img, str(step), 68, 277, 15)
    if capsule:
        over = img.copy()
        cv2.rectangle(over, (101, 240), (141, 283), (35, 35, 35), -1)
        cv2.circle(over, (101, 261), 21, (35, 35, 35), -1)
        cv2.circle(over, (141, 261), 21, (35, 35, 35), -1)
        img = cv2.addWeighted(over, 0.75, img, 0.25, 0)
        star = cv2.imread(
            str(assets.icon_dir("status") / f"{status.ICON_PREFIX}examfullpowerpoint.png"), cv2.IMREAD_UNCHANGED
        )[:, :, 3]
        _paste(img, cv2.resize(star, (32, 32), interpolation=cv2.INTER_AREA), 101, 261, (125, 125, 125))
        cv2.ellipse(img, (141, 261), (19, 19), -90, 0, min(points, 10) * 36, (185, 160, 245), -1)
        _text(img, str(points), 141, 261)
    return img


@pytest.mark.parametrize("bg", list(BG))
@pytest.mark.parametrize(
    "key, name, step",
    [
        ("examconcentration", "Concentration", 1),
        ("examconcentration", "Concentration", 2),
        ("exampreservation", "Preservation", 1),
        ("exampreservation", "Preservation", 2),
        ("examoverpreservation", "OverPreservation", None),
        ("examfullpower", "FullPower", None),
    ],
)
def test_reads_stance_and_step(key, name, step, bg):
    got = stance.read_stance(_screen(key, step, 7, bg))
    assert (got["type"], got["step"], got["full_power_point"]) == (name, step or 1, 7)


@pytest.mark.parametrize("bg", list(BG))
def test_no_stance_is_not_unread(bg):
    got = stance.read_stance(_screen("examstancereset", points=0, bg=bg))
    assert (got["type"], got["step"], got["full_power_point"]) == (None, 0, 0)


@pytest.mark.parametrize("points", [0, 3, 5, 6, 8, 9, 10, 11, 13, 15, 17, 24, 25, 31, 34, 54])
def test_reads_full_power_point(points):
    assert stance.read_stance(_screen("examfullpower", None, points))["full_power_point"] == points


def test_stance_survives_banner_over_the_capsule():
    """换架势的动画字样（「強気」）盖住全力値那一条：架势照样读，全力値给 None（不猜）。"""
    img = _screen("examconcentration", 1, 5)
    cv2.rectangle(img, (84, 238), (166, 286), (40, 90, 200), -1)
    got = stance.read_stance(img)
    assert (got["type"], got["step"], got["full_power_point"]) == ("Concentration", 1, None)


def test_covered_icon_is_unread_not_no_stance():
    img = _screen("exampreservation", 1, 5)
    img[228:300, 10:78] = 200
    got = stance.read_stance(img)
    assert (got["type"], got["step"], got["full_power_point"]) == (None, None, 5)


@pytest.mark.parametrize("key", ["examcardplayaggressive", "examreview", "examlessonbuff", "examparameterbuff"])
def test_other_plans_have_no_stance(key):
    """センス / ロジック 的第一格是普通状态、没有全力値那一条：整项 None。"""
    img = np.full((1280, 720, 3), BG["dark"], np.uint8)
    _icon(img, key, (250, 175, 20))
    _text(img, "34", 78, 277, 17)
    assert stance.read_stance(img) is None


def test_status_column_first_slot_follows_stance():
    entries = [
        {"slot": 0, "kind": "enchant", "name": "別の卡", "value": None},
        {"slot": 1, "kind": "status", "key": "x"},
    ]
    got = stance.merge_slot(entries, stance.read_stance(_screen("examconcentration", 2, 7)))
    assert got[0]["type"] == "ProduceExamEffectType_ExamConcentration" and got[0]["value"] == 2
    assert got[0]["kind"] == "status" and got[1] == entries[1]
    assert stance.merge_slot(entries, None) == entries


# ---------------------------------------------------------------- 观测 → BattleState → UIObs
def test_stance_reaches_battle_state():
    from hiro.brain.state import BattleState, ExamMemory, exam_kwargs
    from hiro.contracts import GameState
    from hiro.loop.reduce import reduce
    from hiro.vision.observe import observation

    raw = {
        "stance": {"type": "FullPower", "step": 1, "full_power_point": 4, "score": 0.9},
        "statuses": [],
        "status": {},
    }
    obs = observation(0, time.time(), "HIF_EXAM", raw, area="produce")
    assert not obs.problems(strict=True)
    st = reduce(GameState(), obs)
    state = BattleState.build(ExamMemory("r1"), None, **exam_kwargs(st.exam))
    assert state.stance == {"type": "FullPower", "step": 1, "full_power_point": 4}


class _St:
    remaining_turns, score, hp, genki, max_hp, motivation, impression = 5, 100, 20, 3, 30, None, None
    attr, attr_permils, statuses, actions_left, pitem_charges = "Vo", {}, [], 1, None

    def __init__(self, stance_=None):
        self.hand, self.drinks, self.stance = [], [], stance_


class _Mem:
    def __init__(self, turn):
        self.turn = turn


def _run(reads, plan=4):
    """reads：[(回合, 画面读到的架势)] → 每步的 UIObs。"""
    t = ScreenTracker([("p_card-a", 0)], trend=("Vo", "Da", "Vi"))
    ex, out = exam_fields("r1", idol=None, plan=plan), []
    for turn, r in reads:
        st, mem = _St(r), _Mem(turn)
        t.observe(st, mem)
        out.append(from_screen(st, mem, ["skip"], t, ex)[0])
    return out


def _r(kind, step, fp):
    return {"type": kind, "step": step, "full_power_point": fp}


def _fp(obs):
    return [x for x in obs["status"] if x[0] == "full_power_point"]


def test_uiobs_gets_stance_and_points():
    a, b = _run([(1, _r("Concentration", 2, 7)), (1, _r(None, 0, 0))])
    assert a["stance"] == ["Concentration", 2] and _fp(a) == [["full_power_point", 7.0, -1]]
    assert b["stance"] == [None, 0] and _fp(b) == []  # 真的没有架势：不沿用；0 层不写（和引擎转出的一致）


def test_uiobs_unread_keeps_last(caplog):
    caplog.set_level("INFO")
    _a, b, c = _run([(1, _r("Preservation", 2, 6)), (1, None), (2, _r(None, None, 8))])
    assert b["stance"] == c["stance"] == ["Preservation", 2]
    assert _fp(b)[0][1] == 6 and _fp(c)[0][1] == 8
    assert sum("架势" in r.message for r in caplog.records) == 2  # 每次沿用都留日志


def test_uiobs_unread_step_uses_last_of_same_stance():
    _a, b = _run([(1, _r("Concentration", 2, 6)), (1, _r("Concentration", None, 6))])
    assert b["stance"] == ["Concentration", 2]
    (c,) = _run([(1, _r("Concentration", None, 6))])
    assert c["stance"] == ["Concentration", 1]


def test_uiobs_full_power_does_not_carry_into_next_turn():
    """全力 只到回合结束：换了回合又没读到时不沿用。"""
    _a, b, c = _run([(1, _r("FullPower", 1, 2)), (1, None), (2, None)])
    assert b["stance"] == ["FullPower", 1] and c["stance"] == [None, 0]


@pytest.mark.parametrize("plan", [2, 3])
def test_uiobs_other_plans_unchanged(plan, caplog):
    caplog.set_level("INFO")
    (a, b) = _run([(1, None), (1, _r("FullPower", 1, 5))], plan=plan)  # 读错成架势也不写进 センス / ロジック
    assert a["stance"] == b["stance"] == [None, 0] and _fp(a) == _fp(b) == []
    assert not any("架势" in r.message for r in caplog.records)


@pytest.mark.parametrize("plan_type, attr", [("Plan1", "SENSE"), ("Plan2", "LOGIC"), ("Plan3", "ANOMALY")])
def test_plan_numbers_match_live_exam_fields(monkeypatch, plan_type, attr):
    """实机 exam.plan 来自 advisor._plan_number（アノマリー = 4）。编号对不上时架势永远写不进去，别的测试看不出来。"""
    import sys
    from types import ModuleType, SimpleNamespace

    from hiro.bench_bridge import advisor, screen

    fake = ModuleType("gakumas_exam.catalog")
    fake.Catalog = lambda: SimpleNamespace(
        one=lambda *_: {"planType": f"ProducePlanType_{plan_type}"}, db=SimpleNamespace(close=lambda: None)
    )
    monkeypatch.setitem(sys.modules, "gakumas_exam", ModuleType("gakumas_exam"))
    monkeypatch.setitem(sys.modules, "gakumas_exam.catalog", fake)
    assert advisor._plan_number("i_card-x") == getattr(screen, attr)


@pytest.mark.parametrize("plan", [0, None])
def test_uiobs_unknown_plan_follows_the_screen(plan, caplog):
    """偶像之路 plan 恒为 0：读到过架势就按 アノマリー，一直没读到就不写也不留日志。"""
    caplog.set_level("INFO")
    a, b, c = _run([(1, None), (1, _r("Preservation", 2, 6)), (1, None)], plan=plan)
    assert a["stance"] == [None, 0] and b["stance"] == c["stance"] == ["Preservation", 2]
    assert _fp(c)[0][1] == 6 and sum("架势" in r.message for r in caplog.records) == 1


# ---------------------------------------------------------------- 独立审查提出的几种情况
def test_live_path_does_not_pass_stale_stance():
    """主循环合并时 None 不清空旧值；实机从 screen_fields 取数，只收本帧读到的，整项没读到（气泡盖住）时 BattleState 里就是 None。"""
    from hiro.brain.state import ExamMemory
    from hiro.contracts import GameState
    from hiro.defaults.exam_state import screen_fields, screen_state
    from hiro.loop.reduce import reduce
    from hiro.vision.observe import observation

    class _Session:
        def __init__(self):
            self.state, self.seq = GameState(), 0

        def observe(self, *, scene, area, img, fields):
            self.seq += 1
            obs = observation(self.seq, time.time(), scene, fields, area=area)
            self.state = reduce(self.state, obs)
            return obs

    session, mem = _Session(), ExamMemory("r1")
    t = ScreenTracker([("p_card-a", 0)], trend=("Vo", "Da", "Vi"))
    out = []
    for remaining, read in ((5, _r("FullPower", 1, 13)), (5, None), (4, None)):
        raw = {"remaining_turns": remaining, "stance": read, "statuses": [], "status": {}, "hand": [], "drinks": []}
        st = screen_state(mem, None, screen_fields(raw, session))
        assert st.stance == read
        t.observe(st, mem)
        out.append(from_screen(st, mem, ["skip"], t, exam_fields("r1", idol=None, plan=4))[0]["stance"])
    assert session.state.exam["stance"]["type"] == "FullPower"  # 合并后的状态确实留着旧值
    assert out == [["FullPower", 1], ["FullPower", 1], [None, 0]]


def test_unread_points_are_logged(caplog):
    caplog.set_level("INFO")
    a, b = _run([(1, _r("Preservation", 1, 6)), (1, _r("Concentration", 1, None))])
    assert _fp(a)[0][1] == _fp(b)[0][1] == 6
    assert sum("全力値没读到" in r.message for r in caplog.records) == 1


def test_unread_icon_drops_the_first_slot():
    """有全力値那一条、架势图标没读到：第一格不能留着状态栏配的卡牌效果（会被当成持续效果记上）。"""
    entries = [{"slot": 0, "kind": "enchant", "name": "あのときの約束"}, {"slot": 1, "kind": "status", "key": "x"}]
    unread = {"type": None, "step": None, "full_power_point": 5, "key": None, "score": None}
    assert stance.merge_slot(entries, unread) == entries[1:]


@pytest.mark.parametrize(
    "plan, read, engine, want, points",
    [
        (4, _r("Concentration", None, 7), ["Concentration", 2], ["Concentration", 2], 7),  # 段数没读到：留引擎的
        (4, _r("Concentration", None, 7), ["Preservation", 2], ["Concentration", 1], 7),
        (4, _r("Preservation", 2, None), [None, 0], ["Preservation", 2], 3),
        (4, _r(None, 0, 0), ["FullPower", 1], [None, 0], None),
        (4, None, ["FullPower", 1], ["FullPower", 1], 3),
        (2, _r("FullPower", 1, 9), [None, 0], [None, 0], 3),  # センス 上读错：不写
    ],
)
def test_overlay_on_engine_state(plan, read, engine, want, points):
    from hiro.bench_bridge.advisor import _overlay_screen

    t = ScreenTracker([], trend=("Vo", "Da", "Vi"))
    st, mem = _St(read), _Mem(1)
    t.observe(st, mem)
    screen = from_screen(st, mem, ["skip"], t, exam_fields("r1", idol=None, plan=plan))[0]
    eng = {**screen, "stance": engine, "status": [["full_power_point", 3.0, -1]]}
    got = _overlay_screen(eng, screen, st)
    assert got["stance"] == want
    assert _fp(got) == ([["full_power_point", float(points), -1]] if points else [])


def test_region_cache_rereads_changed_points():
    from hiro.vision.region_cache import RegionCache, cached

    cache, (x1, y1, x2, y2) = RegionCache(), stance.REGION
    got = []
    for points in (5, 5, 6):
        img = _screen("examfullpower", None, points)
        r = cached(cache, "stance", img[y1:y2, x1:x2], lambda img=img: stance.read_stance(img))
        got.append(r["full_power_point"])
    assert got == [5, 5, 6]
