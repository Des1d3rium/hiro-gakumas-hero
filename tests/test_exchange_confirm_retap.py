"""12-23 秦谷美铃 H.I.F 本战轮间（job 20261223-223353-f6a0，12-15 的 20261215-212633-043b 一样）：刷新货架后买 特製ハツボシエキス，
「交換確認」弹出后点了一次「交換」没生效（框还在往上弹），12 秒后判失败、框留在画面上；主循环没有这个框的处理，180 秒停机，
续跑又停在同一个框上。现在：框还在就核对商品后重点；点不掉 / 核对不上就取消；主循环碰到残留的框先点「キャンセル」，再重看货架。"""

from types import SimpleNamespace as NS

from hiro.contracts import Action, ActionKind
from hiro.produce import interval, shop
from hiro.runtime import interrupts
from hiro.vision import deck
from hiro.vision.ocr import Box, Text

import cv2
import numpy as np
import pytest
from test_runtime import frame as fake_frame
from test_runtime import runtime

pytestmark = pytest.mark.synthetic

REAL_CONFIRM_KIND = deck.confirm_kind  # 下面的自动替身会换掉它
CENTER = [437, 754]
ITEM = {"index": 6, "kind": "drink", "drink_id": "pdrink_want", "name": "特製ハツボシエキス", "price": 100,
        "purchased": False, "center": CENTER}  # fmt: skip
SAME = {"kind": "exchange", "item": {"kind": "drink", "drink_id": "pdrink_want", "name": "特製ハツボシエキス"}}
OTHER = {"kind": "exchange", "item": {"kind": "drink", "drink_id": "pdrink_other", "name": "別の"}}
UNREAD = {"kind": "exchange", "item": None}


def _fill(img, roi, sat, val, hue=12):
    x, y, w, h = roi
    img[y : y + h, x : x + w] = cv2.cvtColor(np.full((1, 1, 3), (hue, sat, val), np.uint8), cv2.COLOR_HSV2BGR)[0, 0]


def _screens():
    idle = np.zeros((1280, 720, 3), np.uint8)
    _fill(idle, (0, 1040, 720, 200), 128, 178)
    _fill(idle, shop.END_PILL, 10, 225)
    picked = idle.copy()
    _fill(picked, shop.EXCHANGE_BTN, 200, 240)
    x, y = CENTER[0] - shop.CELL // 2, CENTER[1] - shop.CELL // 2
    _fill(picked, (x - 14, y - 14, shop.CELL + 28, shop.CELL + 28), 220, 250, hue=15)
    confirm = np.zeros((1280, 720, 3), np.uint8)
    _fill(confirm, shop.CONFIRM_BTN, 200, 240)
    _fill(confirm, shop.CANCEL_PILL, 0, 233)
    return {
        "idle": idle,
        "picked": picked,
        "confirm": confirm,
        "anim": np.full((1280, 720, 3), 90, np.uint8),
        "done": idle,
    }


class FakeShop:
    """idle →(点格子) picked →(交換する) confirm →(交換) anim →(跳过) done。lost：「交換」前几下点了没反应；
    lost_cancel：「キャンセル」前几下没反应；
    keep：取消后格子还选中着；late：最后生效的那下「交換」过这么多秒才响应。"""

    def __init__(self, lost=0, lost_cancel=0, start="idle", keep=False, late=0.0):
        self.state, self.lost, self.lost_cancel, self.t = start, lost, lost_cancel, 0.0
        self.keep, self.late, self.due = keep, late, None
        self.imgs, self.taps, self.confirms, self.cancels = _screens(), [], [], []

    left_button = "キャンセル"

    def ocr(self, img):
        return [(self.left_button, 1.0, (175, 1145, 305, 1175))] if self.state == "confirm" else []

    def shoot(self):
        if self.due is not None and self.t >= self.due and self.state == "confirm":
            self.state = "anim"
        return self.imgs[self.state]

    def click(self, x, y):
        self.taps.append((x, y))
        if self.state == "idle" and (x, y) == tuple(CENTER):
            self.state = "picked"
        elif self.state == "picked" and (x, y) == shop.EXCHANGE_TAP:
            self.state = "confirm"
        elif self.state == "confirm" and x > 360:
            self.confirms.append(self.t)
            if len(self.confirms) > self.lost and self.due is None:
                self.due = self.t + self.late
        elif self.state == "confirm":
            self.cancels.append(self.t)
            if len(self.cancels) > self.lost_cancel:
                self.state = "picked" if self.keep else "idle"
        elif self.state == "anim" and (x, y) == shop.SKIP_TAP:
            self.state = "done"

    def sleep(self, s):
        self.t += s


@pytest.fixture(autouse=True)
def _exchange_title(monkeypatch):
    """标题模板对合成图没用：合成的确认框就当「交換確認」。"""
    monkeypatch.setattr(
        "hiro.vision.deck.confirm_kind", lambda img, **k: "exchange" if shop.cancel_visible(img) else None
    )


def _buy(fake, reads=SAME, where="interval"):
    """reads：确认框依次读到什么（用完重复最后一个）。"""
    q = list(reads) if isinstance(reads, list) else [reads]
    reader = lambda img: q.pop(0) if len(q) > 1 else q[0]  # noqa: E731
    kw = {"shoot": fake.shoot, "click": fake.click, "clock": lambda: fake.t, "sleep": fake.sleep, "ocr": fake.ocr,
          "purchased": lambda img, center: fake.state == "done", "calib": False}  # fmt: skip
    if where == "interval":
        act = Action(ActionKind.INTERVAL_BUY, {"index": 6})
        return interval.execute_interval(act, {"interval": {"drinks": [ITEM]}}, confirm_reader=reader, **kw)
    mp = pytest.MonkeyPatch()
    with mp.context() as m:
        m.setattr("hiro.vision.deck.read_confirm_dialog", lambda img, **k: reader(img))
        return shop.execute_shop(Action(ActionKind.SHOP_BUY, {"index": 6}), {"shelf": [ITEM]}, **kw)


@pytest.mark.parametrize("where", ["interval", "consult"])
@pytest.mark.parametrize("lost", [1, 2, 3])
def test_lost_confirm_tap_is_retapped(lost, where):
    fake = FakeShop(lost=lost)
    res = _buy(fake, where=where)
    assert res.ok and fake.state == "done"
    assert len(fake.confirms) == lost + 1 and not fake.cancels
    assert all(b - a >= 2.5 for a, b in zip(fake.confirms, fake.confirms[1:]))  # 有时 3 秒才响应：不连点


def test_working_tap_is_not_repeated():
    fake = FakeShop()
    assert _buy(fake).ok and len(fake.confirms) == 1


@pytest.mark.parametrize("later", [OTHER, UNREAD, None])
def test_never_retaps_unverified_item(later):
    """重点之前商品对不上 / 读不出 / 框认不出：一下都不多点，取消掉、报失败。"""
    fake = FakeShop(lost=9)
    res = _buy(fake, [SAME, later])
    assert not res.ok and len(fake.confirms) == 1
    assert fake.cancels and fake.state == "idle"


def test_unread_once_then_readable_is_retapped():
    fake = FakeShop(lost=1)
    assert _buy(fake, [SAME, UNREAD, SAME]).ok and len(fake.confirms) == 2


def test_dialog_that_never_closes_is_cancelled():
    """怎么点都没反应：限几次，取消框再报失败，不把框留给后面。"""
    fake = FakeShop(lost=99)
    res = _buy(fake)
    assert not res.ok and "交換確認" in res.error
    assert len(fake.confirms) == 1 + shop.CONFIRM_RETAPS and fake.state == "idle"


@pytest.mark.parametrize("where", ["interval", "consult"])
def test_stale_dialog_is_cancelled_before_next_action(where):
    """框还挂着就来了下一步：先取消，再从头买（核对的是这一次要买的）。"""
    fake = FakeShop(start="confirm", lost_cancel=1)
    assert _buy(fake, where=where).ok
    assert len(fake.cancels) == 2 and len(fake.confirms) == 1


# ---------------------------------------------------------------- 主循环：续跑停在残留的框上


def _t(text, x, y):
    return Text(text, Box(x - 40, y - 15, x + 40, y + 15))


BUTTONS = [_t("キャンセル", 240, 1160), _t("交換", 523, 1160)]
STALE = [_t("交換確認", 121, 617), _t("Pポイントを使用して交換しますか?", 244, 698), *BUTTONS]
DAILY = [_t("交換確認", 121, 617), _t("マニーを使用して交換しますか?", 244, 698), *BUTTONS]
EXCHANGE = {"kind": "exchange", "title": "交換確認", "danger": False}


def test_main_loop_cancels_stale_exchange_dialog(monkeypatch):
    monkeypatch.setattr("hiro.runtime.guard.word_at", lambda f, x, y: "キャンセル")
    rt, clock = runtime([fake_frame()])
    f = fake_frame(texts=STALE, dialog=EXCHANGE)
    assert "キャンセル" in interrupts.check(f, rt)
    assert rt.raw_device.taps == [(240, 1160)]
    assert interrupts.check(f, rt) is not None and len(rt.raw_device.taps) == 1  # 刚点过：等框关
    clock.sleep(4)
    interrupts.check(f, rt)
    assert rt.raw_device.taps == [(240, 1160)] * 2  # 没点上：再点


@pytest.mark.parametrize("texts", [DAILY, BUTTONS])
def test_other_exchange_dialogs_are_left_alone(texts):
    """日常商店的「交換確認」（マニー）用同一套中断层：不能替它取消。读不到「Pポイント」也不动。"""
    rt, _ = runtime([fake_frame()])
    assert interrupts.check(fake_frame(texts=texts, dialog=EXCHANGE), rt) is None
    assert rt.raw_device.taps == []


def test_other_dialog_kinds_untouched():
    rt, _ = runtime([fake_frame()])
    f = NS(has_dialog=True, dialog={"kind": "other"}, texts=STALE)
    assert interrupts.exchange_confirm(f, rt) is None and rt.raw_device.taps == []


@pytest.mark.parametrize(
    "title, want", [("exchange", "exchange"), ("delete", None), ("refresh_confirm", None), (None, None)]
)
def test_confirm_kind_falls_back_to_title_text(monkeypatch, title, want):
    """DMM 小窗口放大后标题模板只有 0.64–0.65，过不了 0.75：读标题条的字。"""
    monkeypatch.setattr("hiro.vision.deck._match_white_tpl", lambda *a: 0.64)
    monkeypatch.setattr("hiro.vision.pages.read_dialog", lambda img: title and {"kind": title})
    assert REAL_CONFIRM_KIND(np.zeros((1280, 720, 3), np.uint8), by_title=True) == want
    assert REAL_CONFIRM_KIND(np.zeros((1280, 720, 3), np.uint8)) is None  # 状态识别不走：看到框就会往牌组里记卡


@pytest.mark.parametrize("where", ["interval", "consult"])
def test_buys_when_cell_stays_selected_after_cancel(where):
    """取消后格子还选中、「交換する」还亮：轮间不能卡在「主画面没出现」，也不再点格子（可能取消选中）。"""
    fake = FakeShop(start="confirm", keep=True)
    assert _buy(fake, where=where).ok and tuple(CENTER) not in fake.taps


@pytest.mark.parametrize("late", [2.9, 3.05, 3.3, 5.0, 8.0])
@pytest.mark.parametrize("lost", [0, 2, 3])
def test_late_response_is_not_reported_as_failure(lost, late):
    """「交換」晚几秒才生效：框自己关了、买到了，就是成功。"""
    fake = FakeShop(lost=lost, late=late)
    res = _buy(fake)
    assert res.ok == (fake.state == "done") and not (res.ok and fake.cancels)
    if late < 4:
        assert res.ok


def test_dialog_is_cancelled_even_if_title_unreadable(monkeypatch):
    """标题认不出：核对过不了、不重点，但框是自己弹出来的，照样取消。"""
    monkeypatch.setattr("hiro.vision.deck.confirm_kind", lambda img, **k: None)
    fake = FakeShop(lost=9)
    res = _buy(fake, [SAME, None])
    assert not res.ok and "没认出" in res.error and len(fake.confirms) == 1
    assert fake.cancels and fake.state == "idle"


@pytest.mark.parametrize("flash", [0.2, 0.5, 1.0])
def test_deal_accepted_while_cancelling_counts_as_bought(flash):
    """点「キャンセル」时游戏其实已经受理：先闪一下货架、再播获得动画，要看到「交換済」，不能报没买到。"""

    class Flash(FakeShop):
        back = None

        def click(self, x, y):
            super().click(x, y)
            if self.cancels and self.back is None:
                self.back = self.t + flash

        def shoot(self):
            if self.back is not None and self.state == "idle" and self.t >= self.back:
                self.state = "anim"
            return super().shoot()

    fake = Flash(lost=99)
    assert _buy(fake).ok and fake.state == "done"


def test_consult_end_retaps_when_cell_still_selected():
    """格子还选中着就结束相談：不白等，第一下「終了」丢了也要再点。"""

    class End(FakeShop):
        ends = 0

        def click(self, x, y):
            if (x, y) == shop.END_TAP:
                self.ends += 1
                if self.ends == 2:
                    self.state = "anim"

    fake = End(start="picked")
    res = shop.execute_shop(
        Action(ActionKind.SHOP_END, {}),
        {},
        shoot=fake.shoot,
        click=fake.click,
        clock=lambda: fake.t,
        sleep=fake.sleep,
        ocr=lambda img: [] if fake.state == "anim" else [("交換する", 1.0, (300, 1070, 420, 1100))],
        calib=False,
    )
    assert res.ok and fake.ends == 2 and fake.t < 2 * shop.END_TIMEOUT


@pytest.mark.parametrize("left", ["タイトルへ", "Xタイトルへ", ""])
def test_other_two_button_dialog_left_button_is_never_tapped(monkeypatch, left):
    """点「交換」后弹的是别的框（通信エラー：左「タイトルへ」右「リトライ」）：左边一下都不能点，点了会退出这一局。"""
    monkeypatch.setattr("hiro.vision.deck.confirm_kind", lambda img, **k: None)
    fake = FakeShop(lost=99)
    fake.left_button = left
    res = _buy(fake, [SAME, None])
    assert not res.ok and not fake.cancels and len(fake.confirms) == 1


@pytest.mark.parametrize("path", ["stuck", "mismatch", "stale"])
def test_second_cancel_tap_rechecks_button(path):
    """第一下「キャンセル」没生效、框换成通信エラー（左「タイトルへ」）：第二下不能照点同一位置。"""

    class Swap(FakeShop):
        def click(self, x, y):
            super().click(x, y)
            if self.cancels:
                self.left_button = "タイトルへ"

    fake = Swap(lost=99, lost_cancel=99, start="confirm" if path == "stale" else "idle")
    res = _buy(fake, OTHER if path == "mismatch" else SAME)
    assert not res.ok and len(fake.cancels) == 1


def test_first_mismatch_without_readable_cancel_says_not_tapped():
    fake = FakeShop()
    fake.left_button = ""
    res = _buy(fake, OTHER)
    assert not res.ok and "没点" in res.error and not fake.cancels and not fake.confirms


def test_comm_error_after_exchange_goes_to_its_own_handler(monkeypatch):
    fake = FakeShop(lost=99)
    fake.left_button = "タイトルへ"
    handled = []

    def handle(r):
        if not fake.confirms:
            return None
        handled.append(1)
        return r.result(False, "通信エラー：已点リトライ，重新观测")

    monkeypatch.setattr(shop, "clear_comm_error", handle)
    res = _buy(fake, [SAME, None])
    assert not res.ok and "リトライ" in res.error and handled and not fake.cancels


@pytest.mark.parametrize("after, ok", [(50, False), (505, False), (405, True)])
def test_misread_p_after_cancel_is_not_a_purchase(monkeypatch, after, ok):
    """真取消以后 P 少读一位（505 → 50）不能当成买到：没买的卡会记进牌组。正好少了标价才算。"""
    fake = FakeShop(lost=99)
    monkeypatch.setattr(shop, "read_p", lambda img, ocr: after if fake.cancels else 505)
    assert _buy(fake).ok is ok


def test_first_mismatch_cancel_is_confirmed():
    """第一次核对就不符：取消那一下也会丢，要看着框关掉。"""
    fake = FakeShop(lost_cancel=1)
    res = _buy(fake, OTHER)
    assert not res.ok and "已取消" in res.error and not fake.confirms
    assert fake.state == "idle" and len(fake.cancels) == 2


def test_cancel_that_never_works_is_reported():
    fake = FakeShop(lost=99, lost_cancel=99)
    res = _buy(fake)
    assert not res.ok and "没关掉" in res.error
