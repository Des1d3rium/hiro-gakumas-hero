"""hiro.sim.screen_source：不读存档，从画面局面 + 培育记账的牌组合成开局、按执行的动作跟踪、出预演。
「画面」用模拟器自己打的一局（SimGame.state()），牌组用同一份合成开局的牌组。"""

import copy

from hiro.brain.state import CAMPUS_HIRO

import pytest

pytestmark = pytest.mark.sim_master


class _Session:
    def __init__(self, deck):
        self.state = type("S", (), {"produce": {"deck": [{"card_id": c, "upgrade": u} for c, u in deck]}})()
        self.notes = []

    def note(self, t):
        self.notes.append(t)


def _truth():
    from hiro.brain.battle import BattleBrain
    from hiro.sim import interval as iv
    from hiro.sim import resource as rv
    from hiro.sim.env import SimGame

    deck = list(rv.REFERENCE_DECK)
    setup, _ = rv.setup_for("r1", deck=deck, drinks=[], hp=30, max_hp=33, permil=None)
    game = SimGame(iv._env(setup, seed=7), "r1", CAMPUS_HIRO)
    game.memory = BattleBrain(CAMPUS_HIRO, None).new_memory("r1")
    return deck, game


def test_tracks_and_previews_along_a_sim_game():
    from hiro.contracts import Action
    from hiro.sim.screen_source import SimScreenExamStateSource

    deck, truth = _truth()
    src = SimScreenExamStateSource()
    src.begin({"exam": "r1", "profile": CAMPUS_HIRO, "session": _Session(deck)})
    mem = copy.deepcopy(truth.memory)
    with_preview = 0
    for _ in range(12):
        if truth.ended:
            break
        state = truth.state()  # 「画面」读数
        src.game = None
        src.screen_drinks = [d.drink_id for d in state.drinks]
        src._sync(state, mem)
        assert src.game is not None, src.lost
        pv = src.previews(state)
        if pv:
            with_preview += 1
            legal = set(state.legal_actions())
            assert all(p.action.legal_key() in legal for p in pv)
        legal = state.legal_actions()
        act = next((a for a in legal if a.startswith("play:")), "skip")
        slot = int(act.split(":")[1]) if act != "skip" else None
        truth.step({"kind": "play", "id": truth._hand[slot]} if slot is not None else {"kind": "end_turn"})
        src.executed(Action.from_legal(act), None)
    assert with_preview >= 8
    assert src.stats["lost"] == 0


def test_rounds_switch(monkeypatch):
    from hiro.sim import screen_source as ss

    monkeypatch.setattr(ss, "ROUNDS", ("r2",))
    src = ss.SimScreenExamStateSource()
    src.begin({"exam": "r1", "profile": CAMPUS_HIRO})
    assert src.label is None  # R1 不给预演
    src.begin({"exam": "r2", "profile": CAMPUS_HIRO})
    assert src.label == "r2"


def test_basic_card_budget_resets_per_exam():
    """「一场最多加 6 张」基础类卡按场算：每次 begin（新一场考试、再挑戦）清零，不跨场累计（DMM 实机：R2 第 3 次再挑戦时
    画面上的 距離感の基本 加不进合成牌组，「重建失败…在模拟器里找不到」，这一场后面都给不出预演）。"""
    from hiro.sim.screen_source import SimScreenExamStateSource

    src = SimScreenExamStateSource()
    src.begin({"exam": "r2"})
    src._added = 6
    src.setup = object()
    src.begin({"exam": "r2"})
    assert src._added == 0 and src.setup is None


def test_tracking_never_errors_on_random_effects(monkeypatch):
    """dmmt1 R1：跟踪 99 次 sim_error、核对通过 0 次。按画面重放随机效果时给 env.rng 赋新对象，
    新引擎（gakumas_exam，Python / Rust 都是）的 rng 是只读属性，只能改 rng.state。"""
    from hiro.contracts import Action
    from hiro.sim import track
    from hiro.sim.screen_source import SimScreenExamStateSource

    reasons = []
    real = track.SimTracker.sync

    def spy(self, screen):
        r = real(self, screen)
        reasons.append((r.reason, (r.notes or [""])[-1]))
        return r

    monkeypatch.setattr(track.SimTracker, "sync", spy)
    deck, truth = _truth()
    src = SimScreenExamStateSource()
    src.begin({"exam": "r1", "profile": CAMPUS_HIRO, "session": _Session(deck)})
    mem = copy.deepcopy(truth.memory)
    for _ in range(30):
        if truth.ended:
            break
        state = truth.state()
        src.game = None
        src.screen_drinks = [d.drink_id for d in state.drinks]
        src._sync(state, mem)
        legal = state.legal_actions()
        act = next((a for a in legal if a.startswith("play:")), "skip")
        slot = int(act.split(":")[1]) if act != "skip" else None
        truth.step({"kind": "play", "id": truth._hand[slot]} if slot is not None else {"kind": "end_turn"})
        src.executed(Action.from_legal(act), None)
    assert not [r for r in reasons if r[0] == "sim_error"], reasons


SLEEPY = "p_card-00-acc-0_002"


def _needs_new_card():
    rs = pytest.importorskip("gakumas_exam_rs")
    if not hasattr(getattr(rs, "Exam", object), "new_card"):
        pytest.skip("Rust 后端没有 new_card")


def test_card_missing_from_ledger_is_caught_not_lost():
    """DMM mainverify2（11-17）：支援事件给的「頭上に注意！」没进牌组账本，R1 T1 起手就有它 → 「画面上的 … 在模拟器里找不到」，
    搜索整场退回 UINet。账本少的卡出现在手牌时按画面新建一张接住，跟踪不丢。"""
    _needs_new_card()
    from hiro.contracts import Action
    from hiro.sim.screen_source import SimScreenExamStateSource

    deck, truth = _truth()
    first = truth.state()
    ids = [c[0] for c in deck]
    gone = next(c.card_id for c in first.hand if ids.count(c.card_id) == 1)  # 起手里牌组只有一张的卡
    ledger = [c for c in deck if c[0] != gone]  # 账本漏了它
    src = SimScreenExamStateSource()
    src.begin({"exam": "r1", "profile": CAMPUS_HIRO, "session": _Session(ledger)})
    mem = copy.deepcopy(truth.memory)
    for _ in range(6):
        if truth.ended:
            break
        state = truth.state()
        src.game = None
        src.screen_drinks = [d.drink_id for d in state.drinks]
        src._sync(state, mem)
        assert src.game is not None, src.lost
        legal = state.legal_actions()
        act = next((a for a in legal if a.startswith("play:")), "skip")
        slot = int(act.split(":")[1]) if act != "skip" else None
        truth.step({"kind": "play", "id": truth._hand[slot]} if slot is not None else {"kind": "end_turn"})
        src.executed(Action.from_legal(act), None)
    assert src.stats["lost"] == 0


def test_second_generated_sleepy_keeps_the_first():
    """DMM mainverify2 R1 T7（11-17）：引擎里已有一张考试中生成的 眠気（不在合成牌组），画面手牌两张 眠気。原来 _add_basic 把缺的一张
    加进合成牌组、从开局重新编译，引擎里生成的那张跟着旧局面丢了，重建还是缺一张。要在当前局面上新建，保留已有的那张。"""
    _needs_new_card()
    from hiro.sim.screen_source import SimScreenExamStateSource

    deck, truth = _truth()
    src = SimScreenExamStateSource()
    src.begin({"exam": "r1", "profile": CAMPUS_HIRO, "session": _Session(deck)})
    mem = copy.deepcopy(truth.memory)
    state = truth.state()
    src.screen_drinks = [d.drink_id for d in state.drinks]
    src._sync(state, mem)
    assert src.game is not None
    rx = src.tracker.game.env.rx
    g = rx.new_card(SLEEPY, 0)  # 考试中效果塞进山札的那张（合成牌组里没有）
    rx.set_zone("deck", list(rx.zone("deck")) + [g])
    screen = copy.deepcopy(state)
    screen.hand[0].card_id, screen.hand[0].upgrade = SLEEPY, 0
    screen.hand[1].card_id, screen.hand[1].upgrade = SLEEPY, 0
    src.game = None
    src._sync(screen, mem)
    assert src.game is not None, src.lost
    hand = [src.game.env.rx.card_info(i)[0] for i in src.game.env.zones["hand"]]
    assert hand.count(SLEEPY) == 2, hand


@pytest.mark.parametrize("on", [False, True])
def test_r2_ouenbou_pool_fill_swaps_placeholder(monkeypatch, on):
    """mainz4 R2 复盘③（协调 11-18）：HIRO_SIM_OUENBOU_POOL=1 时 R2 応援棒按広的真实卡池（やる気流派）补；画面露出的基础卡在引擎里不够时
    换掉一张还没露面的占位卡，牌组总数保持 22。缺省开；0 关掉是旧轮换：补的卡对不上，露出的卡只能新建，引擎牌组越补越多。"""
    _needs_new_card()
    from hiro.sim import interval as iv
    from hiro.sim import resource as rv
    from hiro.sim.screen_source import SimScreenExamStateSource

    if on:
        monkeypatch.delenv("HIRO_SIM_OUENBOU_POOL", raising=False)  # 缺省开（协调 11-18）
    else:
        monkeypatch.setenv("HIRO_SIM_OUENBOU_POOL", "0")
    deck = (list(rv.REFERENCE_DECK) * 2)[:17]
    SHIGUSA = "p_card-02-act-0_038"  # 仕草の基本（卡池里有、旧轮换前 5 张没有；新补法只补 1 张）
    from hiro.brain.battle import BattleBrain
    from hiro.sim.env import SimGame

    setup, _ = rv.setup_for("r2", deck=deck, drinks=[], hp=20, max_hp=33, permil=None)
    truth = SimGame(iv._env(setup, seed=7), "r2", CAMPUS_HIRO)
    truth.memory = BattleBrain(CAMPUS_HIRO, None).new_memory("r2")
    src = SimScreenExamStateSource()
    src.begin({"exam": "r2", "profile": CAMPUS_HIRO, "session": _Session(deck)})
    mem = copy.deepcopy(truth.memory)
    state = truth.state()
    src.screen_drinks = []
    src._sync(state, mem)
    assert src.game is not None, src.lost
    screen = copy.deepcopy(state)
    for c in screen.hand[:2]:  # 画面上露出两张 仕草の基本
        c.card_id, c.upgrade = SHIGUSA, 0
    src.game = None
    src._sync(screen, mem)
    assert src.game is not None, src.lost
    env = src.game.env
    total = sum(len(env.zones[z]) for z in ("hand", "deck", "grave", "lost"))
    hand = [env.rx.card_info(i)[0] for i in env.zones["hand"]]
    assert hand.count(SHIGUSA) == 2
    assert SHIGUSA not in [c for c, _ in iv.ouenbou_fill(deck)[17:]]  # 旧轮换前 5 张没有 仕草
    assert total == (22 if on else 24)  # 关掉时两张都只能新建，22 + 2


def test_unique_item_fallback_when_ledger_empty(monkeypatch):
    """mainz4（11-18）：P 道具账本为空时合成开局把模板道具全清掉，引擎里没有固有道具。HIRO_SIM_UNIQUE_ITEM=1 时只放偶像卡的固有道具
    （IdolCard.beforeProduceItemId），也可以直接写道具 id；缺省开（协调 11-18），0 关。"""
    from hiro.sim import screen_source as ss

    src = ss.SimScreenExamStateSource()
    src.begin({"exam": "r2", "profile": CAMPUS_HIRO, "session": _Session([("p_card-02-men-1_031", 0)])})
    monkeypatch.setenv("HIRO_FORMATION_PLAN", "off")
    monkeypatch.setenv("HIRO_SIM_UNIQUE_ITEM", "0")
    assert src._run_loadout()[0]["items"] == ()
    monkeypatch.delenv("HIRO_SIM_UNIQUE_ITEM", raising=False)  # 缺省开
    run, notes = src._run_loadout()
    assert run["items"] == ("pitem_02-3-076-0",) and any("固有道具" in n for n in notes)
    monkeypatch.setenv("HIRO_SIM_UNIQUE_ITEM", "pitem_02-3-076-1")
    assert src._run_loadout()[0]["items"] == ("pitem_02-3-076-1",)


def _follow(src, truth, mem, *, steps=40, prefer=(), before=None):
    """「画面」照着 truth 走，src 跟踪；prefer 里的卡有就先打。返回每一步 (画面剩余回合, src 的局面)。"""
    from hiro.contracts import Action

    out = []
    for n in range(steps):
        if truth.ended:
            break
        if before is not None:
            before(n, truth)
        state = truth.state()
        src.game = None
        src.screen_drinks = [d.drink_id for d in state.drinks]
        src._sync(state, mem)
        out.append((state, src.game))
        plays = [a for a in state.legal_actions() if a.startswith("play:")]
        want = [a for a in plays if state.hand[int(a.split(":")[1])].card_id in prefer]
        act = (want or plays or ["skip"])[0]
        truth.step(
            {"kind": "play", "id": truth._hand[int(act.split(":")[1])]} if act != "skip" else {"kind": "end_turn"}
        )
        src.executed(Action.from_legal(act), None)
    return out


def _source(deck, exam=None):
    from hiro.sim.screen_source import SimScreenExamStateSource

    ses = _Session(deck)
    ses.state.exam = exam
    src = SimScreenExamStateSource()
    src.begin({"exam": "r1", "profile": CAMPUS_HIRO, "session": ses})
    return src


STAR = "p_card-02-men-3_002"  # 私がスター：ターン追加+1


def test_extra_turn_keeps_tracking_to_the_end(monkeypatch):
    """12-25 本战 R1：打出「私がスター+」后画面剩余回合含「+1」（hiro.vision.hif._with_extra），跟踪却把追加回合减掉，之后每一步都
    「对不上（remaining）」、越重建越靠后，最后 2 回合「重建失败：ended」不能搜索。"""
    from hiro.sim import track

    reasons = []
    real = track.SimTracker.sync

    def spy(self, screen):
        r = real(self, screen)
        reasons.append(r.reason)
        return r

    monkeypatch.setattr(track.SimTracker, "sync", spy)
    deck, truth = _truth()
    src = _source(deck)
    seen = _follow(src, truth, copy.deepcopy(truth.memory), prefer=(STAR,))
    assert truth.ended and truth.env.extra_turns_added >= 1  # 真的打出了追加回合
    assert src.stats["lost"] == 0 and "remaining" not in reasons
    for state, game in seen:
        assert len(game.env.turns) - game.env.turn == state.remaining_turns


def test_rebuild_does_not_run_ahead_of_the_screen():
    """12-25 本战 R1 第 6 回合：画面上还能再打一张（引擎没算到的追加行动），引擎以为行动用完、已经换了回合；以前重建只会往后推，
    引擎从此一直比画面快一回合。"""
    deck, truth = _truth()
    src = _source(deck)

    def extra_action(n, game):
        if n == 3:
            game.env.actions = game.env.actions + 1  # 画面这一步多一次行动，src 不知道

    for state, game in _follow(src, truth, copy.deepcopy(truth.memory), steps=12, before=extra_action):
        if not state.hand:
            continue  # 手牌打空：画面上没有可核对的牌，这一步本来就不给局面
        assert game is not None, src.lost
        assert len(game.env.turns) - game.env.turn == state.remaining_turns


def _attrs(game):
    return [t["lesson"] for t in game.env.turns]


LESSONS = {"Vo": "vocal", "Da": "dance", "Vi": "visual"}


def test_engine_turns_follow_the_schedule():
    """审查日程读到了（exam.turn_types）：引擎每回合的属性、倍率都按日程，不用合成开局随机出来的顺序；打几步之后仍然是。"""
    deck, truth = _truth()
    true = _attrs(truth)
    back = {v: k for k, v in LESSONS.items()}
    # 换成和引擎合成开局不同的顺序：倒过来
    sched = [back[x] for x in reversed(true)]
    src = _source(deck, {"turn_types": sched})
    seen = _follow(src, truth, copy.deepcopy(truth.memory), steps=6)
    for _, game in seen:
        n = len(sched)
        assert _attrs(game)[:n] == [LESSONS[a] for a in sched]
        assert list(game.env.rx.turn_types)[:n] == [{"Vo": 1, "Da": 2, "Vi": 3}[a] for a in sched]
        assert [t["bonus_permil"] for t in game.env.turns[:n]] == [src.meta["bonus"][a] for a in sched]


def test_without_schedule_the_current_turn_follows_the_screen(monkeypatch):
    """没读到日程：至少当前回合的属性按画面，和后面还没公开的回合互换，三种属性的回合数不变。"""
    from collections import Counter

    deck, truth = _truth()
    src = _source(deck)
    state = truth.state()
    first = {"vocal": "Vo", "dance": "Da", "visual": "Vi"}[_attrs(truth)[0]]
    other = next(a for a in ("Vo", "Da", "Vi") if a != first)
    src._sync(state, copy.deepcopy(truth.memory))
    before = Counter(_attrs(src.game))
    state.attr = other
    src._sync(state, copy.deepcopy(truth.memory))
    assert _attrs(src.game)[0] == LESSONS[other]
    assert Counter(_attrs(src.game)) == before


def test_extra_turns_follow_the_last_turn():
    """追加回合沿用最后一回合的属性：打出追加回合之后才知道最后一回合是什么时，追加的那几项也要跟着改（12-25 R1 / R2 重放末回合）。"""
    from hiro.sim.track import set_turn_attrs

    deck, truth = _truth()
    src = _source(deck)
    _follow(src, truth, copy.deepcopy(truth.memory), prefer=(STAR,), steps=8)
    env = src.game.env
    last = len(env.turn_attributes) - 1
    assert len(env.turns) > last + 1  # 已经追加过回合
    now = env.turns[last]["lesson"]
    other = next(a for a, x in LESSONS.items() if x != now)
    set_turn_attrs(env, src.meta["bonus"], {last: other})
    assert {t["lesson"] for t in env.turns[last:]} == {LESSONS[other]}


def _reenter(*, turn=None, skip=0):
    """打过「私がスター」之后重进同一场：跟踪新建，日程（整场，不含追加回合）和记忆留着。返回 (新的源, 真局面, 重进那一步的画面)。"""
    deck, truth = _truth()
    back = {v: k for k, v in LESSONS.items()}
    sched = [back[x] for x in _attrs(truth)]
    _follow(_source(deck), truth, copy.deepcopy(truth.memory), prefer=(STAR,), steps=7 + skip)
    assert truth.env.extra_turns_added == 1 and not truth.ended
    src = _source(deck, {"turn_types": sched})
    mem = copy.deepcopy(truth.memory)
    mem.turn = truth.env.turn + 1 if turn is None else turn
    state = truth.state()
    state.attr = back[_attrs(truth)[truth.env.turn]]
    src._sync(state, mem)
    return src, truth, state


def test_reenter_after_an_extra_turn_keeps_the_schedule_aligned():
    """重进时引擎从没有追加回合的开局往后推，比真实回合号少 1：日程要错开套，不能整体错一回合。"""
    src, truth, state = _reenter()
    env = src.game.env
    assert len(env.turns) - env.turn == state.remaining_turns
    assert _attrs(src.game)[env.turn :] == _attrs(truth)[truth.env.turn :]
    assert set(range(env.turn, len(env.turns))) <= set(env.known_turns)


def test_reenter_without_turn_count_trusts_only_the_current_turn():
    """重进时回合数也丢了（新的记忆从 1 数）：对不齐日程，只信画面上的当前回合，其余当没公开。"""
    src, truth, _ = _reenter(turn=1)
    env = src.game.env
    assert _attrs(src.game)[env.turn] == _attrs(truth)[truth.env.turn]
    assert set(env.known_turns) == {env.turn}


def test_lost_turn_count_near_the_start_drops_the_schedule():
    """早早打了追加回合、记忆又丢了：剩余回合看着像刚开考（按回合号一致套），两个回合都和日程不符就整张不用。"""
    from hiro.contracts import Action

    deck, truth = _truth()
    back = {v: k for k, v in LESSONS.items()}
    state = truth.state()
    first = back[_attrs(truth)[0]]
    state.attr = next(a for a in LESSONS if a != first)  # 画面其实已经是第 2 回合，剩余回合因为追加还等于总回合数
    src = _source(deck, {"turn_types": [back[x] for x in _attrs(truth)]})
    mem = copy.deepcopy(truth.memory)
    mem.turn = 1
    for turn in (0, 0, 1, 1):
        if truth.env.turn < turn:
            truth.step({"kind": "end_turn"})
            src.executed(Action.from_legal("skip"), None)
            state = truth.state()
            state.attr = next(a for a in LESSONS if a != back[_attrs(truth)[1]])
        src._sync(state, mem)
        env = src.game.env
        assert env.turn == turn
        assert set(env.known_turns) == {env.turn} and _attrs(src.game)[env.turn] == LESSONS[state.attr]
    assert src._turn_shift is None


def test_one_wrong_schedule_row_does_not_drop_the_rest():
    """日程面板只读错一行：打到那一回合时每一帧都不符，只有这一回合按画面，下一回合起继续按日程。"""
    from hiro.contracts import Action

    deck, truth = _truth()
    back = {v: k for k, v in LESSONS.items()}
    real = [back[x] for x in _attrs(truth)]
    src = _source(deck, {"turn_types": [next(a for a in LESSONS if a != real[0]), *real[1:]]})
    mem = copy.deepcopy(truth.memory)
    mem.turn = 1
    for turn in (0, 0, 0, 1, 1):
        if truth.env.turn < turn:
            truth.step({"kind": "end_turn"})
            src.executed(Action.from_legal("skip"), None)
        state = truth.state()
        state.attr = real[turn]
        src._sync(state, mem)
        assert src.game.env.turn == turn and _attrs(src.game)[turn] == LESSONS[real[turn]]
    assert _attrs(src.game)[1 : len(real)] == [LESSONS[a] for a in real[1:]]
    assert set(src.game.env.known_turns) >= set(range(1, len(real)))


def test_one_misread_attr_only_skips_that_step():
    """当前属性读错一帧：这一步不按日程，下一帧读对就接着用。"""
    deck, truth = _truth()
    back = {v: k for k, v in LESSONS.items()}
    sched = [back[x] for x in _attrs(truth)]
    src = _source(deck, {"turn_types": sched})
    mem = copy.deepcopy(truth.memory)
    mem.turn = 1
    state = truth.state()
    state.attr = next(a for a in LESSONS if a != sched[0])
    src._sync(state, mem)
    state.attr = sched[0]
    src._sync(state, mem)
    assert _attrs(src.game)[: len(sched)] == [LESSONS[a] for a in sched]
    assert set(src.game.env.known_turns) >= set(range(len(sched)))


def test_reenter_late_reaches_the_screen_turn():
    """重进时离开局超过 6 回合：重建要一直推到画面的回合，不能停在半路。"""
    src, truth, state = _reenter(skip=8)
    assert truth.env.turn > 7  # 引擎（没有追加回合）要往后推 7 回合以上
    env = src.game.env
    assert len(env.turns) - env.turn == state.remaining_turns


@pytest.mark.parametrize("wrong", [1, -1, None])
def test_first_remaining_misread_keeps_the_schedule(wrong):
    """开考第一帧的剩余回合读多 / 读少 1 或没读到，之后读对：日程照样套上，不能因为这一帧整场都不用。"""
    deck, truth = _truth()
    back = {v: k for k, v in LESSONS.items()}
    sched = [back[x] for x in reversed(_attrs(truth))]
    src = _source(deck, {"turn_types": sched})
    mem = copy.deepcopy(truth.memory)
    mem.turn = 1
    state = truth.state()
    real = state.remaining_turns
    state.remaining_turns, state.attr = None if wrong is None else real + wrong, sched[0]
    src._sync(state, mem)
    if wrong == 1:
        mem.turn = 2  # 读数从 13 变成 12，记忆以为过了一回合
    state.remaining_turns = real
    src._sync(state, mem)
    # 读少 1 时引擎已经多走了一回合、退不回来：这一回合按画面，下一回合起对齐
    later = src.game.env.turn + (1 if wrong == -1 else 0)
    assert _attrs(src.game)[later:] == [LESSONS[a] for a in sched][later:]
    assert set(src.game.env.known_turns) >= set(range(src.game.env.turn, len(sched)))


def test_reenter_with_an_undercounted_turn_holds_back_the_schedule():
    """追加回合和换回合落在同一次读数间隔里（剩余 8 → 8），记忆少数一回合，之后重进：日程错开一格；和画面对不上时先不用。"""
    src, truth, state = _reenter()
    back = {v: k for k, v in LESSONS.items()}
    now = back[_attrs(truth)[truth.env.turn]]
    sched = list(src.session.state.exam["turn_types"])
    wrong = next(a for a in LESSONS if a != now)
    sched[truth.env.turn - 1] = wrong  # 少数一回合时，当前回合会对到日程的前一项
    src2 = _source(src._deck(), {"turn_types": sched})
    mem = copy.deepcopy(truth.memory)
    mem.turn = truth.env.turn
    for _ in range(2):
        src2._sync(state, mem)
        env = src2.game.env
        assert _attrs(src2.game)[env.turn] == LESSONS[now]
        assert set(env.known_turns) == {env.turn}  # 第一帧不符就先不用


def test_preview_worlds_keep_known_turns():
    """预演的随机世界只打乱没公开的回合：日程已知时顺序不动。"""
    import random

    from hiro.sim.policies import determinize

    deck, truth = _truth()
    sched = [{"vocal": "Vo", "dance": "Da", "visual": "Vi"}[x] for x in reversed(_attrs(truth))]
    src = _source(deck, {"turn_types": sched})
    src._sync(truth.state(), copy.deepcopy(truth.memory))
    for k in range(8):
        w = determinize(src.game.env, src.meta, random.Random(k))
        assert [t["lesson"] for t in w.turns] == [LESSONS[a] for a in sched]
