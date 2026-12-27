"""考试引擎：从随机池（ProduceCardPool）生成卡。

以前两个后端都不认检索位置「随机池」：初星スペシャル青汁、花萌ゆ季節、H.I.F 応援棒（开考把牌补足到 22 张）什么都不生成，也不报。
规则和掷随机数的次数同 GKMS 的 apply_card_create_search（H.I.F 题库逐步对照：89 次生成的卡全部相同）。
Python / Rust 两个后端都要这样。"""

import json

import hiro.sim  # noqa: F401  把 vendor/gakumas-player 放上 sys.path

import pytest

pytestmark = pytest.mark.sim_master  # 真跑模拟：要主数据（fetch_master.py）

CARD = "p_card-01-act-1_002"
JUICE = "pdrink_00-3-005"  # 初星スペシャル青汁：随机一张 SSR（强化）进手牌
JUICE_PLAY = "pdrink_00-3-013"  # 初星スペシャル青汁X：生成的卡直接使用
PENLIGHT = "pitem_01-3-266-0"  # H.I.F 応援棒：开考把牌补足到 22 张
LOGIC = 3  # 主数据 ProducePlanType：1 共通、2 センス、3 ロジック、4 アノマリー


def _exam(plan=LOGIC, seed=1, deck=12, **kw):
    from gakumas_exam.master import load
    from gakumas_exam.setup import new_exam

    return new_exam(None, load(), seed, deck=[(CARD, 0)] * deck, turn_types=[1] * 9, stamina=30, plan_type=plan, **kw)


def _state(ex, backend):
    from gakumas_exam import native

    return json.loads(ex.export_json()) if backend == "rust" else native.export_state(ex)


def _guids(ex, backend):
    return {c["guid"] for c in _state(ex, backend)["cards"]}


def _use(ex, backend):
    """喝第一瓶饮料，返回新生成的卡。"""
    old = _guids(ex, backend)
    ex.step(("drink", 0))
    return [c for c in _state(ex, backend)["cards"] if c["guid"] not in old]


@pytest.fixture(params=["python", "rust"])
def backend(request):
    if request.param == "rust" and not _rust_has_pool():
        pytest.skip("没装 gakumas_exam_rs，或是不认随机池的旧包")
    return request.param


def _rust_has_pool():
    from gakumas_exam import native

    if not native.available():
        return False
    rx = native.to_native(_exam(drinks=[JUICE]))
    return bool(_use(rx, "rust")) or rx.unimplemented > 0


def _on(ex, backend):
    from gakumas_exam import native

    return native.to_native(ex) if backend == "rust" else ex


@pytest.mark.parametrize("plan", [2, 3, 4])
def test_drink_makes_one_card_of_own_plan(backend, plan):
    from gakumas_exam.master import load

    got = set()
    for seed in range(1, 13):
        ex = _on(_exam(plan, seed, drinks=[JUICE]), backend)
        n = len(_state(ex, backend)["zones"]["hand"])
        (c,) = _use(ex, backend)
        st = _state(ex, backend)
        assert len(st["zones"]["hand"]) == n + 1
        assert st["cards"][st["zones"]["hand"][-1]]["guid"] == c["guid"]
        row = load().card(c["card_id"], 1)
        assert row["planType"] in (1, plan)
        got.add(row["planType"])
    assert plan in got  # 不是只剩共通卡


def test_created_card_can_be_used_at_once(backend):
    ex = _on(_exam(drinks=[JUICE_PLAY]), backend)
    (c,) = _use(ex, backend)
    if backend == "rust":
        ex.advance()
    st = _state(ex, backend)
    assert c["guid"] not in [st["cards"][i]["guid"] for i in st["zones"]["hand"]]  # 已经打出去了


@pytest.mark.parametrize(("deck", "total"), [(12, 22), (21, 22), (22, 22), (25, 25)])
def test_penlight_fills_deck_up_to_22(backend, deck, total):
    ex = _on(_exam(2, deck=deck, items=[PENLIGHT]), backend)
    ex.advance() if backend == "rust" else None
    st = _state(ex, backend)
    assert sum(len(z) for z in st["zones"].values()) == total


def test_backends_agree_step_by_step():
    from gakumas_exam import native

    if not _rust_has_pool():
        pytest.skip("没装 gakumas_exam_rs，或是不认随机池的旧包")
    for seed in range(1, 6):
        ex = _exam(2, seed, drinks=[JUICE, JUICE_PLAY], items=[PENLIGHT])
        rx = native.to_native(ex)
        for _ in range(12):
            assert not native.diff(native.export_state(ex), json.loads(rx.export_json()))
            if rx.ended:
                break
            a = rx.legal_actions()[-2 if len(rx.legal_actions()) > 1 else 0]
            ex.step(a)
            ex.advance()
            rx.step(a)
            rx.advance()


def test_unknown_pool_is_reported(monkeypatch):
    ex = _exam(drinks=[JUICE])
    real = ex.master.get
    monkeypatch.setattr(ex.master, "get", lambda t, k, *a: None if t == "ProduceCardPool" else real(t, k, *a))
    assert not _use(ex, "python")
    assert any(e["kind"] == "unimplemented" for e in ex.events)


def test_plan_types_match_master_enum():
    """引擎按主数据枚举筛流派（共通是 1）：传「第几个流派」会给ロジック偶像发センス的卡。"""
    from hiro.search.exam_env import PLAN_TYPES

    from gakumas_exam.master import E

    enum = E("ProducePlanType")
    assert {k.removeprefix("ProducePlanType_"): v for k, v in PLAN_TYPES.items()} == {
        k: enum[k] for k in ("Common", "Plan1", "Plan2", "Plan3")
    }


def test_finals_opening_uses_idol_plan():
    """本战合成开局的模板是ロジック的：给了偶像流派就按它筛生成的卡。"""
    from hiro.bench_bridge.advisor import _plan_number
    from hiro.sim import interval as iv

    base = iv.R2Setup(deck=[(CARD, 0)] * 22, drinks=[], hp=30, max_hp=30, permil={"Vo": 1000, "Da": 1000, "Vi": 1000})
    sense = iv._with(base, plan=_plan_number("i_card-atbm-3-015"))
    assert base.key() != sense.key()
    assert iv._opening_cached(base.key(), base)["scalars"]["planType"] == LOGIC
    assert iv._opening_cached(sense.key(), sense)["scalars"]["planType"] == sense.plan
    assert _plan_number(None) is None


def test_random_deck_position_can_be_the_bottom(backend):
    """现在的主数据开了 fixMoveCardDeckRandomPositionEnable：放进山札随机位置时可以落在最底下。"""
    bottom = 0
    for seed in range(1, 13):
        ex = _on(_exam(2, seed, items=[PENLIGHT]), backend)
        ex.advance()
        st = _state(ex, backend)
        deck = [st["cards"][i] for i in st["zones"]["deck"]]
        bottom += deck[-1]["card_id"] != CARD
    assert bottom
