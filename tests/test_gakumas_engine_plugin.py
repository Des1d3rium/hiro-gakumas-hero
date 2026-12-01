"""独立考试出牌插件（GakumasEngineAdvisor）与 JSON-Lines 子进程协议测试。"""

from __future__ import annotations

import stat
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from hiro.contracts import Action, Decision
from hiro.search import gakumas_engine as ge

import pytest


def _fake_state(
    *,
    hand: list[tuple[int, str | None, int, str]] | None = None,
    drinks: list[tuple[int, str, str]] | None = None,
    permils: dict[str, int] | None = None,
    remaining_turns: int = 12,
    hp: int = 30,
    max_hp: int = 30,
    score: int = 0,
) -> SimpleNamespace:
    if hand is None:
        hand = [
            (0, "p_card-01-act-1_001", 1, "卡A+"),
            (1, "p_card-01-act-1_002", 0, "卡B"),
            (2, "p_card-01-act-1_003", 0, "卡C"),
        ]
    hand_objs = [SimpleNamespace(slot=s, card_id=cid, upgrade=u, name=nm) for s, cid, u, nm in hand]
    drink_objs = [SimpleNamespace(slot=s, drink_id=did, name=nm) for s, did, nm in (drinks or [])]
    return SimpleNamespace(
        hand=hand_objs,
        drinks=drink_objs,
        attr="Vo",
        attr_permils=permils if permils is not None else {"Vo": 15000, "Da": 12000, "Vi": 10000},
        remaining_turns=remaining_turns,
        hp=hp,
        max_hp=max_hp,
        genki=0,
        score=score,
        actions_left=1,
        statuses=[],
        pitem_charges={},
        sim_game=None,
        sim_exact_exam=False,
    )


def _fake_session(turn_types: list[str] | None = None) -> SimpleNamespace:
    exam = {"turn_types": turn_types} if turn_types is not None else {}
    return SimpleNamespace(state=SimpleNamespace(exam=exam, produce={"params": {"Vo": 1500, "Da": 1200, "Vi": 1000}}))


class FakeClient:
    """记录 begin / decide / undo 调用并返回可控结果。"""

    def __init__(self, reply: dict[str, Any] | None = None, *, raise_on_decide: Exception | None = None) -> None:
        self.alive = True
        self.begins: list[dict[str, Any]] = []
        self.decides: list[dict[str, Any]] = []
        self.undos = 0
        self.reply = reply or {
            "ok": True,
            "action": ["play", 1],
            "elapsed_ms": 3.5,
            "rollouts": 1200,
            "locked": True,
            "seed": 42,
            "burn": 33,
        }
        self.raise_on_decide = raise_on_decide

    def begin(self, **kw: Any) -> dict[str, Any]:
        self.begins.append(kw)
        return {"ok": True}

    def decide(self, obs: dict[str, Any], **kw: Any) -> dict[str, Any]:
        self.decides.append({"obs": obs, **kw})
        if self.raise_on_decide is not None:
            raise self.raise_on_decide
        return dict(self.reply)

    def undo(self) -> bool:
        self.undos += 1
        return True

    def close(self) -> None:
        self.alive = False


def _make_advisor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, client: FakeClient | None = None
) -> ge.GakumasEngineAdvisor:
    monkeypatch.setenv("HIRO_BENCH_ADVISOR", "0")
    fake_bin = tmp_path / ("gakumas.exe" if sys.platform.startswith("win") else "gakumas")
    fake_bin.write_text("stub", encoding="utf-8")
    monkeypatch.setenv("HIRO_GAKUMAS_ENGINE_BIN", str(fake_bin))
    monkeypatch.delenv("HIRO_GAKUMAS_ENGINE", raising=False)
    monkeypatch.delenv("HIRO_GAKUMAS_ENGINE_MODE", raising=False)
    adv = ge.GakumasEngineAdvisor()
    if client is not None:
        adv._ge_client = client  # type: ignore[assignment]
    return adv


def test_plugin_metadata_and_lightweight_init(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIRO_BENCH_ADVISOR", "0")
    adv = ge.GakumasEngineAdvisor()
    assert adv.id == "gakumas_engine"
    assert adv.contracts == "1"
    assert adv._ge_client is None  # __init__ 不得启动子进程


def test_option_a_picks_seedlock_fast_when_full_schedule_probed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = FakeClient()
    adv = _make_advisor(monkeypatch, tmp_path, client)
    tt = ["Vo", "Da", "Vi", "Vo", "Da", "Vi", "Vo", "Da", "Vi", "Vi", "Da", "Vo"]
    adv.on_round_start(
        1,
        {
            "exam": "r1",
            "idol": "i_card-shro-3-002",
            "deck": [("p_card-01-act-1_001", 1), ("p_card-01-act-1_002", 0), ("p_card-01-act-1_003", 0)],
            "session": _fake_session(tt),
        },
    )
    legal = [Action.play_card(0), Action.play_card(1), Action.play_card(2), Action.skip()]
    d = adv.decide(_fake_state(), SimpleNamespace(turn=1), None, legal)
    assert d.source == "plugin" and d.problems() == []
    assert d.action == Action.play_card(1)
    assert "seedlock-fast·已锁种" in d.reason
    assert len(client.begins) == 1
    assert client.begins[0]["mode"] == "seedlock-fast"
    assert client.begins[0]["online_hosted"] is True
    assert client.begins[0]["loadout"]["deck_cards"] == [
        "p_card-01-act-1_001+1",
        "p_card-01-act-1_002",
        "p_card-01-act-1_003",
    ]
    # 实测审查日程必须注入 obs["exam"]["types"]（含 H.I.F！）
    assert client.decides[0]["obs"]["exam"]["types"] == [1, 2, 3, 1, 2, 3, 1, 2, 3, 3, 2, 1]


def test_option_a_picks_public_tree_without_schedule_or_on_resume(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # 1. 没有探测到审查日程 → 直走 public-tree
    c1 = FakeClient(reply={"ok": True, "action": ["play", 0], "elapsed_ms": 110.0, "rollouts": 800, "locked": False})
    adv = _make_advisor(monkeypatch, tmp_path, c1)
    adv.on_round_start(
        1,
        {"exam": "r1", "deck": [("p_card-01-act-1_001", 1)], "session": _fake_session(None)},
    )
    legal = [Action.play_card(0), Action.skip()]
    d1 = adv.decide(_fake_state(), SimpleNamespace(turn=1), None, legal)
    assert d1.source == "plugin" and d1.problems() == []
    assert c1.begins[0]["mode"] == "public-tree"

    # 2. 有日程但中途续打（turn=4）→ 直走 public-tree
    c2 = FakeClient(reply={"ok": True, "action": ["play", 0], "elapsed_ms": 90.0, "rollouts": 700, "locked": False})
    adv2 = _make_advisor(monkeypatch, tmp_path, c2)
    tt = ["Vo", "Da", "Vi"] * 4
    adv2.on_round_start(
        1,
        {"exam": "r1", "deck": [("p_card-01-act-1_001", 1)], "session": _fake_session(tt)},
    )
    d2 = adv2.decide(_fake_state(remaining_turns=9), SimpleNamespace(turn=4), None, legal)
    assert d2.source == "plugin" and d2.problems() == []
    assert c2.begins[0]["mode"] == "public-tree"


def test_hand_and_drink_slot_remapping(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # 槽位 0 识别失败（card_id=None），手牌有效槽位为 [1, 3]，饮料槽位为 [2]
    client = FakeClient(reply={"ok": True, "action": ["play", 1], "elapsed_ms": 5.0, "rollouts": 100, "locked": False})
    adv = _make_advisor(monkeypatch, tmp_path, client)
    adv.on_round_start(1, {"exam": "qualify-1", "deck": [("c1", 0), ("c2", 0)]})
    st = _fake_state(
        hand=[(0, None, 0, "未知"), (1, "c1", 0, "卡1"), (3, "c2", 0, "卡2")],
        drinks=[(2, "p_drink-1", "饮料1")],
    )
    legal = [Action.play_card(1), Action.play_card(3), Action.use_drink(2), Action.skip()]
    d = adv.decide(st, SimpleNamespace(turn=1), None, legal)
    assert d.action == Action.play_card(3)  # 压缩下标 1 → 真实槽位 3
    assert client.decides[0]["obs"]["legal"] == [["play", 0], ["play", 1], ["drink", 0], ["end"]]

    # 再测饮料槽位映射：压缩下标 0 → 真实槽位 2
    client.reply = {"ok": True, "action": ["drink", 0], "elapsed_ms": 4.0, "rollouts": 50, "locked": False}
    d2 = adv.decide(st, SimpleNamespace(turn=1), None, legal)
    assert d2.action == Action.use_drink(2)


def test_not_executed_calls_undo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = FakeClient()
    adv = _make_advisor(monkeypatch, tmp_path, client)
    adv.on_round_start(1, {"exam": "r1", "deck": [("p_card-01-act-1_001", 1)]})
    adv.decide(_fake_state(), SimpleNamespace(turn=1), None, [Action.play_card(0), Action.play_card(1), Action.skip()])
    adv.not_executed(Action.play_card(1), "点击未生效")
    assert client.undos == 1


@pytest.mark.parametrize("label", ["hajime-lesson-vo-sp", "tower-15"])
def test_lesson_and_tower_delegate_to_super(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, label: str) -> None:
    client = FakeClient()
    adv = _make_advisor(monkeypatch, tmp_path, client)
    adv.on_round_start(1, {"exam": label})
    called: list[str] = []

    def fake_super(self: Any, state: Any, memory: Any, previews: Any, legal: list[Action]) -> Decision:
        called.append(label)
        return Decision(action=legal[0], reason="super", source="search")

    monkeypatch.setattr(ge.SearchAdvisor, "decide", fake_super)
    d = adv.decide(_fake_state(), SimpleNamespace(turn=1), None, [Action.skip()])
    assert d.source == "search" and called == [label] and not client.decides


def test_missing_binary_or_error_falls_back_cleanly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # 1. 缺二进制：退回父类
    monkeypatch.setenv("HIRO_BENCH_ADVISOR", "0")
    monkeypatch.setenv("HIRO_GAKUMAS_ENGINE_BIN", str(tmp_path / "does-not-exist"))
    adv = ge.GakumasEngineAdvisor()
    adv.on_round_start(1, {"exam": "r1"})
    monkeypatch.setattr(
        ge.SearchAdvisor,
        "decide",
        lambda self, s, m, p, lg: Decision(action=lg[-1], reason="fallback", source="bench"),
    )
    d = adv.decide(_fake_state(), SimpleNamespace(turn=1), None, [Action.play_card(0), Action.skip()])
    assert d.source == "bench"

    # 2. 运行出错：记录 warning 并退回父类
    bad = FakeClient(raise_on_decide=ge.GakumasEngineError("boom"))
    adv2 = _make_advisor(monkeypatch, tmp_path, bad)
    adv2.on_round_start(1, {"exam": "r1"})
    d2 = adv2.decide(_fake_state(), SimpleNamespace(turn=1), None, [Action.play_card(0), Action.skip()])
    assert d2.source == "bench" and any("gakumas-engine" in w for w in d2.warnings)


def test_budget_clamp_and_rejected_action_undo_and_client_replacement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # 1. budget_ms 上限钳制在 2100ms（避免上游 seedlock clamp min > max panic）
    monkeypatch.setenv("HIRO_GAKUMAS_ENGINE_BUDGET_MS", "5000")
    assert ge.configured_budget_ms() == 2100

    # 2. 引擎返回非法动作被宿主拒绝时，必须调用 undo 回滚子进程状态
    bad_act = FakeClient(reply={"ok": True, "action": ["play", 99], "elapsed_ms": 2.0, "rollouts": 10})
    adv = _make_advisor(monkeypatch, tmp_path, bad_act)
    adv.on_round_start(1, {"exam": "r1", "deck": [("p_card-01-act-1_001", 1)]})
    monkeypatch.setattr(
        ge.SearchAdvisor,
        "decide",
        lambda self, s, m, p, lg: Decision(action=lg[-1], reason="fallback", source="bench"),
    )
    d = adv.decide(_fake_state(), SimpleNamespace(turn=1), None, [Action.play_card(0), Action.skip()])
    assert d.source == "bench" and bad_act.undos == 1

    # 3. 子进程死亡被替换后，_ge_began 必须重置，新进程会先收到 begin
    dead = FakeClient()
    dead.alive = False
    fresh = FakeClient()
    adv._ge_client = dead  # type: ignore[assignment]
    adv._ge_began = True
    monkeypatch.setattr(ge, "ensure_master_pack", lambda exe: tmp_path / "m.gkmp")
    monkeypatch.setattr(ge, "GakumasEngineClient", lambda *a, **kw: fresh)
    d2 = adv.decide(
        _fake_state(), SimpleNamespace(turn=1), None, [Action.play_card(0), Action.play_card(1), Action.skip()]
    )
    assert d2.source == "plugin" and d2.problems() == [] and len(fresh.begins) == 1


def test_subprocess_client_json_lines_roundtrip(tmp_path: Path) -> None:
    """用 Python 模拟 `gakumas serve` 子进程，跨平台验证真实管道握手 / begin / decide / undo / quit。"""
    server_py = tmp_path / "fake_server.py"
    server_py.write_text(
        """
import json, sys
print(json.dumps({"ok": True, "ready": True, "protocol": 1, "threads": 4, "nn_loaded": False, "load_ms": 12.0}), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    cmd = req.get("cmd")
    if cmd == "ping":
        print(json.dumps({"ok": True, "pong": True}), flush=True)
    elif cmd == "begin":
        print(json.dumps({"ok": True, "mode": req.get("mode")}), flush=True)
    elif cmd == "decide":
        act = req["obs"]["legal"][0]
        print(json.dumps({"ok": True, "action": act, "elapsed_ms": 2.1, "rollouts": 42, "locked": True, "seed": 7, "burn": 33}), flush=True)
    elif cmd == "undo":
        print(json.dumps({"ok": True, "restored": True}), flush=True)
    elif cmd == "quit":
        print(json.dumps({"ok": True}), flush=True)
        break
""",
        encoding="utf-8",
    )
    if sys.platform.startswith("win"):
        exe = tmp_path / "gakumas.cmd"
        exe.write_text(f'@echo off\r\n"{sys.executable}" "{server_py}" %*\r\n', encoding="utf-8")
    else:
        exe = tmp_path / "gakumas"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{server_py}" "$@"\n', encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    dummy_master = tmp_path / "master.gkmp"
    dummy_master.write_bytes(b"GKMP")
    client = ge.GakumasEngineClient(exe, dummy_master, threads=4)
    try:
        assert client.alive and client.ready_info["protocol"] == 1
        assert client.call({"cmd": "ping"})["pong"] is True
        client.begin(mode="seedlock-fast", budget_ms=300, loadout={"deck_cards": []})
        rep = client.decide({"legal": [["play", 0], ["end"]]})
        assert rep["action"] == ["play", 0] and rep["locked"] is True
        assert client.undo() is True
    finally:
        client.close()
    assert not client.alive
