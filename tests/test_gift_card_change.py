"""差し入れ触发インコ（黄）时的换卡：礼物箱 → 选卡 → 饮料已满 → 获得演出 → 换卡两步 → 回礼物箱。

实机顺序取自 20261129-232554-1cbb-r3 seq 130–146（第 16 天）：「饮料已满 → 获得演出」「获得演出 → 换卡」都不在转移图里，
seq 142 画面已经读出 3 张候选，状态还停在饮料已满，决策只能等；seq 146 换完回礼物箱又记了一次 page_misjudged。
"""

from hiro.brain.deciders import ProduceDeciders
from hiro.brain.state import CAMPUS_HIRO
from hiro.contracts import ActionKind, GameState, Observation, PageObs
from hiro.loop.reduce import reduce
from hiro.loop.transitions import allowed
from hiro.produce.hif import HifCore

import pytest
from test_card_change_strategy import BASIC, DAYDREAM, HIGH, StubCtx, StubSession, _route_card_ops  # noqa: F401

CANDS = [{"index": i, "card_id": c, "upgrade": 0, "center": [223 + 139 * i, 899]} for i, c in enumerate((HIGH, BASIC, DAYDREAM))]  # fmt: skip


@pytest.mark.parametrize(
    "seq",
    [
        ["GIFT", "SELECT_CARD", "ACQUIRE", "PDRINK_MAX", "ACQUIRE", "SKILL_CARD_CHANGE_1", "SKILL_CARD_CHANGE_2", "GIFT"],
        ["GIFT", "SELECT_CARD", "ACQUIRE", "GIFT", "ACTION_SELECT"],
        ["PDRINK_MAX_CONFIRM", "ACQUIRE", "GIFT"],
        ["PDRINK_MAX", "SKILL_CARD_CHANGE_1"],  # 获得演出没拍到
        ["GIFT", "SKILL_CARD_CHANGE_1"],
        ["SELECT_CARD", "SKILL_CARD_ENHANCE", "GIFT"],
    ],
)  # fmt: skip
def test_gift_change_pages_are_normal(seq):
    assert [(a, b) for a, b in zip(seq, seq[1:]) if not allowed(a, b)] == []  # noqa: RUF007


def test_unrelated_jumps_still_debounced():
    assert not allowed("PDRINK_MAX", "SKILL_CARD_CHANGE_2") and not allowed("SKILL_CARD_CHANGE_1", "GIFT")
    assert not allowed("GIFT", "HIF_EXAM")


def test_candidates_reach_state_on_first_frame():
    """seq 137–142 的观测：换卡页第一帧的候选就要进状态，决策按候选选，不是「候选未识别」。"""
    st = GameState()
    pages = ["PDRINK_MAX", "PDRINK_MAX", "unknown", "ACQUIRE", "ACQUIRE", "unknown", "SKILL_CARD_CHANGE_1"]
    for i, page in enumerate(pages):
        fields = {"candidates": CANDS} if page == "SKILL_CARD_CHANGE_1" else {}
        st = reduce(st, Observation(seq=i, t=float(i), page=PageObs(page, "produce"), fields=fields))
    assert st.page.name == "SKILL_CARD_CHANGE_1"
    d = ProduceDeciders(CAMPUS_HIRO, None).decide("SKILL_CARD_CHANGE_1", st)
    assert d.action.kind is ActionKind.CHANGE_CARD


def _pick(cands):
    return ProduceDeciders(CAMPUS_HIRO, None).decide(
        "SKILL_CARD_CHANGE_1", GameState(page_fields={"candidates": cands})
    )


def test_unread_candidate_not_preferred():
    """没认出的候选不能胜过认出的（本机 10 次实机记录都选了没认出的那张：排序借用了「没认出的不删」那一档）。"""
    cands = [{"index": 0, "card_id": BASIC, "upgrade": 0}, {"index": 1, "card_id": None}, {"index": 2, "card_id": HIGH, "upgrade": 0}]  # fmt: skip
    d = _pick(cands)
    assert d.action.args["pick_index"] in (0, 2) and "1 张没认出" in " ".join(d.warnings)


def test_all_unread_takes_game_recommendation():
    cands = [{"index": i, "card_id": None, "recommended": i == 2} for i in range(3)]
    d = _pick(cands)
    assert d.action.args == {"stage": 1, "pick_index": 2} and d.source == "fallback"
    assert _pick([{**c, "recommended": False} for c in cands]).action.args["pick_index"] == 0


class Frames(StubSession):
    """换卡第 1 步每读一帧换一份候选（最后一份一直保持）。"""

    def __init__(self, frames, grid):
        super().__init__({"SKILL_CARD_CHANGE_2": {"cards": grid}})
        self.frames, self.read = frames, 0

    def observe(self, scene, **kw):
        if scene == "SKILL_CARD_CHANGE_1":
            self.fields_by_page[scene] = {"candidates": self.frames[min(self.read, len(self.frames) - 1)]}
            self.read += 1
        return super().observe(scene, **kw)


GRID = [{"index": 0, "card_id": DAYDREAM, "upgrade": 1}, {"index": 1, "card_id": BASIC, "upgrade": 0}]


def _run(monkeypatch, frames):
    from hiro.produce import hif

    monkeypatch.setattr(hif, "sleep", lambda *_: None)
    st = HifCore.__new__(HifCore)
    st.s = Frames(frames, GRID)
    st.deciders = ProduceDeciders(CAMPUS_HIRO, None, change_controlled=True)
    ctx = StubCtx(stage=1)
    st.on_skill_card_change(ctx)
    return st, ctx


def test_slow_candidates_are_reread(monkeypatch):
    """候选出得慢（6 帧读不到）：接着重读，不盲换第 0 张。"""
    _, ctx = _run(monkeypatch, [[]] * 6 + [CANDS])
    want = _pick(CANDS).action.args["pick_index"]
    assert want != 0 and ctx.calls[0] == ("s1", want)


def test_partly_read_candidates_are_reread(monkeypatch):
    """有一张没认出：先重读，认出来以后按完整的候选选。"""
    part = [CANDS[0], CANDS[1], {**CANDS[2], "card_id": None}]
    st, ctx = _run(monkeypatch, [part, part, CANDS])
    assert ctx.calls[0] == ("s1", 2) and st.s.read >= 3


def test_never_read_still_moves_on_without_losing_core(monkeypatch):
    """一直读不出：第 1 步没有取消键，照旧往下走（不停机）；第 2 步按牌组换出，不动核心卡。"""
    st, ctx = _run(monkeypatch, [[]])
    assert ctx.calls == [("s1", 0), ("s2", BASIC, False)]
    assert st.s.read >= 8
    assert any("候选一直没读出" in w for _, kw in st.s.records if kw.get("decision") for w in kw["decision"].warnings)


UNREAD = [{**c, "card_id": None} for c in CANDS]
PART = [CANDS[0], CANDS[1], UNREAD[2]]


@pytest.mark.parametrize(
    ("frames", "want", "incoming"),
    [
        ([PART, []], _pick(PART).action.args["pick_index"], True),  # 部分认出 → 之后一直空
        ([CANDS, UNREAD], 2, True),  # 完整 → 全没认出
        ([CANDS, PART], 2, True),  # 完整 → 部分认出（没认出的正是最好的那张）
        ([CANDS, []], 2, True),  # 完整 → 空
        ([UNREAD, []], 0, False),
    ],
)
def test_worse_reread_keeps_best_read(monkeypatch, frames, want, incoming):
    """后面的帧读得更差：用读得最好的那次，点的位置、换入目标、记账用的候选都是那一次的。"""
    seen = {}
    real = ProduceDeciders.change_remove
    monkeypatch.setattr(ProduceDeciders, "change_remove", lambda self, state: (seen.update(t=self.change_target), real(self, state))[1])  # fmt: skip
    st, ctx = _run(monkeypatch, frames)
    assert want == ctx.calls[0][1] and ctx.stage1_x == CANDS[want]["center"][0]
    assert seen["t"] == (CANDS[want]["card_id"] if incoming else None)
    assert not any("一直没读出" in w for _, kw in st.s.records for w in kw["decision"].warnings)


def test_full_reread_still_replaces(monkeypatch):
    """新一帧全部认出、只是读数不同：照旧按新读数（mainz3 r3 第一帧读错）。"""
    other = [{**CANDS[0], "card_id": DAYDREAM}, {**CANDS[1]}, {**CANDS[2], "card_id": HIGH}]
    _, ctx = _run(monkeypatch, [CANDS, other])
    assert ctx.calls[0] == ("s1", 0)


def test_fewer_cards_read_does_not_replace(monkeypatch):
    """后一帧漏了一张（只读到 2 张、都认出）：候选至少 3 张，不算新读数。"""
    _, ctx = _run(monkeypatch, [CANDS, CANDS[:2]])
    assert ctx.calls[0] == ("s1", 2)


def test_partial_rereads_count_from_first_partial(monkeypatch):
    """入场慢：空几帧之后才读到一部分，照样从那一帧起再读几帧。"""
    _, ctx = _run(monkeypatch, [[]] * 4 + [PART] * 2 + [CANDS])
    assert ctx.calls[0] == ("s1", 2)


@pytest.mark.parametrize("frames", [[PART, []], [CANDS, []], [CANDS, PART], [PART, CANDS], [[], PART, []]])
def test_trace_steps_stay_in_order(monkeypatch, tmp_path, frames):
    """真实的 Session / TraceWriter：用回较早那一帧的读数时，trace 的步序不重复、不倒退，重放和记录一致，换入的卡对得上。"""
    import json

    from hiro.contracts.trace import TraceWriter
    from hiro.loop.replay import report
    from hiro.loop.session import Session
    from hiro.produce import hif

    import numpy as np

    monkeypatch.setattr(hif, "sleep", lambda *_: None)
    left, ctx = list(frames), StubCtx(stage=1)

    def extract(scene, _img):
        if scene == "SKILL_CARD_CHANGE_1":
            return {"candidates": left.pop(0) if len(left) > 1 else left[0]}, 1.0
        return {"cards": GRID} if scene == "SKILL_CARD_CHANGE_2" else {}, 1.0

    st = HifCore.__new__(HifCore)
    st.s = Session(TraceWriter(tmp_path / "t"), shoot=lambda: np.zeros((1280, 720, 3), np.uint8), extract=extract,
                   classify=lambda: ("GIFT" if len(ctx.calls) > 1 else "SKILL_CARD_CHANGE_2", "produce"), sleep=lambda *_: None)  # fmt: skip
    st.deciders = ProduceDeciders(CAMPUS_HIRO, None, change_controlled=True)
    st.on_skill_card_change(ctx)
    path = next(tmp_path.rglob("steps.jsonl"))
    steps = [json.loads(x) for x in path.read_text(encoding="utf8").splitlines()]
    seqs = [s["seq"] for s in steps]
    assert seqs == sorted(set(seqs))
    assert report(path)["state_mismatch_vs_trace"] == []
    changes = [e for s in steps for e in s.get("events") or [] if e["kind"] == "CARD_CHANGE"]
    assert [e["args"]["card_id"] for e in changes] == [CANDS[ctx.calls[0][1]]["card_id"]]
