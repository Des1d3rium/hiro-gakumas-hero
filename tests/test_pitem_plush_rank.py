"""定制 P 道具第一次定制（选拔②后的玩偶）按触发条件排：课程 > 差し入れ > 相談 > おでかけ。

起因（12-25 夜选拔 3，job 20261225-212110-fab4）：没有ロボ时选了もじゃ（相談触发），但选拔②后的日程里没有相談
（第 19 天固定特別指導），「次の試験」的加成一份都没拿到；同时可选的インコ（差し入れ）第 16 天就能触发。
"""

from itertools import combinations, permutations

from hiro.brain import pitem
from hiro.brain.deciders import ProduceDeciders
from hiro.brain.state import CAMPUS_HIRO
from hiro.contracts import GameState

import pytest

ORDER = {  # 每种颜色从好到差
    "黄": ("ロボ", "インコ", "もじゃ", "うさぎ"),
    "緑": ("インコ", "くま", "うさぎ", "人形"),
    "赤": ("くま", "ロボ", "人形", "もじゃ"),
}


def _pick(names):
    items = [{"slot": i, "name": n, "custom": True} for i, n in enumerate(names)]
    return ProduceDeciders(CAMPUS_HIRO, None).decide("SELECT_PITEM", GameState(page_fields={"pitems": items}))


@pytest.mark.parametrize("color", ORDER)
def test_plush_pick_follows_trigger_order(color):
    """4 种里随机出 3 个，不管摆在哪一格都选触发条件最容易满足的。"""
    for trio in combinations(ORDER[color], 3):
        for shown in permutations(trio):
            d = _pick([f"{p}（{color}）" for p in shown])
            assert (d.source, d.action.args["pick_indexes"]) == ("rule", [shown.index(trio[0])]), shown


def test_plush_choice_after_selection2_without_robo():
    """出问题的那一局：没有ロボ。原来选もじゃ。"""
    d = _pick(["もじゃ（黄）", "うさぎ（黄）", "インコ（黄）"])
    assert d.action.args["pick_indexes"] == [2] and "差し入れ" in d.reason


@pytest.mark.parametrize("plan", ["01", "02", "03"])
def test_plush_trigger_table_matches_master(plan):
    """代码里的「颜色 × 玩偶 → 触发类别」和主数据一致，主数据里有的组合一个不漏。"""
    from hiro.state.context import catalog

    try:
        got = {}
        for color in pitem.COLOR.values():
            for plush in pitem.PLUSH.values():
                item_id = pitem.custom_id({"color": color, "plush": plush}, plan)
                row = next(iter(catalog().by_id("ProduceCustomizeItem", item_id)), None) if item_id else None
                if row:
                    got[color, plush] = pitem._TRIGGERS[row["produceTriggerId"]]
    except (OSError, RuntimeError) as e:
        pytest.skip(f"没有主数据：{e}")
    if not got:
        pytest.skip("没有主数据")
    assert got == pitem.PLUSH_TRIGGER


def test_every_plush_has_its_own_reason():
    """理由写的是这种颜色的触发条件：同名玩偶在不同颜色里触发条件不一样。"""
    why = {(c, p): pitem.reason(pitem.parse({"name": f"{p}（{c}）"})) for c, ps in ORDER.items() for p in ps}
    word = {"lesson": "课程", "present": "差し入れ", "shop": "相談", "outing": "おでかけ"}
    for key, text in why.items():
        assert word[pitem.PLUSH_TRIGGER[key]] in text, (key, text)


def test_plush_not_in_master_ranks_last():
    """主数据里没有的颜色 × 玩偶（识别看错）：排最后，不报错。"""
    p = pitem.parse({"name": "ロボ（緑）"})
    assert pitem.score(p) == 0 and pitem.reason(p)


def test_pouch_and_decoration_order_unchanged():
    best = lambda names: max(names, key=lambda n: pitem.score(pitem.parse({"name": n})))  # noqa: E731
    assert best(["ポーチ（赤）", "ポーチ（緑）", "ポーチ（黄）"]) == "ポーチ（黄）"
    assert best(["ポーチ（赤）", "ポーチ（緑）"]) == "ポーチ（緑）"
    for color, plushes in ORDER.items():
        for p in plushes:
            deco = [f"{d}{p}（{color}）" for d in ("羽", "メダル", "リボン", "花")]
            assert sorted(deco, key=lambda n: pitem.score(pitem.parse({"name": n}))) == deco
