"""编成方案给人看的文字只用中文名（12-28 用户：「要你看一下」里的支援卡是日语，看不懂）。
方案文件里存的备注照旧是日文名，在 cmd_plan.summarize 换，所以旧方案不用重新生成。"""

from hiro.cli import catalog, cmd_plan

import pytest

JA = {"s_card-3-0010": "可愛いと可愛いで可愛い！", "s_card-3-0044": "もう一度、最初から！", "s_card-3-9999": "新しいカード",
      "p_card-00-men-3_012": "テレビ出演", "p_card-01-act-3_185": "脚光", "s_card-3-0001": "何やってるんだろう、"}  # fmt: skip
ZH = {
    "s_card-3-0010": "可爱与可爱叠加就是最可爱！",
    "s_card-3-0044": "再一次，从头开始！",
    "p_card-00-men-3_012": "电视出演",
    "p_card-01-act-3_185": "脚光",
    "s_card-3-0001": "我到底在做什么呢，",
}


@pytest.fixture
def names(monkeypatch):
    def lookup(ids, texts, lang="zh"):
        src = ZH if lang == "zh" else JA
        return {"items": {i: {"name": src.get(i)} for i in ids if i in JA}}

    monkeypatch.setattr(catalog, "lookup", lookup)


def _plan(*notes, support=(), memory=()):
    return {"notes": list(notes), "guide_check": {"formation.support": [{"id": i} for i in support],
                                                  "formation.memory": [{"id": i} for i in memory]}}  # fmt: skip


def test_old_plan_notes_show_chinese_names(names):
    """卡名里自己带「、」「！」：换成中文并加「」，分得出是几张。"""
    plan = _plan(
        "支援卡：攻略推荐、库存里有但方案没选的：可愛いと可愛いで可愛い！、もう一度、最初から！（按推荐率 / SP 数量没选，人看一下）",
        "回忆：攻略推荐、库存里有但方案没选的：テレビ出演（按使用率没选，人看一下）",
        "支援卡按排行榜前 100（这张偶像卡）的推荐率排",
        support=("s_card-3-0010", "s_card-3-0044"),
        memory=("p_card-00-men-3_012",),
    )
    before = list(plan["notes"])
    assert cmd_plan.summarize(plan)["notes"] == [
        "支援卡：攻略推荐、库存里有但方案没选的：「可爱与可爱叠加就是最可爱！」、「再一次，从头开始！」（按推荐率 / SP 数量没选，人看一下）",
        "回忆：攻略推荐、库存里有但方案没选的：「电视出演」（按使用率没选，人看一下）",
        "支援卡按排行榜前 100（这张偶像卡）的推荐率排",
    ]
    assert plan["notes"] == before  # 只改给人看的，方案本身不动


def test_same_name_in_both_languages_and_name_ending_with_a_comma(names):
    """中日同名的卡（脚光）不算没有中文名；卡名自己以「、」结尾时后面还接着下一张。"""
    plan = _plan(
        "回忆：攻略推荐、库存里有但方案没选的：脚光（按使用率没选，人看一下）",
        "支援卡：攻略推荐、库存里有但方案没选的：何やってるんだろう、、もう一度、最初から！（按估值没选，人看一下）",
        support=("s_card-3-0001", "s_card-3-0044"),
        memory=("p_card-01-act-3_185",),
    )
    memory, support = cmd_plan.summarize(plan)["notes"]
    assert "：「脚光」（按使用率" in memory
    assert "：「我到底在做什么呢，」、「再一次，从头开始！」（按估值" in support


def test_memory_ability_reason_is_translated_whole(monkeypatch):
    """能力是整句日文，按资料库整句换。扫描文字没有「H.I.F専用」那一行，还可能漏字；数字不一样的不能认成同一条。"""
    tail = "\nH.I.F専用　重複発動不可"
    ja = {"a": "試験ごとに、以降1回まで、ひなたぼっこ使用後、ランダムな山札か捨札の眠気を除外に移動" + tail,
          "b": "試験ごとに、以降2回まで、きらきら紙吹雪使用後、スキルカード使用数追加+1" + tail}  # fmt: skip
    zh = {"a": "每次考试，最多1次，将睡意移至除外\nH.I.F专用", "b": "每次考试，最多2次，技能卡使用数追加+1\nH.I.F专用"}
    monkeypatch.setattr(
        catalog, "load", lambda lang: {"memories": {k: {"text": t} for k, t in (ja if lang == "ja" else zh).items()}}
    )
    other = "試験ごとに、以降3回まで、きらきら紙吹雪使用後、スキルカード使用数追加+1"
    raw = [
        "試験ごとに、以降1回まで、ひなたぼっこ使用後、ランダムな山札か捨札の眠気を除外に移動",
        "試験ごとに、以降2回まで、きらきら紙吹雪使用スキルカード使用数追加+1",
        other,
    ]
    plan = {"memory": {"chosen": [{"card_id": "x", "why": [f"能力：{t}" for t in raw]}]}}
    assert cmd_plan.summarize(plan)["memory"]["chosen"][0]["why"] == [
        "能力：每次考试，最多1次，将睡意移至除外",
        "能力：每次考试，最多2次，技能卡使用数追加+1",
        f"能力：{other}",
    ]


def test_card_without_translation_keeps_japanese_and_says_so(names):
    plan = _plan(
        "支援卡：攻略推荐、库存里有但方案没选的：新しいカード（按估值没选，人看一下）", support=("s_card-3-9999",)
    )
    assert "：「新しいカード」（暂无中文名）（按估值" in cmd_plan.summarize(plan)["notes"][0]


def test_catalog_missing_keeps_the_note(monkeypatch):
    def broken(*a, **k):
        raise cmd_plan.CliError("catalog_missing", "x", "y")

    monkeypatch.setattr(catalog, "lookup", broken)
    note = "支援卡：攻略推荐、库存里有但方案没选的：もう一度、最初から！（按估值没选，人看一下）"
    assert cmd_plan.summarize(_plan(note, support=("s_card-3-0044",)))["notes"] == [note]


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("开局 / 核心（やる気引擎，选拔①就要用）", "开局 / 核心（干劲引擎，选拔①就要用）"),
        ("观者核心（[いおん01] 观者优先）", "观者核心（观者优先）"),
        ("推荐定制：好調消費 -1 [いおん09：必须定制]", "推荐定制：好调消费 -1（必须定制）"),
        ("推荐定制：コスト -2 [game8][いおん01]", "推荐定制：费用 -2"),
        ("推荐定制：開始時手札に入る [wiki][もりし]", "推荐定制：开始时加入手牌"),
        ("启动（熱意 +100%、抽 3）", "启动（热意 +100%、抽 3）"),
        ("兑现辅助（回合追加 +1，延长兑现窗口）", "兑现辅助（回合追加 +1，延长兑现窗口）"),
        (None, None),
    ],
)
def test_memory_role_and_reasons_in_chinese(raw, shown):
    plan = {"memory": {"chosen": [{"card_id": "x", "role": raw, "why": [raw] if raw else []}]}}
    c = cmd_plan.summarize(plan)["memory"]["chosen"][0]
    assert c["role"] == shown and c["why"] == ([shown] if shown else [])
