"""大薯ki 搜索（hiro.search.net_search）：候选和比较、不偷看山札顺序、超时截断、出错退回；缺省不用它。

薯ki 换成按卡面算分的假模型，进程池换成单线程：真模型的整局试跑在离线脚本里做（CI 没有模型文件）。"""

import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from types import SimpleNamespace

from hiro.contracts import Action
from hiro.search import net_search as N

import pytest

DECK = [("p_card-02-men-1_032", 1), ("p_card-02-act-2_062", 1), ("p_card-02-men-3_040", 0), ("p_card-02-men-2_004", 0),
        ("p_card-02-act-1_037", 1), ("p_card-02-men-2_100", 1), ("p_card-02-act-3_186", 0), ("p_card-02-men-1_031", 0)] * 3  # fmt: skip
EXAM = {"produce": "produce-008", "step": "AUDITION_FINAL", "plan": 3, "idol": "i_card-shro-3-007", "crit": [1, 1, 1]}


def _rust():
    """编译好的 Rust 后端；没有就跳过。只看能不能导入不够：vendor 里的源码目录 gakumas_exam_rs 会被当成同名空包（CI）。"""
    rs = pytest.importorskip("gakumas_exam_rs")
    if not hasattr(rs, "sample_world"):
        pytest.skip("Rust 后端没有 sample_world")
    return rs


# ---------------------------------------------------------------- 候选和比较


def _obs(*cards):
    return {"hand": [{"id": c, "u": 0, "p": 1} for c in cards], "drinks": []}


def test_candidates_drop_duplicates_and_unlikely():
    acts = [("play", 0), ("play", 1), ("play", 2), ("play", 3), ("end",)]
    obs = _obs("a", "a", "b", "c")
    assert N.candidates(obs, acts, [0.3, 0.4, 0.2, 0.08, 0.02]) == [1, 2, 3]  # 同名的留概率高的；2% 的不要
    assert N.candidates(obs, acts, [0.01, 0.01, 0.01, 0.01, 0.96]) == [4]
    assert len(N.candidates(_obs(*"abcde"), [("play", i) for i in range(5)], [0.2] * 5)) == N.TOP_K


def _table(rows):
    """rows[候选] = 每个世界的 log 分。"""
    asked = []

    def play_round(alive, worlds):
        asked.append((list(alive), list(worlds)))
        return [[rows[i][w % len(rows[i])] for i in alive] for w in worlds]

    return play_round, asked


def test_compare_overrides_only_when_sure():
    play, asked = _table({0: [1.0, 1.1], 1: [1.5, 1.7]})
    best, st = N.compare([0, 1], play)
    assert best == 1 and st["diff"][1][0] == pytest.approx(0.55) and [len(w) for _, w in asked] == [8, 8, 16]
    noisy, _ = _table({0: [1.0], 1: [9.0] + [0.0] * 7})  # 平均一样，抖得厉害
    assert N.compare([0, 1], noisy)[0] == 0


def test_compare_drops_clear_losers_early():
    play, asked = _table({0: [1.0], 1: [0.2, 0.3], 2: [1.0, 1.1, 0.9]})
    N.compare([0, 1, 2], play)
    assert asked[0][0] == [0, 1, 2] and all(1 not in alive for alive, _ in asked[1:])


@pytest.mark.parametrize(("finished", "best"), [(0, 0), (1, 1)])
def test_compare_uses_only_finished_rounds(finished, best):
    play, asked = _table({0: [1.0, 1.1], 1: [1.5, 1.7]})
    got, st = N.compare([0, 1], lambda a, w: play(a, w) if len(asked) < finished else None)
    assert got == best and st["cut"] and len(st["vals"][0]) == 8 * finished


# ---------------------------------------------------------------- 引擎上的整步


class _Policy:
    """假的薯ki：分数只看这一手的卡面，和手牌顺序、山札都无关。"""

    inputs = ()
    delay = 0.0


def _fake_logits(boards):
    time.sleep(_Policy.delay)
    out = []
    for b in boards:
        o = b.obs()
        out.append(
            [
                len(o["hand"][a[1]]["id"]) % 3 + int(o["hand"][a[1]]["id"][-1]) / 9 if a[0] == "play" else -3.0
                for a in o["legal"]
            ]
        )
    return out


@pytest.fixture()
def rx():
    _rust()
    from hiro.sim import interval as iv

    from gakumas_exam.native_battle import maybe_native

    setup = iv.R2Setup(deck=DECK, drinks=[], hp=30, max_hp=33, permil={"Vo": 37490, "Da": 36100, "Vi": 22860})
    r = maybe_native(iv._env(setup, 7)).rx
    r.advance()
    return r


@pytest.fixture()
def search(monkeypatch):
    rs = _rust()
    from hiro.sim.engine import master_commit

    from gakumas_exam.master import shared
    from gakumas_exam.native import master_path

    s = N.NetSearch(1)
    s.pool = ThreadPoolExecutor(1)
    s._cancel = SimpleNamespace(value=0)
    s.master = master_path(shared(master_commit()))
    monkeypatch.setattr(N._W, "rs", rs)
    monkeypatch.setattr(N._W, "cancel", s._cancel)
    monkeypatch.setattr(N._W, "error", "")
    monkeypatch.setattr(N._W, "base", ("", None))
    monkeypatch.setattr(N, "_logits", _fake_logits)
    monkeypatch.setattr(_Policy, "delay", 0.0)
    yield s
    s.close()


def _free(rx):
    return list(range(int(rx.current_turn), int(rx.limit_turn) - 3))


def _shuffled(rx, seed):
    """山札顺序、随机数、没公开的回合属性都换掉：玩家看到的一模一样。"""
    r, w = random.Random(seed), rx.clone()
    deck = w.zone("deck")
    r.shuffle(deck)
    w.set_zone("deck", deck)
    tt, idx = list(w.turn_types), _free(w)
    vals = [tt[i] for i in idx]
    r.shuffle(vals)
    for i, v in zip(idx, vals):
        tt[i] = v
    w.turn_types = tt
    w.rng_state = r.getrandbits(31) | 1
    return w


@pytest.mark.sim_master
def test_decision_does_not_depend_on_hidden_order(rx, search):
    base = search.decide(rx, _free(rx), EXAM, seed="t", seconds=60)
    assert base["worlds"] >= 8 and len(base["votes"]) > 1 and not base["cut"]
    for seed in range(4):
        other = _shuffled(rx, seed)
        assert other.zone("deck") != rx.zone("deck")
        got = search.decide(other, _free(rx), EXAM, seed="t", seconds=60)
        assert (got["best"], got["votes"]) == (base["best"], base["votes"])


@pytest.mark.sim_master
def test_worlds_do_differ(rx, search):
    """每个世界的山札真的不一样（不然比较没有意义）。"""
    c = N.canonical(rx, _free(rx))
    decks = {tuple(N._W.rs.sample_world(c, 0, _free(rx), s).zone("deck")) for s in range(6)}
    assert len(decks) == 6


@pytest.mark.sim_master
def test_engine_state_is_not_changed(rx, search):
    before = rx.export_json()
    search.decide(rx, _free(rx), EXAM, seed="t", seconds=60)
    assert rx.export_json() == before


@pytest.mark.sim_master
def test_timeout_keeps_net_choice_and_returns_in_time(rx, search, monkeypatch):
    want = search.decide(rx, _free(rx), EXAM, seed="t", seconds=60)["net"]
    monkeypatch.setattr(_Policy, "delay", 0.05)
    t0 = time.monotonic()
    got = search.decide(rx, _free(rx), EXAM, seed="t", seconds=0.6)
    assert time.monotonic() - t0 < 1.5
    assert got["cut"] and got["best"] == got["net"] == want and "听薯ki" in got["note"]
    assert search._cancel.value == search.token  # 没打完的那几份被叫停，不拖慢下一步
    monkeypatch.setattr(_Policy, "delay", 0.0)
    assert not search.decide(rx, _free(rx), EXAM, seed="t", seconds=60)["cut"]


@pytest.mark.sim_master
def test_only_actions_on_screen(rx, search):
    legal = [tuple(a) for a in rx.legal_actions()]
    only = {legal[0], ("end",)}
    got = search.decide(rx, _free(rx), EXAM, seed="t", seconds=60, allowed=only)
    assert got["best"] in only and {v[0] for v in got["votes"]} <= only
    with pytest.raises(N.NetSearchError, match="合法动作"):
        search.decide(rx, _free(rx), EXAM, seed="t", allowed={("play", 99)})


@pytest.mark.sim_master
def test_broken_pool_is_restarted_next_time(rx, search):
    class Dead:
        def submit(self, *a):
            raise BrokenProcessPool("x")

        def shutdown(self, **k):
            pass

    search.pool.shutdown()
    search.pool = Dead()
    with pytest.raises(N.NetSearchError, match="退出"):
        search.decide(rx, _free(rx), EXAM, seed="t")
    assert search.pool is None


@pytest.mark.sim_master
def test_worker_load_error_is_reported(rx, search):
    search.warm = [search.pool.submit(lambda: "ImportError: 没装 gkms_uinet")]
    for _ in range(2):  # 第二步不再重起一遍进程，直接报
        with pytest.raises(N.NetSearchError, match="没装 gkms_uinet"):
            search.decide(rx, _free(rx), EXAM, seed="t")
        assert search.pool is None


@pytest.mark.sim_master
def test_played_cards_follow_the_turn(rx, search):
    b = N._Board(rx.clone(), {"exam": EXAM, "fired": ["x-enc"], "played": [{"id": "seen", "u": 1}]})
    assert b.obs()["ench"][0] == ["x-enc", -1, -1] and b.obs()["played"] == [{"id": "seen", "u": 1}]
    card = {k: v for k, v in b.obs()["hand"][0].items() if k != "p"}
    turn = b.turn
    b.step(("play", 0))
    if b.turn == turn:
        assert b.played == [{"id": "seen", "u": 1}, card]
        b.step(("end",))
    assert b.turn > turn and b.played == []


@pytest.mark.sim_master
def test_played_cards_from_engine_log(rx):
    """本战没有画面上的「已打出」：按引擎记录取，和画面给的一样往下记。"""
    b = N._Board(rx.clone(), {"exam": EXAM, "fired": [], "played": None})
    card = {k: v for k, v in b.obs()["hand"][0].items() if k != "p"}
    turn = b.turn
    b.step(("play", 0))
    if b.turn == turn:
        assert b.played == [card] == N._Board(b.rx.clone(), {"exam": EXAM, "fired": [], "played": None}).obs()["played"]


@pytest.mark.sim_master
def test_fired_at_start_lists_only_opening_enchants():
    _rust()
    got = N.fired_at_start(["pitem_02-3-269-0", "pitem_02-3-057-0", "没有这个"], ["也没有"])
    assert got == ["enchant-p_item_effect_02-3-269-0-enc01"]  # 応援棒；普通 P 道具引擎里一直有，不补


# ---------------------------------------------------------------- 开关和接入


@pytest.fixture()
def hif_model_ok(monkeypatch):
    from hiro.bench_bridge import hif_model

    monkeypatch.setattr(hif_model, "wanted", lambda: True)
    monkeypatch.delenv(N.ENV, raising=False)
    monkeypatch.delenv("HIRO_EXAM_SEARCH_ALGO", raising=False)
    return hif_model


def test_off_by_default_and_needs_the_model(hif_model_ok, monkeypatch):
    from hiro.bench_bridge import advisor as A

    monkeypatch.setenv("HIRO_EXAM_SEARCH_HIF", "final")
    assert not N.wanted() and A.exam_search_algo_spec("qualify-3") == A.EXAM_DEFAULT_ALGO
    monkeypatch.setenv(N.ENV, "net")
    assert N.wanted() and A.exam_search_algo_spec("qualify-3") == A.HIF_NET_ALGO
    assert A.exam_search_algo_spec("qualify-1") == ""  # 没选搜索的场次照旧
    assert A.exam_search_algo_spec("hajime-final") == A.EXAM_DEFAULT_ALGO  # 初 / N.I.A 不动
    monkeypatch.setattr(hif_model_ok, "wanted", lambda: False)  # 设置里关了 UINet
    assert not N.wanted() and A.exam_search_algo_spec("qualify-3") == A.EXAM_DEFAULT_ALGO


def test_unknown_value_means_default(hif_model_ok, monkeypatch, caplog):
    monkeypatch.setenv(N.ENV, "nett")
    assert not N.wanted() and "不认识" in caplog.text


class _Fake:
    def __init__(self, out):
        self.out, self.calls, self.started = out, [], 0

    def start(self):
        self.started += 1

    def close(self):
        pass

    def decide(self, rx, free, exam, **kw):
        self.calls.append((free, exam, kw))
        if isinstance(self.out, Exception):
            raise self.out
        return self.out


OUT = {"best": ("play", 0), "net": ("end",), "votes": [[("play", 0), 32, 200000.0], [("end",), 32, 100000.0]], "worlds": 32,
       "seconds": 2.0, "cut": False, "note": "大薯ki搜索（32 个世界、比了 2 手、2.0s）"}  # fmt: skip


def _advisor(monkeypatch, out, on=True):
    _rust()
    monkeypatch.setenv("HIRO_BENCH_ADVISOR", "0")
    monkeypatch.setenv("HIRO_FORMATION_PLAN", "off")
    if on:
        monkeypatch.setenv(N.ENV, "net")
    from hiro.bench_bridge.advisor import BenchAdvisor
    from hiro.brain.state import CAMPUS_HIRO
    from hiro.contracts import Decision
    from hiro.search import advisor as sa

    fake = _Fake(out)
    monkeypatch.setattr(N, "shared_search", lambda: fake)
    monkeypatch.setattr(sa, "BUDGET", {"seconds": 0.2, "worlds": 2, "threads": 1})
    monkeypatch.setattr(BenchAdvisor, "decide", lambda self, *a, **k: Decision(Action.skip(), "退回", "bench", None))
    a = sa.SearchAdvisor(CAMPUS_HIRO, None)
    a.on_round_start(1, {"exam": "r2", "idol": "i_card-shro-3-007", "deck": [list(c) for c in DECK]})
    return a, fake


def test_batch_logits_pads_like_single():
    """长短不一的局面拼一批：各自的内容不变，补的地方掩码是 0、a_tok 是 −2。"""
    np = pytest.importorskip("numpy")
    from hiro.bench_bridge.hif_model import batch_logits

    fed = {}

    def run(names, feed):
        fed.update(feed)
        return [np.arange(6, dtype=np.float32).reshape(2, 3)]

    def encode(o, f):
        n = len(o["legal"])
        return {"a_tok": np.full((1, n), 5, np.int64), "mask": np.ones((1, n), np.float32)}

    pol = SimpleNamespace(f=None, inputs=("a_tok", "mask"), encode=encode, sess=SimpleNamespace(run=run))
    assert batch_logits(pol, [{"legal": [1]}, {"legal": [1, 2, 3]}]) == [[0.0], [3.0, 4.0, 5.0]]
    assert fed["a_tok"].tolist() == [[5, -2, -2], [5, 5, 5]] and fed["mask"].tolist() == [[1, 0, 0], [1, 1, 1]]


@pytest.mark.sim_master
def test_opening_loadout_survives_tracking(rx):
    """实机每一步都换新的 SimGame：开局编成要跟着走，不然本战永远不知道开考时用掉了哪些附魔。"""
    from hiro.sim import interval as iv
    from hiro.sim.env import SimGame
    from hiro.sim.track import Screen, SimTracker

    setup = iv.R2Setup(deck=DECK, drinks=[], hp=30, max_hp=33, permil={"Vo": 37490, "Da": 36100, "Vi": 22860},
                       items=("pitem_02-3-269-0",))  # fmt: skip
    game = SimGame(iv._env(setup, seed=0), "r2", None)
    game.setup = setup
    env = game.env
    hand = [tuple(env.rx.card_info(g)[:2]) for g in env.rx.zone("hand")]
    got = SimTracker(game, None).sync(Screen(remaining=None, hp=None, genki=None, hand=hand))
    assert got.game is not None and got.game is not game
    assert N.fired_at_start(got.game.setup.items) == ["enchant-p_item_effect_02-3-269-0-enc01"]


SETUP = SimpleNamespace(items=("pitem_02-3-269-0",), skills=())


def _screen(rx):
    ids = [rx.card_info(g)[0] for g in rx.zone("hand")]
    legal = [Action.play_card(int(a[1])) for a in rx.legal_actions() if a[0] == "play"] + [Action.skip()]
    hand = [SimpleNamespace(slot=i, card_id=c, name=c, upgrade=0, available=True) for i, c in enumerate(ids)]
    return SimpleNamespace(
        hand=hand, drinks=[], sim_game=SimpleNamespace(env=SimpleNamespace(rx=rx), setup=SETUP), sim_exact_exam=True
    ), legal


@pytest.mark.sim_master
def test_finals_use_net_search(rx, hif_model_ok, monkeypatch):
    a, fake = _advisor(monkeypatch, OUT)
    state, legal = _screen(rx)
    d = a.decide(state, SimpleNamespace(turn=1), None, legal)
    assert fake.started == 1 and d.source == "search" and d.action.legal_key() == "play:0"
    assert "大薯ki" in d.reason and "薯ki 首选 结束回合" in d.reason and "GNRPA" not in d.reason
    free, exam, kw = fake.calls[0]
    assert free == _free(rx) and exam["produce"] == "produce-008" and exam["plan"] == 3
    assert kw["fired"] == ["enchant-p_item_effect_02-3-269-0-enc01"]  # 引擎开局用的编成里的応援棒


@pytest.mark.sim_master
def test_finals_fall_back_to_model_when_search_fails(rx, hif_model_ok, monkeypatch):
    a, _ = _advisor(monkeypatch, N.NetSearchError("搜索进程退出了"))
    state, legal = _screen(rx)
    d = a.decide(state, SimpleNamespace(turn=1), None, legal)
    assert d.source == "bench" and any("搜索进程退出了" in w for w in d.warnings)


@pytest.mark.sim_master
def test_finals_default_is_still_gnrpa(rx, hif_model_ok, monkeypatch):
    a, fake = _advisor(monkeypatch, OUT, on=False)
    state, legal = _screen(rx)
    d = a.decide(state, SimpleNamespace(turn=1), None, legal)
    assert "GNRPA" in d.reason and not fake.calls and not fake.started


def test_qualifier_algo_passes_screen_and_reports(hif_model_ok, monkeypatch):
    from hiro.search.net_algo import ExamNetSearch

    fake = _Fake(OUT)
    monkeypatch.setattr(N, "shared_search", lambda: fake)
    algo = ExamNetSearch.__new__(ExamNetSearch)
    algo.rx, algo.lo, algo.fired = object(), {"round": "final"}, ["e"]
    obs = {"exam": {"turn": 2}, "legal": [["play", 0], ["end"]], "played": [{"id": "a", "u": 0}]}
    r = algo._search(SimpleNamespace(obs=obs), [3, 4], 5.0)
    assert r["best"] == ("play", 0) and r["meta"]["score_quantiles"] == {"50%": 200000}
    _, _, kw = fake.calls[0]
    assert kw["allowed"] == {("play", 0), ("end",)} and kw["played"] == obs["played"] and kw["fired"] == ["e"]
    assert json.dumps(r["meta"], ensure_ascii=False)


def test_qualifier_starts_workers_at_exam_start_and_closes_after(hif_model_ok, monkeypatch):
    """选拔：开考就起搜索进程（不占第一步的 15 秒），考完关掉；没选搜索的场次不起。"""
    from types import MethodType

    from hiro.bench_bridge import advisor as A
    from hiro.brain.state import CAMPUS_HIRO
    from hiro.search.net_algo import ExamNetSearch

    fake = _Fake(OUT)
    monkeypatch.setattr(N, "shared_search", lambda: fake)
    monkeypatch.setattr(N, "_shared", fake)
    closed = []
    fake.close = MethodType(lambda self: closed.append(1), fake)
    monkeypatch.setenv(N.ENV, "net")
    monkeypatch.setenv("HIRO_EXAM_SEARCH_HIF", "final")
    monkeypatch.setenv("HIRO_BENCH_ADVISOR", "1")
    # 不走真的 load_algo：它要 gkbench 和 Rust 后端（CI 都没有），只留真的 prepare
    net = SimpleNamespace(prepare=ExamNetSearch.prepare)
    monkeypatch.setattr(A, "load_algo", lambda spec=None, **k: net if spec == A.HIF_NET_ALGO else SimpleNamespace())
    a = A.BenchAdvisor(CAMPUS_HIRO)
    a.on_round_start(1, {"exam": "qualify-1"})
    assert fake.started == 0
    a.on_round_start(3, {"exam": "qualify-3"})
    assert fake.started == 1 and a.round_name == "ExamNetSearch"
    a.on_round_end(None)
    assert closed


def test_no_workers_without_rust_engine(hif_model_ok, monkeypatch):
    a, fake = _advisor(monkeypatch, OUT)
    assert fake.started == 1
    a.rs = None
    a.on_round_start(2, {"exam": "r2", "idol": "i_card-shro-3-007", "deck": [list(c) for c in DECK]})
    assert fake.started == 1 and not a.net


def test_load_failure_is_forgotten_after_the_exam(monkeypatch):
    s = N.NetSearch(1)
    s.failed = "ImportError"
    monkeypatch.setattr(N, "_shared", s)
    N.prepare()  # 起不来只记日志，不影响开考
    assert s.pool is None
    N.close()
    assert not s.failed
