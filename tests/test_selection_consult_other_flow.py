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
    """每张按最贵的一项做满算、取前两张：巻き返し 40+40+70、心のアルバム 100 → 250P，减第 13–18 天进账 90P。"""
    s = _state(DECK, 500)
    reserve, why = pd._guidance_reserve(s, pd.produce_state(s), True)
    assert reserve == 160, why


def test_upgrade_does_not_eat_the_reserve(pd):
    d = pd.decide("CONSULT", _state(DECK, 250))  # 250 − 160 = 90 < 100
    assert d.action.kind.value == "ShopEnd", d.reason
    assert "预留 160P" in d.reason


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


def test_interval_sim_plan_upgrades_by_guide():
    """本战轮间的模拟方案（plan_tiered）也用同一张攻略表；不给表时照旧只认广的。"""
    from hiro.sim.interval import upgrade_target

    assert upgrade_target(DECK) is None
    assert upgrade_target(DECK, dict(GUIDE)) == ("p_card-03-act-1_044", 0)
