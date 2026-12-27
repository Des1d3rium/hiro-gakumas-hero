"""选卡框里滚动读整副牌：点击光圈盖住类别字母（整格漏读）、滑过了头（两屏没有重叠）都要能读全。

12-24 三局选拔的相談删卡都失败：点「削除」的光圈盖住第 4 行第 4 格的字母，这一格不出现在读数里，两屏对不上 → 19 张拼成 37 张 → 取消。
假列表按像素算：卡格位置、滑动距离和实机一样，光圈盖住哪个屏幕位置、盖多久可以设。"""

import ast
from pathlib import Path

from hiro.produce import card_ops
from hiro.vision import deck

import numpy as np
import pytest

pytestmark = pytest.mark.synthetic
G = deck.GEOMETRY["dialog"]
REGION = card_ops.CARD_OP_REGION["remove"]
TOP = 396  # 删卡页第一行卡格的上缘（滚动在最上）；离卡格区上边 16 像素，强化页也一样
RING = (535, 968)  # 相談「削除」的点击位置
LAST = (580, 1045)  # 第 5 行第 4 格


class DeckList:
    """一副 n 张的牌组列表。covers：[(x, y, 从第几秒, 到第几秒)]，盖住的卡格整格读不到；fling：滑动距离放大几倍。"""

    def __init__(self, n, covers=(), fling=1.0, unreadable=(), kind="remove", cards=None):
        self.cards = cards or {}  # {第几张: (card_id, upgrade, customized)}
        self.kind = kind
        self.region = card_ops.CHANGE2_CARD_AREA if kind == "change" else card_ops.CARD_OP_REGION[kind]
        self.top = self.region[1] + TOP - REGION[1]
        self.n, self.covers, self.fling, self.unreadable = n, covers, fling, set(unreadable)
        self.off, self.t, self.chosen, self.nth, self.taps, self.swipes = 0.0, 0.0, None, None, [], 0
        rows = (n + 3) // 4
        # 实机 17–19 张（5 行）：首屏 5 行都在，只能再滑约 10 像素
        self.max_off = max(0.0, self.top + rows * G["row_pitch"] - 14 - self.region[3])

    def cells(self):
        out, rows = [], {}
        for i in range(self.n):
            r, c = divmod(i, 4)
            x, y = int(G["x0"] + c * G["pitch"]), int(self.top + r * G["row_pitch"] - self.off)
            if y < self.region[1] - 4 or y + G["cell"] > self.region[3] + 8:
                continue
            if any(abs(cx - x - 59) < 60 and abs(cy - y - 59) < 74 and a <= self.t < b for cx, cy, a, b in self.covers):
                continue
            name, up, custom = self.cards.get(i, (None if i in self.unreadable else f"c{i}", 0, False))
            out.append({"index": len(out), "row": rows.setdefault(r, len(rows)), "col": c, "card_id": name, "name": name,
                        "upgrade": up if name else None, "customized": custom, "dimmed": False, "nth": i,
                        "rect": (x, y, G["cell"], G["cell"]), "center": (x + 59, y + 59)})  # fmt: skip
        return out

    def read(self, img, region, **kw):
        cards = self.cells()
        sel = next((c["index"] for c in cards if c["nth"] == self.nth), None)
        card = cards[sel] if sel is not None else None
        return {
            "cards": cards,
            "selected": sel,
            "selected_card": card,
            "detail": getattr(self, "details", {}).get(self.nth),
            "agree": None,
        }

    def swipe(self, x1, y1, x2, y2):
        self.swipes += 1
        self.off = min(self.max_off, max(0.0, self.off + (y1 - y2) * self.fling))

    def click(self, x, y):
        self.taps.append((x, y))
        for c in self.cells():
            if abs(c["center"][0] - x) < 59 and abs(c["center"][1] - y) < 59:
                self.chosen, self.nth = c["card_id"], c["nth"]

    def sleep(self, s):
        self.t += s

    def run(self, monkeypatch, card_id=None, choose=None, expected=True, **kw):
        monkeypatch.setattr(deck, "read_card_dialog", self.read)
        monkeypatch.setattr(
            deck,
            "dialog_scroll",
            lambda im, region, *a: {"scrollable": self.max_off > 0, "thumb": None, "at_top": False},
        )  # 实机首屏在最上面也会读成不在顶部：不能靠它
        self.seen = None

        def pick(cards):
            self.seen = [c["card_id"] for c in cards]
            return choose(cards) if callable(choose) else choose

        self.saved = []
        monkeypatch.setattr(card_ops, "_save_scan_frames", lambda f, p: self.saved.append((len(f), p)))
        card_ops._card_op(self.kind, card_id, shoot=lambda: np.zeros((1280, 720, 3), np.uint8), click=self.click,
                          clock=lambda: self.t, sleep=self.sleep, ocr=lambda im: [], calib=False, swipe=self.swipe,
                          choose=pick if choose else None, expected_size=self.n if expected else None, **kw)  # fmt: skip
        return self


def test_ring_over_one_cell_for_a_while(monkeypatch):
    """实机那次：光圈盖住第 4 行第 4 格约 1 秒。等它散掉重读，读全、选中目标。"""
    d = DeckList(19, covers=[(*RING, 0, 1.0)]).run(monkeypatch, choose="c18")
    assert d.seen == [f"c{i}" for i in range(19)] and d.chosen == "c18"


def test_cell_covered_all_the_time(monkeypatch):
    """一直盖着：缺的那格占个位（不认是哪张），两屏照样对得上，别的卡照常能删。"""
    d = DeckList(19, covers=[(535, 930, 0, 1e9)]).run(monkeypatch, choose="c3")
    assert d.seen == [None if i == 15 else f"c{i}" for i in range(19)] and d.chosen == "c3"


def test_last_cell_of_last_row_missing_is_found_by_rescan(monkeypatch):
    """末行最后一格被盖：从排列上看不出缺（像是本来就这么多张），两屏对不上时整副重扫一次。"""
    n = 20
    d = DeckList(n, covers=[(*LAST, 0, 0.5)])
    monkeypatch.setattr(card_ops, "CARD_ART_STALL", 0)  # 不等光圈散掉，直接进到「两屏对不上」
    d.run(monkeypatch, choose="c19")
    assert d.seen == [f"c{i}" for i in range(n)] and d.chosen == "c19"


@pytest.mark.parametrize("fling", [1.3, 1.6, 1.9, 2.2, 2.5])
def test_overshoot_goes_back_half_a_row(monkeypatch, fling):
    """滑 160 像素实际走了更多（12-24 特別指導：200–250）：两屏没有重叠就往回滑半行再读。"""
    d = DeckList(38, fling=fling, kind="enhance").run(monkeypatch, choose="c37")
    assert d.seen == [f"c{i}" for i in range(38)] and d.chosen == "c37"


def test_covered_cell_is_filled_from_the_next_screen(monkeypatch):
    """牌多、能滑过一整行时：第 1 屏里一直被盖的那格，滑过去就露出来，拼接时补上。"""
    d = DeckList(30, covers=[(535, 760, 0, 1e9)]).run(monkeypatch, choose="c11")
    assert d.seen[11] == "c11" and len(d.seen) == 30 and d.chosen == "c11"


def test_going_back_to_the_same_place_is_not_the_bottom(monkeypatch):
    """往回滑一下正好退回原处：没有新行，但不是到底。读不全就按读不全处理，不能当成整副交出去。"""
    d = DeckList(38, kind="enhance")
    swipe = d.swipe

    def sticky(x1, y1, x2, y2):  # 第一次滑过头、往回滑时退回最上面，之后正常
        d.fling = 3.2 if d.swipes == 0 else 10 if d.swipes == 1 else 1.0
        swipe(x1, y1, x2, y2)

    d.swipe = sticky
    d.run(monkeypatch, choose="c37")
    assert d.seen == [f"c{i}" for i in range(38)] and not d.saved


TWINS = [
    {2: ("x", 1, True), 16: ("x", 1, False)},  # 第 3 张定制过
    {2: ("x", 1, False), 16: ("x", 0, False)},  # 第 3 张强化过
    {2: ("x", None, False), 16: ("x", 0, False)},  # 第 3 张的「+」看不清
]


@pytest.mark.parametrize("cards", TWINS)
@pytest.mark.parametrize("n", [19, 30])
def test_same_name_cards_the_chosen_one_is_removed(monkeypatch, cards, n):
    """牌组里有两张同名卡，决策选的是第 17 张：不能按卡名点到第 3 张（定制 / 强化过的），删了收不回。"""
    d = DeckList(n, cards=cards).run(monkeypatch, choose=lambda cs: cs[16])
    assert d.nth == 16


@pytest.mark.parametrize("kind", ["remove", "enhance"])
def test_given_id_with_same_name_cards_takes_the_plain_one(monkeypatch, kind):
    """只给了 card_id（轮间 / 相談强化）：点没定制、没强化的那张，不点排在前面的强化 / 定制过的。"""
    for first in (("x", 1, False), ("x", 1, True)):
        d = DeckList(19, cards={2: first, 5: ("x", 0, False)}, kind=kind).run(monkeypatch, card_id="x")
        assert d.nth == 5


@pytest.mark.parametrize("n", [19, 30])
@pytest.mark.parametrize("other", [("x", 0, True), ("x", 1, False)])
def test_same_name_card_recognised_only_after_the_scan(monkeypatch, n, other):
    """扫描时第 3 张没认出、点之前又认出来了（定制过 / 强化过的同名卡）：还是只点决策选的第 17 张。"""
    d = DeckList(n, unreadable=[2], cards={16: ("x", 0, False)})

    def pick(cs):
        d.cards[2] = other
        return cs[16]

    d.run(monkeypatch, choose=pick)
    assert d.nth == 16


def test_unknown_upgrade_with_unrecognised_cells_is_not_removed(monkeypatch):
    """决策选的那张「+」读不清，整副里又有没认出的格子（可能是另一张同名卡）：不删。"""
    d = DeckList(19, unreadable=[2], cards={16: ("x", None, False)})

    def pick(cs):
        d.cards[2] = ("x", 1, False)
        return cs[16]

    d.run(monkeypatch, choose=pick)
    assert d.nth is None


def test_detail_says_enhanced_is_not_removed(monkeypatch):
    """卡格上的「+」没读出来、详情栏读到了「x+」：选中的不是要删的那张，不点「削除」。"""
    d = DeckList(19, cards={2: ("x", 0, False), 16: ("x", 0, False)})
    d.details = {2: {"card_id": "x", "name": "x", "upgrade": 1}}
    d.run(monkeypatch, choose=lambda cs: cs[16])
    assert d.nth == 2 and all(y < 1100 or x < 360 for x, y in d.taps)


@pytest.mark.parametrize("customized, plain", [(22, 26), (2, 26), (2, 5)])
def test_remove_by_id_never_takes_a_customized_card(monkeypatch, customized, plain):
    """删卡事件只给 card_id：定制过的同名卡排在前面、普通的在下面几屏，也不能点定制过的。"""
    cards = {customized: ("x", 0, True), plain: ("x", 0, False)}
    assert DeckList(30, cards=cards).run(monkeypatch, card_id="x").nth == plain
    assert DeckList(30, cards={customized: ("x", 0, True)}).run(monkeypatch, card_id="x").nth is None


def test_event_page_passes_the_chosen_card(monkeypatch):
    """事件页把决策选中的那张一起给（pick）：强化过的那张是目标时，不点没强化的。"""
    cards = {2: ("x", 0, False), 26: ("x", 1, False)}
    want = {"card_id": "x", "upgrade": 1, "customized": False}
    assert DeckList(30, cards=cards).run(monkeypatch, card_id="x", pick=want).nth == 26


def test_enhance_by_id_skips_the_already_enhanced_one(monkeypatch):
    cards = {2: ("x", 1, False), 21: ("x", 0, False)}
    assert DeckList(24, cards=cards, kind="enhance").run(monkeypatch, card_id="x").nth == 21


@pytest.mark.parametrize("lost", [1, 2, 3])
def test_lost_swipe_is_not_the_top(monkeypatch, lost):
    """没有记账张数、从最下面开始，回顶时丢一次滑动：不能把后半副当成整副。"""
    d = DeckList(24, kind="enhance")
    d.off = d.max_off
    swipe, count = d.swipe, []

    def drop(*a):
        count.append(1)
        if len(count) != lost:
            swipe(*a)

    d.swipe = drop
    d.run(monkeypatch, choose="c1", expected=False)
    assert d.seen == [f"c{i}" for i in range(24)]


def test_same_name_cards_that_cannot_be_told_apart_are_left_alone(monkeypatch):
    """点的时候那张读不清是不是定制过：不点。"""
    d = DeckList(19, cards={2: ("x", 1, True), 16: ("x", 1, False)})

    def pick(cs):
        d.cards[16] = ("x", 1, None)
        return cs[16]

    d.run(monkeypatch, choose=pick)
    assert d.nth is None


def test_same_name_wrong_one_selected_is_not_confirmed(monkeypatch):
    """点歪了、选中的是另一张同名卡：核对不过，不点「削除」。"""
    d = DeckList(19, cards={2: ("x", 1, True), 16: ("x", 1, False)})
    click = d.click

    def off(x, y):
        click(x, y)
        if d.nth == 16:
            d.nth = 2

    d.click = off
    d.run(monkeypatch, choose=lambda cs: cs[16])
    assert all(y < 1100 for _, y in d.taps)


@pytest.mark.parametrize("n, kind", [(24, "enhance"), (38, "enhance"), (30, "remove")])
@pytest.mark.parametrize("expected", [True, False])
def test_dialog_that_starts_at_the_bottom(monkeypatch, n, kind, expected):
    """续跑等情况一开始就停在最下面：要回到真正的最上面再读；没有记账张数时也不能把后半副当成整副。"""
    d = DeckList(n, kind=kind)
    d.off = d.max_off
    d.run(monkeypatch, choose="c1", expected=expected)
    assert d.seen == [f"c{i}" for i in range(n)] and d.chosen == "c1"


@pytest.mark.parametrize("lost", range(1, 6))
def test_one_lost_swipe_is_not_the_bottom(monkeypatch, lost):
    d = DeckList(30)
    swipe = d.swipe

    def drop(*a):
        if d.swipes == lost - 1:
            d.swipes += 1
            return
        swipe(*a)

    d.swipe = drop
    d.run(monkeypatch, choose="c5")
    assert d.seen == [f"c{i}" for i in range(30)] and d.chosen == "c5"


def test_empty_screen_is_not_the_bottom(monkeypatch):
    """滑动后弹了东西、一格都没读到：不算到底，不把前半副交给决策。"""
    d = DeckList(30)
    cells = d.cells
    d.cells = lambda: [] if d.off > 0 else cells()
    d.run(monkeypatch, choose="c5")
    assert d.seen is None and d.chosen is None


def test_finds_targets_in_the_middle_after_overshoot(monkeypatch):
    for i in range(0, 38, 3):
        d = DeckList(38, fling=1.55, kind="enhance").run(monkeypatch, choose=f"c{i}")
        assert d.chosen == f"c{i}"


def test_given_card_hidden_by_ring_is_still_found(monkeypatch):
    d = DeckList(19, covers=[(*RING, 0, 1.0)]).run(monkeypatch, card_id="c15")
    assert d.chosen == "c15" and d.swipes == 0


def test_hopeless_scan_still_gives_up_and_says_why(monkeypatch, caplog):
    """怎么读都对不上：不交决策、不点卡；存下每一屏，日志写清两次各是什么问题。"""
    d = DeckList(19)
    monkeypatch.setattr(deck, "_block_match", lambda a, b: False)
    d.run(monkeypatch, choose="c18")
    assert d.seen is None and d.chosen is None and d.saved
    assert "重扫" in caplog.text


def test_unreadable_card_is_not_a_gap(monkeypatch):
    d = DeckList(19, unreadable=[6]).run(monkeypatch, choose="c18")
    assert d.seen == [None if i == 6 else f"c{i}" for i in range(19)] and d.chosen == "c18"


def _cards(cells):
    return [{"index": i, "row": r, "col": c, "card_id": f"r{r}c{c}", "rect": (int(G["x0"] + c * G["pitch"]), int(TOP + y * G["row_pitch"]), 118, 118)}
            for i, (r, c, y) in enumerate(cells)]  # fmt: skip


def test_grid_gaps():
    full = [(r, c, r) for r in range(3) for c in range(4)]
    assert deck.grid_gaps(_cards(full)) == [] == deck.grid_gaps([]) == deck.grid_gaps(_cards(full[:-2]))
    assert deck.grid_gaps(_cards([x for x in full if x[:2] != (1, 2)])) == [(1, 2)]
    assert deck.grid_gaps(_cards([x for x in full if x[:2] != (0, 3)])) == [(0, 3)]
    assert deck.grid_gaps(_cards([x for x in full if x[:2] != (2, 0)])) == [(2, 0)]
    # 中间一整行没读到：行号是连着的，按 y 间隔看出来
    assert deck.grid_gaps(_cards([(0 if y == 0 else 1, c, y) for _, c, y in full if y != 1])) == [(1, c) for c in range(4)]  # fmt: skip


def test_fill_grid_gaps_keeps_places():
    full = [(r, c, r) for r in range(3) for c in range(4)]
    whole = _cards(full)
    got = deck.fill_grid_gaps(_cards([x for x in full if x[:2] not in ((1, 2), (0, 3))]))
    assert [c["rect"] for c in got] == [c["rect"] for c in whole] and [c["index"] for c in got] == list(range(12))
    assert [c["index"] for c in got if c["card_id"] is None] == [3, 6]
    got = deck.fill_grid_gaps(_cards([(0 if y == 0 else 1, c, y) for _, c, y in full if y != 1]))
    assert [(c["row"], c["col"]) for c in got] == [(r, c) for r, c, _ in full]


def test_read_loaded_prefers_more_cards_over_fewer_gaps(monkeypatch):
    """丢了整行的帧看起来「没有缺口」，不能当成更好。"""
    full = [(r, c, r) for r in range(4) for c in range(4)]
    frames = [_cards([x for x in full if x[:2] != (3, 1)]), _cards(full[:8]), _cards(full[:8]), _cards(full[:8])]
    monkeypatch.setattr(deck, "read_card_dialog", lambda im, region, **k: {"cards": frames[min(im, 3)], "selected": 13})
    shots, t = iter(range(20)), [0.0]
    _, d = card_ops.read_loaded(lambda: next(shots), REGION, lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0], gaps=True)  # fmt: skip
    assert len(d["cards"]) == 16 and d["cards"][13]["card_id"] is None
    assert d["cards"][d["selected"]]["card_id"] == "r3c2"  # 选中的还是原来那格，序号跟着补位往后挪


def test_too_many_gaps_are_not_filled(monkeypatch):
    """确认框压在卡格上时只露出零星几格（实机 5 格）：不补成一大片占位。"""
    cards = _cards([(0, 1, 0), (1, 3, 1), (2, 3, 2)])
    monkeypatch.setattr(deck, "read_card_dialog", lambda im, region, **k: {"cards": cards, "selected": None})
    _, d = card_ops.read_loaded(lambda: 1, REGION, lambda s: None, gaps=True)
    assert d["cards"] is cards


def test_read_loaded_default_ignores_gaps(monkeypatch):
    cards = _cards([(0, 0, 0), (0, 2, 0), (1, 0, 1)])
    monkeypatch.setattr(deck, "read_card_dialog", lambda im, region, **k: {"cards": cards, "selected": None})
    calls = []
    _, d = card_ops.read_loaded(lambda: calls.append(1), REGION, lambda s: None)
    assert d["cards"] is cards and len(calls) == 1


# 执行层里直接调 read_card_dialog / read_card_grid 的次数：它们漏了格不会说，读整副牌、挑卡要走 read_loaded(gaps=True) / scan_screens。
# 现有的先登记在这里，只许减少：改掉一处就把数字改小；新代码要直接读，先想清楚漏一格会怎样再加。
DIRECT_GRID_READS = {
    "produce/card_ops.py": 10,
    "produce/hif.py": 8,
    "exec/exam.py": 1,
    "runtime/tops_play.py": 9,  # 上游 #660 TOPS 带来的，合进来时登记
}


def test_direct_grid_reads_only_go_down():
    src = Path(card_ops.__file__).parents[1]
    found = {}
    for layer in ("produce", "exec", "runtime"):
        for f in sorted((src / layer).rglob("*.py")):
            calls = [n.func for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))) if isinstance(n, ast.Call)]
            names = [getattr(c, "id", getattr(c, "attr", None)) for c in calls]
            if n := sum(x in ("read_card_dialog", "read_card_grid") for x in names):
                found[f.relative_to(src).as_posix()] = n
    more = {k: v for k, v in found.items() if v > DIRECT_GRID_READS.get(k, 0)}
    assert not more, (
        f"直接读卡格的地方变多了：{more}（登记的 {DIRECT_GRID_READS}）；改走 card_ops.read_loaded(gaps=True)"
    )
