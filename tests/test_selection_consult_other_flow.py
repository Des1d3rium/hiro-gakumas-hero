"""12-25 篠澤広【褪色】H.I.F 选拔第 12 天相談（trace 20261225-184247-d9cd-r1 seq 357–361）：600P 只删了 眠気，剩 500P 就结束。
① 强化只认广的やる気表，別的流派从不买；② 给特別指導的预留也只认广的定制表，算成 0P（第 19 天实际花了 250P）；
③ 「交換済」的删除又被选了一次。"""

from hiro.contracts import GameState

import pytest

pytestmark = pytest.mark.master

SHRO = "i_card-shro-3-012"
MAKIKAESHI, ALBUM, NEMUKE = "p_card-03-men-1_050", "p_card-00-sup-3_026", "p_card-00-acc-0_002"
IDOL_CARD = "p_card-03-ido-3_135"
# trace 里删完 眠気 之后的牌组
DECK = [("p_card-03-act-3_055", 0), ("p_card-03-act-3_056", 0), ("p_card-03-sup-3_194", 1), ("p_card-03-act-1_044", 0),
        ("p_card-03-act-0_043", 0), ("p_card-03-act-0_043", 0), (ALBUM, 1), (IDOL_CARD, 1), ("p_card-03-men-3_061", 1),
        ("p_card-03-men-3_062", 0), ("p_card-03-men-2_076", 1), ("p_card-03-men-2_077", 0), ("p_card-03-men-2_080", 1),
        ("p_card-03-men-2_112", 1), (MAKIKAESHI, 1), ("p_card-03-men-0_044", 0), ("p_card-03-men-0_045", 0),
        ("p_card-00-men-3_005", 1)]  # fmt: skip
GUIDE = {"p_card-03-act-1_044": 0.41, "p_card-03-act-3_055": 0.36, "p_card-03-men-3_062": 0.19, MAKIKAESHI: 0.64}


@pytest.fixture
def pd(monkeypatch):
    from hiro.brain.deciders import ProduceDeciders
    from hiro.brain.state import profile_for

    monkeypatch.setenv("HIRO_HIF_GUIDES", "1")
    monkeypatch.setenv("HIRO_PRODUCE_LLM", "all")
    monkeypatch.setattr(ProduceDeciders, "_upgrade_guide", lambda self, state: dict(GUIDE))  # 攻略包不进测试
    monkeypatch.setattr("hiro.brain.idol_know.lookup", lambda *a, **k: [])
    out = ProduceDeciders(profile_for(SHRO), object())  # 有 LLM：特別指導会问它
    monkeypatch.setattr(ProduceDeciders, "_consult_drinks", lambda self, *a, **k: None)
    return out


def _state(deck, p, *, upgrade=None, delete=None, step=12, mode="produce-007"):
    produce = {"idol_card_id": SHRO, "mode": mode, "step": step, "stamina": 13, "max_stamina": 42, "produce_point": p,
               "star": 0, "params": {"Vo": 1448, "Da": 729, "Vi": 835}, "growth_permil": {}, "rerolls_left": 0,
               "excludes_left": 0, "deck": [{"card_id": c, "upgrade": u} for c, u in deck]}  # fmt: skip
    services = {"upgrade": {"price": 100, "available": True, "used": False, **(upgrade or {})},
                "delete": {"price": 125, "available": True, "used": True, **(delete or {})}}  # fmt: skip
    return GameState(produce=produce, page_fields={"shelf": [], "services": services})


def test_other_flow_buys_upgrade(pd):
    d = pd.decide("CONSULT", _state(DECK, 500))
    assert d.action.kind.value == "ShopUpgradeCard", d.reason
    assert DECK[d.action.args["card_index"]][0] == "p_card-03-act-1_044"  # 没强化的卡里攻略占比最高


def test_reserve_covers_what_guidance_spends(pd):
    """总级数全用上、取最贵的两张：巻き返し 40+40+70、盛り上げ上手 2 级分给两项 70+70 → 290P，减第 13–18 天进账 90P。"""
    s = _state(DECK, 500)
    reserve, why = pd._guidance_reserve(s, pd.produce_state(s), True)
    assert reserve == 200, why


def test_upgrade_does_not_eat_the_reserve(pd):
    d = pd.decide("CONSULT", _state(DECK, 290))  # 290 − 200 = 90 < 100
    assert d.action.kind.value == "ShopEnd", d.reason
    assert "预留 200P" in d.reason


def test_max_cost_splits_levels_between_options():
    """一张卡的总级数可以分给几项；每项只能从前往后做，不能只挑后面贵的那级。"""
    from hiro.brain.guidance_plan import max_cost

    def o(room, *costs):
        return {"room": room, "opts": [{"costs": list(c)} for c in costs]}

    assert max_cost(o(2, [70], [70], [70])) == 140
    assert max_cost(o(3, [40, 40, 70], [60])) == 150
    assert max_cost(o(2, [40, 40, 70], [60])) == 100
    assert max_cost(o(3, [30])) == 30


def test_nemuke_does_not_eat_the_reserve(pd):
    """预留对删卡同样算数（和广一样）：P 不够两头时先保特別指導。"""
    d = pd.decide("CONSULT", _state([*DECK, (NEMUKE, 0)], 290, delete={"used": False, "price": 100}))
    assert d.action.kind.value == "ShopEnd", d.reason


def test_idol_with_own_table_reserves_by_it(pd, monkeypatch):
    """偶像有自己的定制表：按表里的卡和级数留，不估。"""
    table = [(MAKIKAESHI, "巻き返し", ("元気",), "")], {MAKIKAESHI: (1, False)}
    monkeypatch.setattr("hiro.brain.idol_know.customize_plan", lambda *a, **k: table)
    monkeypatch.setattr("hiro.brain.deciders._customize_cost", lambda cid, keys, n: 140)
    s = _state(DECK, 500)
    assert pd._guidance_reserve(s, pd.produce_state(s), True)[0] == 50


def test_no_reserve_when_guidance_would_do_nothing(pd):
    """没有 LLM、也没有这个偶像的定制表：特別指導什么都不会做，不留。"""
    pd.llm = None
    s = _state(DECK, 500)
    assert pd._guidance_reserve(s, pd.produce_state(s), True)[0] == 0


def test_used_services_are_not_offered_again(pd):
    deck = [*DECK, (NEMUKE, 0)]
    d = pd.decide("CONSULT", _state(deck, 900, upgrade={"used": True}))
    assert d.action.kind.value == "ShopEnd", d.reason


def test_unused_delete_still_goes_first(pd):
    deck = [*DECK, (NEMUKE, 0)]
    d = pd.decide("CONSULT", _state(deck, 600, delete={"used": False, "price": 100}))
    assert d.action.args == {"service": "delete", "card_index": len(DECK)}, d.reason


def test_nothing_left_to_upgrade(pd):
    d = pd.decide("CONSULT", _state([(c, 1) for c, _ in DECK], 900))
    assert d.action.kind.value == "ShopEnd", d.reason


def test_interval_fallback_uses_the_same_guide(pd):
    """本战轮间兜底也调同一个选法：別的流派一样按攻略。"""
    s = _state(DECK, 500, mode="produce-008", step=8)
    ps = pd.produce_state(s)
    assert pd._upgrade_pick(s, ps)[0] == 3


def test_interval_sim_gets_the_guide(pd, monkeypatch):
    """_interval_by_sim 真的把攻略表交给 plan_tiered；广 / 开关关着时不给。"""
    from hiro.sim import interval as iv

    seen = []
    monkeypatch.setattr(iv, "plan_tiered", lambda *a, **k: seen.append(k["upgrade_guide"]))
    monkeypatch.setattr("hiro.brain.deciders._sim_ready", lambda: True)
    s = _state(DECK, 500, mode="produce-008", step=8)
    for flag in ("1", "0"):
        monkeypatch.setenv("HIRO_HIF_GUIDES", flag)
        assert pd._interval_by_sim(s, pd.produce_state(s), set(), {}) is None
    assert seen == [GUIDE, None]


def test_interval_sim_plan_upgrades_by_guide():
    """本战轮间的模拟方案（plan_tiered）也用同一张攻略表；不给表时照旧只认广的。"""
    from hiro.sim.interval import upgrade_target

    assert upgrade_target(DECK) is None
    assert upgrade_target(DECK, dict(GUIDE)) == ("p_card-03-act-1_044", 0)
