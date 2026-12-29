"""考试结束写这场实际由谁出牌：独立引擎、搜索、bench 算法、规则各打出几步（12-28 选拔三场全是独立引擎出的牌，日志却写
「这场由 ExamNetSearch 出牌」）；种子还原中途断了 / 放弃了也写一行。"""

import logging
from types import SimpleNamespace

from hiro.contracts import Action, Decision
from hiro.exec.exam import GuardedAdvisor
from hiro.search import gakumas_engine as ge

import pytest
from test_gakumas_engine_plugin import FakeClient, _fake_state, _full_schedule_ctx, _make_advisor

LEGAL = [Action.play_card(0), Action.play_card(1), Action.skip()]


def _reply(**kw):
    return {"ok": True, "action": ["play", 1], "elapsed_ms": 3.5, "rollouts": 1200, "locked": False} | kw


@pytest.fixture
def adv(monkeypatch, tmp_path):
    client = FakeClient(reply=_reply())
    a = _make_advisor(monkeypatch, tmp_path, client)
    monkeypatch.setenv("HIRO_GAKUMAS_ENGINE_MODE", "auto")
    a.on_round_start(1, _full_schedule_ctx())
    monkeypatch.setattr(a.rules, "decide", lambda *x, **k: Decision(Action.skip(), "规则", "rules", None))
    a.round_name = "ExamNetSearch"  # 这一场内置那边选的算法：引擎出牌时它一步没出
    return a


def _decide(a, turn=1, **reply):
    a._ge_client.reply = _reply(**reply)
    return a.decide(_fake_state(), SimpleNamespace(turn=turn), None, LEGAL)


def _step(a, turn=1, **reply):
    """决策并且在游戏里生效了（run_exam 这时调 executed）。"""
    d = _decide(a, turn, **reply)
    a.executed(d.action)
    return d


def _who(a, caplog, result=None):
    caplog.clear()
    with caplog.at_level(logging.INFO):
        a.on_round_end(result)
    got = [r.getMessage() for r in caplog.records if "这场由" in r.getMessage()]
    assert len(got) == 1, got
    return got[0]


def test_engine_only(adv, caplog):
    for _ in range(3):
        _step(adv)
    line = _who(adv, caplog)
    assert "这场由 gakumas-engine 出牌（3 步）" in line
    assert "ExamNetSearch" not in line


def test_unexecuted_steps_are_not_counted(adv, caplog):
    _step(adv)
    d = _decide(adv)
    adv.not_executed(d.action, "决策帧已过时")
    _decide(adv)  # 再点超限取消了选中：执行层两个钩子都不调
    assert "这场由 gakumas-engine 出牌（1 步）" in _who(adv, caplog)


def test_mixed_sources_list_each(adv, caplog):
    _step(adv)
    _step(adv)
    adv._ge_client.raise_on_decide = RuntimeError("engine boom")
    _step(adv)
    assert "这场由 gakumas-engine 2 步、规则 1 步 出牌" in _who(adv, caplog)


def test_unexecuted_fallback_step_is_not_counted(adv, caplog):
    _step(adv)
    adv._ge_client.raise_on_decide = RuntimeError("engine boom")
    d = _decide(adv)
    adv.not_executed(d.action, "决策帧已过时")
    assert "这场由 gakumas-engine 出牌（1 步）" in _who(adv, caplog)


def test_bench_algo_steps_use_the_round_algo_name(adv, caplog):
    """引擎这一场不用时，内置算法真的出了牌：写它的名字（和决策理由里的名字一致）。"""
    adv._ge_disabled_round = "HIRO_GAKUMAS_ENGINE=0"
    algo = SimpleNamespace(begin=lambda ctx: None, decide=lambda ctx: SimpleNamespace(action=["end"], meta={}))
    adv.algo, adv.round_algo = None, algo
    d = _step(adv)
    assert d.reason.startswith("ExamNetSearch"), d.reason
    assert "这场由 ExamNetSearch 出牌（1 步）" in _who(adv, caplog)


def test_counts_reset_each_round(adv, caplog):
    _step(adv)
    adv.on_round_start(2, _full_schedule_ctx())
    caplog.clear()
    with caplog.at_level(logging.INFO):
        adv.on_round_end(None)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "这场由" not in text


def test_resumed_exam_says_where_counting_starts(adv, caplog):
    _step(adv)
    line = _who(adv, caplog, {"exam": "r1", "resumed_turn": 5})
    assert "这场由 gakumas-engine 出牌（1 步）（从第 5 回合续跑起算）" in line


class Plugin:
    id = "p"

    def __init__(self, picks):
        self.picks = list(picks)

    def on_round_start(self, n, ctx): ...

    def on_round_end(self, result): ...

    def decide(self, *a):
        return Decision(Action.skip(), "插件", "plugin") if self.picks.pop(0) else None


def _guarded(adv, picks):
    return GuardedAdvisor(Plugin(picks), adv, "p@1", "exam.hif")


def test_wrapped_fallback_keeps_its_step_when_plugin_step_fails(adv, caplog):
    """第 1 步插件不管、内置出牌生效；第 2 步插件出的牌没生效：不能扣到内置头上。"""
    g = _with_client(_guarded(adv, [False, True]), adv)
    _step(g)
    g.not_executed(_decide(g).action, "决策帧已过时")
    assert "这场由 gakumas-engine 出牌（1 步）" in _who(g, caplog)


def test_wrapped_round_played_by_plugin_only(adv, caplog):
    g = _with_client(_guarded(adv, [True, True]), adv)
    _step(g)
    _step(g)
    caplog.clear()
    with caplog.at_level(logging.INFO):
        g.on_round_end(None)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "出招插件 p@1 打出 2 步，原来的出招打出 0 步" in text and "这场由" not in text


def _with_client(g, adv):
    g._ge_client = adv._ge_client
    return g


def test_hybrid_mode_logs_seed_changes(adv, caplog, monkeypatch):
    monkeypatch.setenv("HIRO_GAKUMAS_ENGINE_MODE", "hybrid")
    adv.on_round_start(1, _full_schedule_ctx())
    with caplog.at_level(logging.INFO):
        _step(adv, 1, locked=True)
        _step(adv, 2)
    assert len(_seed_lines(caplog)) == 1


def _seed_lines(caplog):
    return [
        r.getMessage() for r in caplog.records if "种子还原" in r.getMessage() and "这一局用了" not in r.getMessage()
    ]


def test_seed_restore_lost_then_given_up(adv, caplog):
    """选拔 1：锁了两回合，第 4 回合起没锁住，第 5 回合起放弃。每次变化只写一行。"""
    with caplog.at_level(logging.INFO):
        _step(adv, 1)
        _step(adv, 2, locked=True, seed=42, burn=3)
        _step(adv, 3, locked=True, seed=42, burn=3)
        assert _seed_lines(caplog) == []
        _step(adv, 4)
        _step(adv, 4)
        _step(adv, 5, public_retired=True)
        _step(adv, 6, public_retired=True)
    got = _seed_lines(caplog)
    assert len(got) == 2, got
    assert "第 4 回合" in got[0] and "没锁住" in got[0]
    assert "第 5 回合" in got[1] and "放弃" in got[1] and "public-tree" in got[1]


def test_seed_restore_relocked(adv, caplog):
    """选拔 3：断了又锁上，再断也要写。"""
    with caplog.at_level(logging.INFO):
        for turn, locked in ((1, True), (2, False), (3, True), (4, False)):
            _step(adv, turn, locked=locked)
    got = _seed_lines(caplog)
    assert ["没锁住" in x for x in got] == [True, False, True] and "重新锁上" in got[1]


def test_seed_restore_given_up_without_ever_locking(adv, caplog):
    with caplog.at_level(logging.INFO):
        _step(adv, 1)
        _step(adv, 2, public_retired=True)
    got = _seed_lines(caplog)
    assert len(got) == 1 and "从没锁到" in got[0]


def test_public_tree_round_says_nothing_about_seed(adv, caplog, monkeypatch):
    monkeypatch.setenv("HIRO_GAKUMAS_ENGINE_MODE", ge.SAFE_MODE)
    adv.on_round_start(1, _full_schedule_ctx())
    with caplog.at_level(logging.INFO):
        _step(adv, 1, public_retired=True)
    assert _seed_lines(caplog) == []
