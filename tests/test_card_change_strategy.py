"""HifCore.on_skill_card_change：按决策的 card_id 换出；决策取消时传 cancel；阶段 1 重读后仍没有候选时换入第 0 张。"""

from hiro.brain.deciders import ProduceDeciders
from hiro.brain.state import CAMPUS_HIRO
from hiro.contracts import Action, ActionKind, ExecutionResult, GameState
from hiro.produce.hif import HifCore

import pytest

DAYDREAM, HIGH, BASIC = "p_card-02-act-1_037", "p_card-00-men-2_014", "p_card-02-act-0_037"


class StubSession:
    def __init__(self, fields_by_page):
        self.fields_by_page, self.state, self.records, self.notes = fields_by_page, GameState(), [], []

    def observe(self, scene, **_):
        self.state = GameState(page_fields=dict(self.fields_by_page.get(scene, {})))
        return scene

    def verify(self, action, *, page_before, **_):
        return ExecutionResult(action=action, ok=True, page_before=page_before)

    def record(self, obs, **kw):
        self.records.append((obs, kw))

    def note(self, text):
        self.notes.append(text)


_CTX: list = []  # 最近建的 StubCtx：换卡执行器（card_ops.change_stage1 / 2）的替身把调用记到它上面


@pytest.fixture(autouse=True)
def _route_card_ops(monkeypatch):
    from hiro.produce import card_ops

    monkeypatch.setattr(card_ops, "change_stage1", lambda _self, index, **kw: _CTX[-1].commit_stage1(index, **kw))
    monkeypatch.setattr(card_ops, "change_stage2", lambda _self, index, **kw: _CTX[-1].commit_stage2(index, **kw))
    yield
    _CTX.clear()


class StubCtx:
    def __init__(self, stage):
        self.stage, self.calls = stage, []
        _CTX.append(self)

    def commit_stage1(self, index, x=None):
        self.calls.append(("s1", index))
        self.stage1_x = x
        return True

    def commit_stage2(self, index, card_id=None, cancel=False, remove_index=None, remove_upgrade=None):
        self.calls.append(("s2", card_id, cancel))
        self.stage2_args = (remove_index, remove_upgrade)
        return not cancel


def _strategy(fields):
    st = HifCore.__new__(HifCore)
    st.s = StubSession(fields)
    st.deciders = ProduceDeciders(CAMPUS_HIRO, None, change_controlled=True)
    return st


def test_change_removes_decided_card_not_slot0():
    grid = [
        {"index": 0, "card_id": DAYDREAM, "upgrade": 1},
        {"index": 1, "card_id": HIGH, "upgrade": 0},
        {"index": 2, "card_id": BASIC, "upgrade": 0},
    ]
    st, ctx = _strategy({"SKILL_CARD_CHANGE_2": {"cards": grid}}), StubCtx(stage=1)
    st.CHANGE1_DECIDE_RETRIES = 0  # 本用例测「一直读不到候选」：不重读
    st.on_skill_card_change(ctx)
    assert ctx.calls[0] == ("s1", 0)  # 阶段 1 候选未识别 → 第 0 张
    assert ctx.calls[1] == (
        "s2",
        HIGH,
        False,
    )  # 冲突卡先换出（用户 2026-11-03：冲突牌 > 初始卡），デイドリーミング 不动
    assert ctx.stage2_args == (
        1,
        0,
    )  # 决策的格子序号 / 强化次数一起交给阶段 2（第十九局：同名卡多张时只按 card_id 点错了）
    assert len(st.s.records) == 2 and all(kw["execution"].ok for _, kw in st.s.records)


def test_change_cancels_when_deck_unread():
    st, ctx = _strategy({}), StubCtx(stage=2)
    st.CHANGE_OBSERVE_TRIES = 1
    st.on_skill_card_change(ctx)
    assert ctx.calls == [("s2", None, True)]
    assert st.s.records[0][1]["decision"].action.kind is ActionKind.CHANGE_CARD


def test_change_cancel_then_return_forces_lowest_value():
    """取消后又回到换卡页（阶段 1 无取消键，main8 死循环）：按 choose_card_to_change 换出价值最低的非保护卡；没有可换的才停下。"""
    from hiro.produce.hif import UnhandledPage

    import pytest

    grid = [{"index": 0, "card_id": DAYDREAM, "upgrade": 1}, {"index": 1, "card_id": BASIC, "upgrade": 0}]
    st = _strategy({"SKILL_CARD_CHANGE_2": {"cards": grid}})
    st.CHANGE_OBSERVE_TRIES = 1
    st.s.recover = lambda *a: None
    st.deciders.decide = lambda page, state, **kw: __import__("hiro.contracts", fromlist=["Decision"]).Decision(
        __import__("hiro.contracts", fromlist=["Action"]).Action(ActionKind.CHANGE_CARD, {"cancel": True}),
        "不换",
        "rule",
        0.7,
    )
    ctx = StubCtx(stage=2)
    st.on_skill_card_change(ctx)
    st.on_skill_card_change(ctx)
    assert ctx.calls == [("s2", None, True), ("s2", BASIC, False)]
    st2 = _strategy({"SKILL_CARD_CHANGE_2": {"cards": [{"index": 0, "card_id": DAYDREAM, "upgrade": 1}]}})
    st2.CHANGE_OBSERVE_TRIES = 1
    st2.s.recover = lambda *a: None
    st2.deciders.decide = st.deciders.decide
    st2._change_cancels = 1
    with pytest.raises(UnhandledPage):
        st2.on_skill_card_change(StubCtx(stage=2))


def test_stage1_pick_passes_candidate_center():
    """决策的候选序号是识别 candidates 的序号，执行按卡面中心 x 找那一列的角标（不按序号数列）：
    识别多读一张时序号和列对不上（qualify6 r2 #29：#3 せのびの魔法 在第 2 列）；候选 4 张时列位置和 3 张不同（12-09 job 2cf0）。"""
    cands = [{"index": 0, "center": [223, 899]}, {"index": 1, "center": [310, 860]}, {"index": 2, "center": [362, 899]},
             {"index": 3, "center": [500, 898]}]  # fmt: skip
    st = _strategy({"SKILL_CARD_CHANGE_1": {"candidates": cands}})
    st.s.observe("SKILL_CARD_CHANGE_1")
    assert st._stage1_x(3) == 500 and st._stage1_x(0) == 223 and st._stage1_x(7) is None


def test_stage1_rereads_until_candidates_reach_state():
    """换卡页第一帧：状态还是上一页（候选没进状态），决策器回 Wait；再读一帧候选到了，就按价值选，不盲换第 0 张
    （Windows 第二局两次、Mac A5b 一次，2026-11-06）。"""
    cands = [{"index": 0, "card_id": BASIC, "upgrade": 0}, {"index": 1, "card_id": BASIC, "upgrade": 0},
             {"index": 2, "card_id": DAYDREAM, "upgrade": 1}]  # fmt: skip
    st, ctx = _strategy({}), StubCtx(stage=1)
    st.CHANGE1_DECIDE_WAIT = 0
    st.CHANGE_OBSERVE_TRIES = 1
    seen = []

    def observe(scene, **_):
        seen.append(scene)
        first_frame = scene == "SKILL_CARD_CHANGE_1" and seen.count(scene) == 1
        st.s.state = GameState(
            page_fields={} if first_frame else ({"candidates": cands} if scene == "SKILL_CARD_CHANGE_1" else {})
        )
        return scene

    st.s.observe = observe
    st.on_skill_card_change(ctx)
    assert seen.count("SKILL_CARD_CHANGE_1") == 3  # 第一帧拿不到，重读一帧；再读一帧核对候选两帧一致（mainz3 r3 04:21）
    assert ctx.calls[0] == ("s1", 2)  # 按价值选 デイドリーミング，不是第 0 张
    assert ctx.stage1_x is None  # 这组候选没有卡面中心：按序号找列


def test_stage1_click_uses_picked_candidate_center():
    """复审 #5：决策选的那张有卡面中心时，执行按中心 x 找角标（12-09 job 2cf0：4 张候选，列位置和 3 张不同）。"""
    cands = [{"index": 0, "card_id": BASIC, "upgrade": 0, "center": [153, 899]},
             {"index": 1, "card_id": BASIC, "upgrade": 0, "center": [292, 899]},
             {"index": 2, "card_id": BASIC, "upgrade": 0, "center": [430, 898]},
             {"index": 3, "card_id": DAYDREAM, "upgrade": 1, "center": [569, 899]}]  # fmt: skip
    st, ctx = _strategy({"SKILL_CARD_CHANGE_1": {"candidates": cands}}), StubCtx(stage=1)
    st.CHANGE1_DECIDE_WAIT = 0
    st.CHANGE_OBSERVE_TRIES = 1
    st.on_skill_card_change(ctx)
    assert ctx.calls[0] == ("s1", 3) and ctx.stage1_x == 569


def test_change_pick_by_cull():
    """换入按删卡顺序挑（最晚才会被删的），不挑冲突牌（Win2 seq19：止められない想い vs 気まぐれハート；用户 11-11 定为一直开）。"""
    from hiro.brain import deciders as D

    cands = [{"index": 0, "card_id": "p_card-02-men-2_056", "upgrade": 0, "name": "止められない想い"},
             {"index": 1, "card_id": "p_card-02-men-3_043", "upgrade": 0, "name": "トキメキ"},
             {"index": 2, "card_id": "p_card-02-men-2_100", "upgrade": 0, "name": "気まぐれハート"}]  # fmt: skip
    state = GameState(page_fields={"candidates": cands}, produce={"mode": "produce-008"})
    on = ProduceDeciders(CAMPUS_HIRO, None, change_controlled=True).change_pick(state).action.args["pick_index"]
    keys = {c["index"]: D.cull_key(c["card_id"], 0, finals=True) for c in cands}
    assert on == max(keys, key=keys.get) and on != 1  # 最晚才会被删的；不挑冲突牌 トキメキ


def test_forced_change_falls_back_to_ledger_when_screen_all_protected():
    """DMM mainz3（11-18 03:34，窗口 559x993）：牌组 22 张，换卡对话框整副拼接不可信只留第一屏 12 张，全是核心 / 保护卡；
    取消后绕回换卡页，「没有可换出的非保护卡」停机。一屏里挑不出时按牌组账本挑价值最低的非保护卡，执行按 card_id 翻屏找。"""

    class LedgerSession(StubSession):
        def observe(self, scene, **_):
            self.state = GameState(page_fields=dict(self.fields_by_page.get(scene, {})),
                                   produce={"deck": [{"card_id": DAYDREAM, "upgrade": 1}, {"card_id": BASIC, "upgrade": 0}]})  # fmt: skip
            return scene

    st = _strategy({})
    st.s = LedgerSession(
        {"SKILL_CARD_CHANGE_2": {"cards": [{"index": 0, "card_id": DAYDREAM, "upgrade": 1}], "deck_complete": False}}
    )
    st.CHANGE_OBSERVE_TRIES = 1
    st.s.recover = lambda *a: None
    st.deciders.decide = lambda page, state, **kw: __import__("hiro.contracts", fromlist=["Decision"]).Decision(
        Action(ActionKind.CHANGE_CARD, {"cancel": True}), "不换", "rule", 0.7
    )
    st._change_cancels = 1
    ctx = StubCtx(stage=2)
    st.on_skill_card_change(ctx)
    assert ctx.calls == [("s2", BASIC, False)] and ctx.stage2_args[0] is None  # 按 card_id 翻屏找，不按格子号


def test_forced_change_gives_up_after_repeated_failures():
    """mainz3 r1（11-18 03:47）：强制换出的卡执行侧没点成，每次取消都绕回换卡页，转了 2 分钟。强制换出 CHANGE_FORCED_MAX 次都没换成就停下。"""
    from hiro.produce.hif import UnhandledPage

    import pytest

    st = _strategy({})
    st.s = StubSession(
        {"SKILL_CARD_CHANGE_2": {"cards": [{"index": 0, "card_id": BASIC, "upgrade": 0}], "deck_complete": True}}
    )
    st.CHANGE_OBSERVE_TRIES = 1
    st.s.recover = lambda *a: None
    st.deciders.decide = lambda page, state, **kw: __import__("hiro.contracts", fromlist=["Decision"]).Decision(
        Action(ActionKind.CHANGE_CARD, {"cancel": True}), "不换", "rule", 0.7
    )
    st._change_cancels = 1 + st.CHANGE_FORCED_MAX
    with pytest.raises(UnhandledPage, match="强制换出"):
        st.on_skill_card_change(StubCtx(stage=2))


def test_forced_change_is_recorded_as_change_for_ledger(monkeypatch):
    """mainz3 r3（11-18 04:16）：强制换出 ひなたぼっこ → イメトレ 在游戏里换成了，账本却没记：记录的决策还是「取消」，
    events_from_step 不出 CARD_CHANGE。强制换出做成后，记录的动作改成实际执行的换卡（换出卡的强化次数取执行侧实际点到的那张）。"""
    from hiro.produce import card_ops

    monkeypatch.setattr(card_ops, "LAST_CHANGED", None)  # 测完还原，不影响后面的测试
    st = _strategy({})
    st.s = StubSession(
        {"SKILL_CARD_CHANGE_2": {"cards": [{"index": 0, "card_id": BASIC, "upgrade": 0}], "deck_complete": True}}
    )
    st.CHANGE_OBSERVE_TRIES = 1
    st.s.recover = lambda *a: None
    st.deciders.decide = lambda page, state, **kw: __import__("hiro.contracts", fromlist=["Decision"]).Decision(
        Action(ActionKind.CHANGE_CARD, {"cancel": True}), "不换", "rule", 0.7
    )
    st._change_cancels = 1
    ctx = StubCtx(stage=2)
    real = ctx.commit_stage2

    def commit(index, **kw):
        card_ops.LAST_CHANGED = {"card_id": kw.get("card_id"), "upgrade": 1}
        return real(index, **kw)

    ctx.commit_stage2 = commit
    st.on_skill_card_change(ctx)
    d = st.s.records[-1][1]["decision"]
    assert d.action.kind is ActionKind.CHANGE_CARD and not d.action.args.get("cancel")
    assert d.action.args["remove_card_id"] == BASIC and d.action.args["remove_upgrade"] == 1


@pytest.mark.parametrize("asked, done, left", [(0, 1, [1, 0]), (0, 0, [1, 1]), (1, None, [1, 0])])
def test_ledger_drops_the_copy_actually_changed(monkeypatch, asked, done, left):
    """取消几次后执行侧会放宽、改换强化最低的那张：决策要换 +0、实际换走 +1 时，账本去掉的是 +1。"""
    from hiro.contracts import Decision
    from hiro.loop.events import apply_event, events_from_step
    from hiro.produce import card_ops

    monkeypatch.setattr(card_ops, "LAST_CHANGED", None)
    st = _strategy({})
    st.s = StubSession(
        {"SKILL_CARD_CHANGE_2": {"cards": [{"index": 0, "card_id": BASIC, "upgrade": 0}], "deck_complete": True}}
    )
    st.CHANGE_OBSERVE_TRIES = 1
    act = Action(ActionKind.CHANGE_CARD, {"stage": 2, "remove_card_id": BASIC, "remove_upgrade": asked})
    st.deciders.decide = lambda page, state, **kw: Decision(act, "换", "rule", 0.7)
    ctx = StubCtx(stage=2)
    real = ctx.commit_stage2

    def commit(index, **kw):
        card_ops.LAST_CHANGED = {"card_id": BASIC, "upgrade": done}
        return real(index, **kw)

    ctx.commit_stage2 = commit
    st.on_skill_card_change(ctx)
    did = st.s.records[-1][1]["decision"].action.to_dict()
    state = GameState(produce={"deck": [{"card_id": BASIC, "upgrade": u} for u in (1, 1, 0)]})
    for ev in events_from_step("SKILL_CARD_CHANGE_2", did, True, {}, state.produce, seq=1):
        state = apply_event(state, ev)[0]
    assert [c["upgrade"] for c in state.produce["deck"]] == left


def test_cancel_stays_cancel_in_record():
    st = _strategy({})
    st.s = StubSession(
        {"SKILL_CARD_CHANGE_2": {"cards": [{"index": 0, "card_id": BASIC, "upgrade": 0}], "deck_complete": True}}
    )
    st.CHANGE_OBSERVE_TRIES = 1
    st.s.recover = lambda *a: None
    st.deciders.decide = lambda page, state, **kw: __import__("hiro.contracts", fromlist=["Decision"]).Decision(
        Action(ActionKind.CHANGE_CARD, {"cancel": True}), "不换", "rule", 0.7
    )
    st.on_skill_card_change(StubCtx(stage=2))
    assert st.s.records[-1][1]["decision"].action.args.get("cancel") is True  # 第一次取消：照记取消，不出 CARD_CHANGE


def test_stage1_waits_until_candidates_read_twice_the_same(monkeypatch):
    """mainz3 r3（11-18 04:21）：换卡阶段 1 第一帧把 気まぐれハート 读成 全身全霊（存下的帧重读是对的，读的那一帧在入场动画里），
    决策按 全身全霊 选了第 0 张。候选要连续两帧读得一样才决策；变了就按新读数重新决策。"""
    from hiro.contracts import Decision
    from hiro.produce import hif

    monkeypatch.setattr(hif, "sleep", lambda s: None)
    ZENSHIN, KIMAGURE, LETTER = "p_card-03-act-3_065", "p_card-02-men-2_100", "p_card-02-act-2_047"
    reads = [[ZENSHIN, LETTER], [KIMAGURE, LETTER], [KIMAGURE, LETTER]]

    class SeqSession(StubSession):
        def observe(self, scene, **_):
            if scene == "SKILL_CARD_CHANGE_1":
                ids = reads.pop(0) if len(reads) > 1 else reads[0]
                self.state = GameState(
                    page_fields={
                        "candidates": [{"slot": i, "index": i, "card_id": c, "upgrade": 0} for i, c in enumerate(ids)]
                    }
                )
                return scene
            return super().observe(scene)

    st = _strategy({})
    st.s = SeqSession(
        {"SKILL_CARD_CHANGE_2": {"cards": [{"index": 0, "card_id": BASIC, "upgrade": 0}], "deck_complete": True}}
    )
    st.CHANGE_OBSERVE_TRIES = 1
    st.s.recover = lambda *a: None
    seen = []

    def decide(page, state, **kw):
        if page == "SKILL_CARD_CHANGE_1":
            ids = [c["card_id"] for c in state.page_fields["candidates"]]
            seen.append(ids)
            return Decision(
                Action(ActionKind.CHANGE_CARD, {"stage": 1, "pick_index": 0 if ids[0] == ZENSHIN else 1}),
                "x",
                "rule",
                0.7,
            )
        return Decision(Action(ActionKind.CHANGE_CARD, {"cancel": True}), "不换", "rule", 0.7)

    st.deciders.decide = decide
    ctx = StubCtx(stage=1)
    st.on_skill_card_change(ctx)
    assert ctx.calls[0] == ("s1", 1)  # 按第二、三帧（一致）的读数决策
    assert seen[-1][0] == KIMAGURE


def _missing_rig(grid, decided):
    """决策每次都换出 decided；执行侧对 decided 详情栏核对不上（LAST_MISSING），别的卡照常换成。"""
    from hiro.contracts import Decision
    from hiro.produce import card_ops

    st = _strategy({})
    st.s = StubSession({"SKILL_CARD_CHANGE_2": {"cards": grid, "deck_complete": True}})
    st.CHANGE_OBSERVE_TRIES = 1
    st.s.recover = lambda *a: None
    st.deciders.decide = lambda page, state, **kw: Decision(
        Action(ActionKind.CHANGE_CARD, {"remove_card_id": decided, "remove_upgrade": 1, "remove_index": 3}),
        "换出",
        "rule",
        0.7,
    )
    ctx = StubCtx(stage=2)
    real = ctx.commit_stage2

    def commit(index, **kw):
        card_ops.LAST_MISSING = None
        if kw.get("card_id") == decided:
            ctx.calls.append(("s2", decided, False))
            card_ops.LAST_MISSING = decided
            return False
        return real(index, **kw)

    ctx.commit_stage2 = commit
    return st, ctx


def test_missing_card_not_chosen_again(monkeypatch):
    """12-08 Windows DMM H.I.F 94c3…8f17：牌组账本把第二张 落ち着きの基本+ 读成了 気合十分！（卡面几乎一样），决策每次都换出
    気合十分！，执行侧翻屏、详情栏挨格核对都没有这张，点キャンセル 绕回阶段 1，看门狗停机（5 次续跑都一样）。
    执行侧核对过找不到的卡记下来，下次决策又选它时改换出换卡页上价值最低的非保护卡，写明原因。"""
    ghost = "p_card-00-men-1_005"
    grid = [{"index": 0, "card_id": DAYDREAM, "upgrade": 1}, {"index": 1, "card_id": BASIC, "upgrade": 0}]
    st, ctx = _missing_rig(grid, ghost)
    st.on_skill_card_change(ctx)
    assert ctx.calls == [("s2", ghost, False)] and st._change_missing == {ghost: 1}
    assert st.s.records[-1][1]["execution"].ok is False
    st.on_skill_card_change(ctx)
    assert ctx.calls[-1] == ("s2", BASIC, False)
    d = st.s.records[-1][1]["decision"]
    assert d.action.args["remove_card_id"] == BASIC and st.s.records[-1][1]["execution"].ok
    assert any("找不到" in w and ghost in w for w in d.warnings)


def test_missing_card_and_nothing_else_stops(monkeypatch):
    from hiro.produce.hif import UnhandledPage

    ghost = "p_card-00-men-1_005"
    st, ctx = _missing_rig([{"index": 0, "card_id": DAYDREAM, "upgrade": 1}], ghost)
    st._change_missing, st._change_missing_key = {ghost: 1}, None  # 同一次换卡（step 没变）
    with pytest.raises(UnhandledPage, match="找不到"):
        st.on_skill_card_change(ctx)


def test_too_many_missing_cards_stops(monkeypatch):
    from hiro.produce.hif import UnhandledPage

    ghost = "p_card-00-men-1_005"
    grid = [{"index": 0, "card_id": DAYDREAM, "upgrade": 1}, {"index": 1, "card_id": BASIC, "upgrade": 0}]
    st, ctx = _missing_rig(grid, ghost)
    st._change_missing, st._change_missing_key = {ghost: 1, "p_card-x": 1, "p_card-y": 1}, None
    with pytest.raises(UnhandledPage, match="找不到"):
        st.on_skill_card_change(ctx)


def test_other_stage2_failure_not_marked_missing(monkeypatch):
    """执行侧别的原因没换成（确认框等，LAST_MISSING 没写）：不记成找不到，照旧按决策重试。"""
    from hiro.produce import card_ops

    grid = [{"index": 0, "card_id": DAYDREAM, "upgrade": 1}, {"index": 1, "card_id": BASIC, "upgrade": 0}]
    st, ctx = _missing_rig(grid, "p_card-none")
    ctx.commit_stage2 = lambda index, **kw: (
        (setattr(card_ops, "LAST_MISSING", None), ctx.calls.append(("s2", kw.get("card_id"), False)))[0] or False
    )
    st.on_skill_card_change(ctx)
    assert not getattr(st, "_change_missing", {})


def test_substitute_takes_lowest_cell_index_and_upgrade(monkeypatch):
    """12-08 review：改换出时只给 card_id，执行侧点同名第一格（强化过的那张）；要带上价值最低那一格的格子号 / 强化次数。"""
    ghost = "p_card-00-men-1_005"
    grid = [{"index": 0, "card_id": BASIC, "upgrade": 1}, {"index": 1, "card_id": BASIC, "upgrade": 0},
            {"index": 2, "card_id": DAYDREAM, "upgrade": 1}]  # fmt: skip
    st, ctx = _missing_rig(grid, ghost)
    st.on_skill_card_change(ctx)
    st.on_skill_card_change(ctx)
    assert ctx.calls[-1] == ("s2", BASIC, False) and ctx.stage2_args == (1, 0)
    assert st.s.records[-1][1]["decision"].action.args["remove_upgrade"] == 0


def test_missing_cleared_after_change_and_on_new_day(monkeypatch):
    """12-08 review：找不到的卡只记这一次换卡。换成了清空；换了一天（step 变）也清空，不会把整局互不相干的换卡累计到停机线。"""
    ghost = "p_card-00-men-1_005"
    grid = [{"index": 0, "card_id": DAYDREAM, "upgrade": 1}, {"index": 1, "card_id": BASIC, "upgrade": 0}]
    st, ctx = _missing_rig(grid, ghost)
    st.on_skill_card_change(ctx)
    assert st._change_missing == {ghost: 1}
    st.on_skill_card_change(ctx)  # 改换出 BASIC，换成了
    assert st._change_missing == {}
    st._change_missing = {"p_card-a": 1, "p_card-b": 1, ghost: 1}  # 前几天留下的
    st._change_missing_key = "day-3"

    class Day(StubSession):
        def observe(self, scene, **_):
            self.state = GameState(page_fields=dict(self.fields_by_page.get(scene, {})), produce={"step": "day-9"})
            return scene

    old = st.s
    st.s = Day(old.fields_by_page)
    st.s.recover, st.s.records = old.recover, old.records
    st.on_skill_card_change(ctx)  # 新的一天：不按旧名单停机，照决策试 ghost，找不到再记
    assert ctx.calls[-1] == ("s2", ghost, False) and st._change_missing == {ghost: 1}


def test_new_change_event_forgets_stage2_memory():
    """换到另一次换卡（日期变了）：执行侧的取消次数、看清过的强化次数都清掉；同一次里绕回来不清。"""
    from hiro.produce import card_ops

    ghost = "p_card-00-men-1_005"
    st, ctx = _missing_rig([{"index": 0, "card_id": BASIC, "upgrade": 0}], ghost)
    st.on_skill_card_change(ctx)
    card_ops._STAGE2_CANCELS[(ghost, 1)] = 2
    st.on_skill_card_change(ctx)
    assert card_ops._STAGE2_CANCELS
    st._change_missing_key = "另一天"
    st.on_skill_card_change(ctx)
    assert not card_ops._STAGE2_CANCELS


class LateSession(StubSession):
    """换卡第 2 步读不到卡格（确认框挡着）；事件真的并进牌组。"""

    def __init__(self, deck, left=True):
        super().__init__({})
        self.state, self.left, self.booked = GameState(produce={"deck": deck}), left, []
        self.trace = type("T", (), {"next_seq": staticmethod(lambda: 9)})()

    def observe(self, scene, **_):
        return type("O", (), {"seq": 9})()

    def verify(self, action, *, page_before, **_):
        return ExecutionResult(action=action, ok=self.left, page_before=page_before)

    def recover(self, *a):
        pass

    def emit(self, event):
        from hiro.loop.events import apply_event

        self.booked.append(event.kind)
        self.state = apply_event(self.state, event)[0]


def _late(monkeypatch, unconfirmed, left=True):
    from hiro.loop import events
    from hiro.produce import card_ops

    monkeypatch.setattr(card_ops, "UNCONFIRMED", unconfirmed)
    monkeypatch.setattr(card_ops, "confirm_change_dialog", lambda img, run=None: True)
    monkeypatch.setattr("hiro.produce.hif.device", type("D", (), {"screenshot": staticmethod(lambda: "img")}))
    monkeypatch.setitem(events._CHANGE_IN, "card", (HIGH, 0))  # 第 1 步选中的换入卡
    st = _strategy({})
    st.CHANGE_OBSERVE_TRIES = 1
    st.s = LateSession([{"card_id": BASIC, "upgrade": 1}, {"card_id": BASIC, "upgrade": 0}], left)
    return st


def _deck(st):
    return [(c["card_id"], c["upgrade"]) for c in st.s.state.produce["deck"]]


def test_late_confirm_is_booked_once(monkeypatch):
    """确认框晚弹出、点了「決定」：换出的是上一次选好的那张，换入的是第 1 步选的；框又出现一次也不重复记。"""
    st = _late(monkeypatch, {"card_id": BASIC, "upgrade": 0})
    st.on_skill_card_change(StubCtx(stage=2))
    assert _deck(st) == [(BASIC, 1), (HIGH, 0)] and st.s.state.pending_review == []
    assert st.s.records[-1][1]["execution"].ok
    st.on_skill_card_change(StubCtx(stage=2))
    assert st.s.booked == ["CARD_CHANGE", "UNMODELED_CHANGE"]
    assert _deck(st) == [(BASIC, 1), (HIGH, 0)] and st.s.state.pending_review == ["produce.deck"]


@pytest.mark.parametrize("unconfirmed", [None, {"card_id": BASIC, "upgrade": None}])
def test_late_confirm_of_unknown_card_asks_for_a_deck_review(monkeypatch, unconfirmed):
    """说不准换走的是哪张（中途重启过、强化没读准）：不猜，标成待核对。"""
    st = _late(monkeypatch, unconfirmed)
    st.on_skill_card_change(StubCtx(stage=2))
    assert _deck(st) == [(BASIC, 1), (BASIC, 0)] and st.s.state.pending_review == ["produce.deck"]


def test_late_confirm_that_did_not_leave_the_page_is_not_booked_yet(monkeypatch):
    """点了「決定」画面没走：可能没点上，先只标待核对；下次再点、走了才记，只记一次。"""
    st = _late(monkeypatch, {"card_id": BASIC, "upgrade": 0}, left=False)
    st.on_skill_card_change(StubCtx(stage=2))
    assert _deck(st) == [(BASIC, 1), (BASIC, 0)] and st.s.state.pending_review == ["produce.deck"]
    st.s.left = True
    st.on_skill_card_change(StubCtx(stage=2))
    assert _deck(st) == [(BASIC, 1), (HIGH, 0)] and st.s.booked.count("CARD_CHANGE") == 1


@pytest.mark.parametrize("unconfirmed, page_after, review", [
    ({"card_id": BASIC, "upgrade": 0}, "ACTION_SELECT", True),
    ({"card_id": BASIC, "upgrade": 0}, "SKILL_CARD_CHANGE_1", False),  # 回到第 1 步：没换成
    ({"card_id": BASIC, "upgrade": 0}, "SKILL_CARD_CHANGE_2", False),  # 还在换卡页：确认框会走晚弹出那条路
    (None, "ACTION_SELECT", False),  # 根本没点到「チェンジ」
])  # fmt: skip
def test_change_that_finished_after_the_timeout_asks_for_a_deck_review(monkeypatch, unconfirmed, page_after, review):
    """快到时限才点上「決定」：执行侧报没换成，画面随后自己离开换卡页。多半换成了，标成待核对。"""
    from hiro.contracts import Decision

    st = _late(monkeypatch, None)
    from hiro.produce import card_ops

    monkeypatch.setattr(st.s, "observe", lambda scene, **_: setattr(st.s.state, "page_fields", {"cards": [{"index": 0, "card_id": BASIC, "upgrade": 0}]}) or type("O", (), {"seq": 9})())  # fmt: skip
    monkeypatch.setattr(
        st.s,
        "verify",
        lambda action, *, page_before, **_: ExecutionResult(
            action=action, ok=page_after != page_before, page_before=page_before, page_after=page_after
        ),
    )
    act = Action(ActionKind.CHANGE_CARD, {"stage": 2, "remove_card_id": BASIC, "remove_upgrade": 0})
    st.deciders.decide = lambda page, state, **kw: Decision(act, "换", "rule", 0.7)
    ctx = StubCtx(stage=2)
    ctx.commit_stage2 = lambda index, **kw: setattr(card_ops, "UNCONFIRMED", unconfirmed) or False
    st.on_skill_card_change(ctx)
    assert not st.s.records[-1][1]["execution"].ok
    assert _deck(st) == [(BASIC, 1), (BASIC, 0)] and st.s.state.pending_review == (["produce.deck"] if review else [])


@pytest.mark.parametrize("rerolls, exclude_ok, failures", [(0, False, 0), (3, False, 0), (0, False, 2), (0, True, 0)])
def test_failed_exclusion_records_what_was_actually_done(monkeypatch, tmp_path, rerolls, exclude_ok, failures):
    """20261118-194831 seq 166 等：除去没成、改为拿卡，记录的决策还是 ExcludeCard，账上多一条假的除去、少记拿到的卡。"""
    from types import SimpleNamespace as NS

    import hiro.produce.card_exclude as ce
    import hiro.produce.hif as hif
    import hiro.vision.card_select as cs
    import hiro.vision.extract as ex
    from hiro.contracts import Candidate, Decision, TraceWriter
    from hiro.loop.ledger import picked_cards, steps_of
    from hiro.loop.session import Session

    import numpy as np

    img = np.zeros((1280, 720, 3), np.uint8)
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: img, click=lambda *a: None))
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    monkeypatch.setattr(hif, "_acquire_overlay", lambda frame: None)
    monkeypatch.setattr(hif, "screen_texts", lambda im: [])
    cards = [{"slot": i, "card_id": c, "upgrade": 0} for i, c in enumerate((HIGH, BASIC, DAYDREAM))]
    opts = [NS(card=NS(_id=c["card_id"], name="x", upgrade_count=0, effect_display_text=""), rect=NS(center=NS(x=222, y=937))) for c in cards]  # fmt: skip
    monkeypatch.setattr(cs, "select_card_options", lambda im: opts)
    monkeypatch.setattr(cs, "recommended_index", lambda im, options: None)
    raw = {"options": cards, "rerolls_left": rerolls, "excludes_left": 1}
    monkeypatch.setattr(ex, "extract", lambda page, im: (dict(raw), None))
    monkeypatch.setattr(ce, "exclude_card", lambda k, candidates: ExecutionResult(action=Action.exclude_card(k), ok=exclude_ok, error=None if exclude_ok else "没成"))  # fmt: skip
    monkeypatch.setattr(hif.HifCore, "exclude_failures", failures)
    monkeypatch.setattr(hif.ops, "fast_acquire", lambda center: True)

    st = hif.HifCore.__new__(hif.HifCore)
    take = Candidate(Action.activate_effect(1), 0.5)
    want = Decision(Action.exclude_card(2), "都不要", "rule", 0.9, candidates=[take])
    st.deciders = NS(decide=lambda page, state, **kw: want, picked_musts=set(), farm_picked=None)
    st.rec = NS(log=lambda *a, **k: None)
    st.s = Session(TraceWriter(tmp_path), shoot=lambda: img, classify=lambda: ("SELECT_CARD", "produce"), extract=lambda *a: ({}, 0))  # fmt: skip
    st.s.state.produce = {"deck": []}
    monkeypatch.setattr(st, "_note_fallback", lambda *a: None, raising=False)
    monkeypatch.setattr(st, "_reroll_confirm", lambda d: True, raising=False)
    monkeypatch.setattr(st, "_act", lambda fn, action, **k: (fn(), ExecutionResult(action=action, ok=True))[1], raising=False)  # fmt: skip
    st.on_select_card()

    steps = list(steps_of([st.s.trace.dir]))
    did = [(s["decision"]["action"]["kind"], s["execution"]["ok"]) for s in steps]
    events = [e["kind"] for s in steps for e in s["events"]]
    tried = [] if failures else [("ExcludeCard", exclude_ok)]
    if exclude_ok:
        assert did == tried and events == ["CARD_EXCLUDE"]
    elif rerolls:
        assert did == [*tried, ("Reroll", True)] and events == ["CARD_REROLL"]
    else:
        assert did == [*tried, ("ActivateEffect", True)] and events == ["CARD_ACQUIRE"]
        assert steps[-1]["decision"]["action"]["args"]["pick_indexes"] == [1]
        assert picked_cards(steps) == {BASIC: 1} and [c["card_id"] for c in st.s.state.produce["deck"]] == [BASIC]
    assert want.action.kind is ActionKind.EXCLUDE_CARD  # 决策器给的那份没被改掉
