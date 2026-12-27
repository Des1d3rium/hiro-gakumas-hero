"""任务 ②：这一局的编成 → 合成开局的 P 道具 / 支援卡 / 回忆附魔。"""

from typing import Any

from hiro.search import loadout as lo

import pytest

pytestmark = pytest.mark.sim_master


def test_memory_ability_text_maps_to_hif_skill():
    sid = next(s for s, d in lo.hif_memory_skills().items() if "デイドリーミング使用後" in d)
    ocr = "試験ごとに、以降1回まで、デイドリーミング 使用後、ランダムな山札か捨札の眠気を除外に移動 H.I.F専用 重複発動不可"
    assert lo.skills_from_abilities([ocr, "初期ダンス上昇+20", ocr]) == [sid]


def test_run_loadout_from_plan_and_ledger():
    plan = {
        "support": {
            "own": [{"support_card_id": "s_card-3-0029", "level": 60}],
            "rental": {"support_card_id": "s_card-3-0010", "level": 60},
        },
        "memory": {"chosen": [{"card_id": "x", "abilities": ["以降1回まで、デイドリーミング使用後、眠気を除外"]}]},
    }
    got, notes = lo.run_loadout({"items": ["pitem_02-3-062-0"]}, plan)
    assert got["items"] == ("pitem_02-3-062-0",)
    assert [s["_supportCardId"] for s in got["supports"]] == ["s_card-3-0029", "s_card-3-0010"]
    assert len(got["skills"]) == 1 and not notes


def test_missing_sources_are_empty_not_template():
    got, notes = lo.run_loadout({}, None)
    assert got == {"items": (), "supports": (), "skills": ()} and len(notes) == 2


def _skill(card: str) -> str:
    return next(s for s, d in lo.hif_memory_skills().items() if f"まで、{card}使用後" in d)


def test_truncated_ability_text_still_maps_by_card_name():
    """12-25 选拔：长能力在回忆页被截成「…もっとみる」，「使用後」没读到，整条附魔丢了（本战也走这里）。"""
    ocr = "試験ごとに、以降1回まで、はじけるパッションスキルカード使用数追加+1・スキルもっとみる"
    assert lo.skills_from_abilities([ocr]) == [_skill("はじけるパッション")]
    # 属性词条 / 别的开场能力里没有考试附魔的字样：不认
    assert (
        lo.skills_from_abilities(["初期ダンス上昇+15", "ビジュアルパラメータボーナス+1.4%", "はじけるパッション"]) == []
    )


def _icon(name, value=1, unit="stack", type_=None):
    return {"type": type_, "name": name, "value": value, "unit": unit}


def test_start_skills_checked_against_first_screen():
    a, b = _skill("はじけるパッション"), _skill("存在感")
    screen = [_icon("指針解除", 0, "stack", "ProduceExamEffectType_ExamStanceReset"), _icon("はじけるパッション")]
    assert lo.start_skills((), screen, first=True)[0] == (a,)  # 方案里没有（没读到 / 没方案）：按画面补
    assert lo.start_skills((a,), screen, first=True) == ((a,), "")
    assert lo.start_skills((a, b), screen, first=True) == ((a, b), "")  # 画面少认出一个：不删
    got, why = lo.start_skills((b,), screen, first=True)  # 完全不同 = 手动换过回忆
    assert got == (a,) and "はじけるパッション" in why
    assert lo.start_skills((b,), [], first=True) == ((b,), "")  # 画面没认出：按方案
    # 还有没认出卡名的图标：可能就是方案里那个，不能判成方案过期
    assert set(lo.start_skills((b,), [*screen, _icon(None, None, "none")], first=True)[0]) == {a, b}


def test_start_skills_ignores_card_effects():
    """出过的持续效果卡在状态栏也用卡名图标（永久的没有次数、限时的是回合数），不是回忆附魔。"""
    assert lo.start_skills((), [_icon("はじけるパッション")], first=False)[0] == ()
    icons = [_icon("モチベ", None, "none"), _icon("デイドリーミング", 3, "turns"), _icon("第一印象", 50, "percent")]
    assert lo.start_skills((), icons, first=True)[0] == ()


HIRO3, HIRO_LOGIC = "i_card-shro-3-012", "i_card-shro-3-007"  # アノマリー / ロジック
POUCH_02 = "customize_pitem-02-04-3-003"  # 账本里一律记成ロジック的写法（12-25 以前）


def test_custom_pitem_follows_idol_plan():
    """12-25 选拔 2：広（アノマリー）的ポーチ记成ロジック版，引擎拿到的是好印象・やる気。"""
    moja = "customize_pitem-02-04-3-003_00-04-2-004_02-02-1-001_00-04-4-001"
    got = lo.run_loadout({"items": ["pitem_x", moja]}, None, idol=HIRO3)[0]["items"]
    assert got == ("pitem_x", "customize_pitem-03-04-3-003_00-04-2-004_03-03-1-001_00-04-4-001")
    assert lo.run_loadout({"items": [moja]}, None, idol=HIRO_LOGIC)[0]["items"] == (moja,)
    assert lo.run_loadout({"items": [moja]}, None)[0]["items"] == (moja,)  # 不知道偶像：不动


def test_next_exam_enchants_from_custom_pitem():
    """「次の試験開始時」的加成 = 这一段道具的触发次数（按主数据封顶），引擎不会自己算。"""
    enc = "enchant-customize_pitem-03-04-3-001-enc01"
    f = lambda item, *t: lo.next_exam_enchants({"items": [item], "pitem_triggers": list(t)}, HIRO3)[0]  # noqa: E731
    assert f(POUCH_02, "present@8", "lesson@9", "lesson@11") == [enc, enc]
    assert f(POUCH_02, "lesson@9", "lesson@11", "lesson@12") == [enc, enc]  # プロデュース中2回
    assert f(POUCH_02, "shop@12") == [] and f(POUCH_02) == [] and f("pitem_x", "lesson@9") == []
    moja = "customize_pitem-02-04-3-003_00-04-2-004_02-02-1-001"
    assert f(moja, "lesson@15") == [] and len(f(moja, "shop@16")) == 1  # もじゃ（黄）认相談
    # 最后一段（以降の試験開始時）引擎自己算，这里不能再加一份
    assert f(moja + "_00-04-4-001", "shop@16") == []


def test_next_exam_enchants_explain_themselves():
    f = lambda **k: lo.next_exam_enchants({"items": [POUCH_02], **k}, HIRO3)[1]  # noqa: E731
    assert "2 份" in (f(pitem_triggers=["lesson@9", "lesson@11"]) or "")
    assert "没有触发记录" in (f() or "")  # 旧版本记的账本续跑
    assert "没记全" in (f(pitem_triggers=["unrecorded"]) or "")
    said = f(pitem_triggers=["unrecorded", "lesson@11"]) or ""
    assert "1 份" in said and "没记全" in said
    assert f(pitem_triggers=None) is None  # run_loadout 已经说了（选拔、本战都要看到）
    assert any(
        "没读到" in n for n in lo.run_loadout({"items": [POUCH_02], "pitem_triggers": None}, None, idol=HIRO3)[1]
    )
    assert f(pitem_triggers=["shop@12"]) is None  # 确实没触发
    assert lo.next_exam_enchants({"items": ["pitem_x"]}, HIRO3) == ([], None)


def test_next_exam_enchants_reach_the_engine():
    """真开一局：两份「参数增加+4」让同一张牌的加分按份数增加。"""
    from hiro.bench_bridge.advisor import round_key
    from hiro.search.exam_env import audition_row, exam_env

    row = audition_row(HIRO3, "produce-007", round_key("qualify-2"), None)
    encs = lo.next_exam_enchants({"items": [POUCH_02], "pitem_triggers": ["lesson@9", "lesson@11"]}, HIRO3)[0]
    base = {"idol_card_id": HIRO3, "produce_id": "produce-007", "round": "qualify-2", "produce_cards": ["p_card-03-act-0_043"] * 8,
            "starting_stamina": 40, "max_stamina": 40, "score_bonus_permils": [10000] * 3,
            "exam": {"produce_exam_battle_config_id": row["produceExamBattleConfigId"]}}  # fmt: skip

    def gain(enchants):
        rx: Any = exam_env({**base, "start_enchant_ids": enchants}, 7).rx
        rx.advance()
        before = rx.score
        rx.step(next(a for a in rx.legal_actions() if a[0] == "play"))
        return rx.score - before

    none, one, two = gain([]), gain(encs[:1]), gain(encs)
    assert len(encs) == 2 and none < one < two
