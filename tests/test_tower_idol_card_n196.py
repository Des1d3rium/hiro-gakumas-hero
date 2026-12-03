"""N196（12-03 Windows 第 21 张 葛城リーリヤ【Howling over the World】偶像之路）：编成页读到的卡名和主数据不是一字不差，
idol_card_id 查不到，loadout 里没这个键，TowerGnrpa 开局 KeyError: 'idol_card_id'，整场退回 uinet，只在日志里有一行。
现在：卡名按规整后比、再按相似度找同一偶像的卡；还查不到就看牌组里有没有这张偶像卡的专属技能卡（ProduceCard.originIdolCardId）；
都不行 loadout 不写、exam_env 报清楚的 ExamUnsupported；搜索开局失败另外打一行显眼的提示，任务结束时再列一遍。"""

from hiro.runtime import tower_play

import pytest

pytestmark = pytest.mark.synthetic

CARDS = [("i_card-kllj-3-012", "Howling over the World"), ("i_card-kllj-3-015", "Atmosphere"),
         ("i_card-kllj-3-006", "Campus mode!!"), ("i_card-kllj-3-010", "桜フォトグラフ")]  # fmt: skip


@pytest.fixture
def master(monkeypatch):
    from hiro import master as m

    def rows(sql, *args):
        if "FROM IdolCard WHERE name = ?" in sql:
            return [(cid,) for cid, name in CARDS if name == args[0] and args[1] == "kllj"]
        if "FROM IdolCard WHERE characterId = ?" in sql:
            return [(cid, name) for cid, name in CARDS] if args[0] == "kllj" else []
        if "originIdolCardId" in sql:
            return [("i_card-kllj-3-012",)] if args[0] == "p_card-02-ido-3_132" else []
        return []

    monkeypatch.setattr(m, "rows", rows)


@pytest.mark.parametrize(
    "read", ["Howling over the World", "Howlingover theWorld", "HowIing over the WorId", " howling over the world "]
)
def test_title_variants_resolve(master, read):
    assert tower_play.idol_card_id(read, "kllj") == "i_card-kllj-3-012"


def test_unrelated_or_ambiguous_title_stays_none(master):
    assert tower_play.idol_card_id("全然違う", "kllj") is None
    assert tower_play.idol_card_id(None, "kllj") is None


def test_falls_back_to_signature_card_in_deck(master):
    deck = ["p_card-02-men-2_004+1", "p_card-02-ido-3_132+1"]
    assert tower_play.idol_card_from_deck(deck, "kllj") == "i_card-kllj-3-012"
    assert tower_play.idol_card_from_deck(["p_card-02-men-2_004"], "kllj") is None


def test_exam_env_explains_missing_idol_card():
    from hiro.search import exam_env

    with pytest.raises(exam_env.ExamUnsupported, match="偶像卡"):
        exam_env.require_idol_card({"produce_id": "tower", "layer": 21})


def test_start_failure_is_announced(capsys):
    from hiro.bench_bridge import advisor

    advisor.START_FAILURES.clear()
    advisor.announce_start_failure("偶像之路 第 21 层", "TowerGnrpa", "ExamUnsupported: 编成里没有偶像卡")
    out = capsys.readouterr().out
    assert "⚠" in out and "TowerGnrpa" in out and "第 21 层" in out and "uinet" in out
    assert advisor.START_FAILURES and "编成里没有偶像卡" in advisor.START_FAILURES[0]
