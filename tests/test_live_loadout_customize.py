"""12-25 选拔 3（trace 20261225-184247-d9cd-r2）：特別指導给「巻き返し」做了 3 级定制（全卡 +5），现拼编成只给了 (卡, 强化)，
引擎不知道有定制，每次加分低算 3–16%。"""

from types import SimpleNamespace as NS

import pytest

pytest.importorskip("hiro.bench_bridge")

import hiro.bench_bridge.advisor as A  # noqa: E402
from hiro.search.loadout import parse_deck_entry  # noqa: E402

MAKI, ALBUM = "p_card-03-men-1_050", "p_card-00-sup-3_026"
GROW = "p_card_custom-wrapper-p_card-03-men-1_050-c-01"
USES = "p_card_custom-100-g_effect-effect_add-e_effect-exam_playable_value_add-01"


def _session(rows):
    return NS(state=NS(produce={"deck": rows}))


def test_customized_cards_are_written_into_the_loadout():
    rows = [
        {"card_id": MAKI, "upgrade": 1, "customized": True, "customize": {GROW: 3}},
        {"card_id": MAKI, "upgrade": 1, "customized": False},
        {"card_id": ALBUM, "upgrade": 1, "customized": True, "customize": {USES: 1}},
        {"card_id": "p_card-03-act-3_055", "upgrade": 0},
    ]
    deck = [(r["card_id"], r["upgrade"]) for r in rows]
    got = [parse_deck_entry(e) for e in A.deck_entries(deck, _session(rows))]
    assert got == [(MAKI, 1, {GROW: 3}), (MAKI, 1, {}), (ALBUM, 1, {USES: 1}), ("p_card-03-act-3_055", 0, {})]


def test_deck_without_ledger_stays_plain():
    deck = [(MAKI, 1), ("p_card-03-act-3_055", 0)]
    want = [f"{MAKI}+1", "p_card-03-act-3_055"]
    assert A.deck_entries(deck, None) == want
    assert A.deck_entries(deck, _session([])) == want
    # 回忆带来的定制只知道「做过」、不知道哪一项：不瞎填
    assert A.deck_entries(deck, _session([{"card_id": MAKI, "upgrade": 1, "customized": True}])) == want


def test_upgrade_must_match():
    """账本里定制的是 + 版，牌组里没强化的那张不套用。"""
    rows = [{"card_id": MAKI, "upgrade": 1, "customize": {GROW: 3}}]
    assert A.deck_entries([(MAKI, 0)], _session(rows)) == [MAKI]


@pytest.mark.sim_master
def test_engine_gets_the_customize_counts():
    from hiro.search.loadout import customize_counts

    cid, up, cz = parse_deck_entry(A.deck_entries([(MAKI, 1)], _session([{"card_id": MAKI, "upgrade": 1, "customize": {GROW: 3}}]))[0])  # fmt: skip
    assert sorted(customize_counts(cid, up, cz) or []) == [0, 0, 3]


@pytest.mark.sim_master
@pytest.mark.bench_on
def test_live_loadout_carries_customize(monkeypatch):
    adv = A.BenchAdvisor.__new__(A.BenchAdvisor)
    rows = [{"card_id": MAKI, "upgrade": 1, "customize": {GROW: 3}}]
    row = {"produceExamBattleConfigId": "bc", "produceExamBattleNpcGroupId": "npc", "number": 1}
    monkeypatch.setattr("hiro.search.exam_env.audition_row", lambda *a, **k: row)
    monkeypatch.setattr(
        "hiro.search.loadout.run_loadout", lambda *a, **k: ({"items": (), "supports": (), "skills": ()}, [])
    )
    monkeypatch.setattr(A.BenchAdvisor, "_exam_permils", lambda self: ({"Vo": 1, "Da": 1, "Vi": 1}, ""))
    monkeypatch.setattr(A.BenchAdvisor, "_npc_permil", lambda self, lo: None)
    adv.__dict__.update(label="nia-mid2", exam={"idol": "i_card-x", "produce": "produce-004"}, deck=[(MAKI, 1)],
                        _number=1, _session=_session(rows), _opening=None)  # fmt: skip
    lo = adv._live_exam_loadout({"num": {"stamina": 30, "max_stamina": 30}})
    assert lo is not None and [parse_deck_entry(e) for e in lo["produce_cards"]] == [(MAKI, 1, {GROW: 3})]
