"""暂停关口：流程直接用 rt.screen.shot / rt.device.* / rt.sleep 写的循环，暂停也要停得住。

实机（2026-12-27 N.I.A PRO 开局）：在偶像一览里翻页找偶像时点了暂停，画面仍一直滑，最后只能点停止。
翻页循环直接拿 rt.screen.shot / rt.device.swipe / rt.sleep，一个检查点都不过。全用假设备。"""

import contextlib
import threading
from types import SimpleNamespace as NS

from hiro.loop import pause_flag
from hiro.produce import card_search_filter, idol_select
from hiro.runtime import DONE, STAY, UNKNOWN, PageHit, Runtime, guard, opening
from hiro.runtime.frame import Frame
from hiro.runtime.loop import TakeoverInterrupted
from hiro.vision.ocr import Box

import numpy as np
import pytest

STEP1, LIST, OTHER = 1, 2, 3
OPEN_BTN, DECIDE_BTN = (600, 700), (360, 1200)
TARGET = 5  # 目标卡在第几屏


class Clock:
    now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


class Game:
    """假游戏：第 1 步 ↔ 偶像一览（可上下滑）。截图左上角的像素写着页面 / 滚动位置 / 选没选对。"""

    name = "fake"

    def __init__(self):
        self.page, self.pos, self.picked, self.chosen = STEP1, 0, False, False
        self.acts: list[tuple] = []
        self.on_act = lambda: None

    def screenshot(self):
        rng = np.random.default_rng(self.page * 100 + self.pos)
        img = np.kron(rng.integers(0, 255, (16, 9, 3), np.uint8), np.ones((80, 80, 1), np.uint8))
        img[0, 0] = (self.page, self.pos, int(self.chosen))
        return img

    def _act(self, *a):
        self.acts.append(a)
        self.on_act()

    def tap(self, x, y):
        if self.page == STEP1 and (x, y) == OPEN_BTN:
            self.page = LIST
        elif self.page == LIST and (x, y) == DECIDE_BTN:
            self.page, self.chosen = STEP1, self.picked
        elif self.page == LIST:
            self.picked = self.pos == TARGET
        self._act("tap", x, y)

    def swipe(self, x1, y1, x2, y2, duration=0.3, hold=0.0):
        self.pos = min(self.pos + 1, 12) if y2 < y1 else max(self.pos - 1, 0)
        self._act("swipe", y1, y2)

    def real_tap(self, x, y):
        self._act("real", x, y)


class Pauser:
    """放暂停旗标；程序真停到检查点时（开始等恢复）记一笔，做 user 动作，再恢复。"""

    def __init__(self, monkeypatch, tmp_path, rt):
        self.rt, self.flag, self.stops = rt, tmp_path / "pause.flag", []
        self.user, self.manual = lambda: None, False
        monkeypatch.setattr(pause_flag, "ENABLED", True)
        monkeypatch.setattr(pause_flag, "FLAG", self.flag)
        monkeypatch.setattr(pause_flag, "_state", {"since": None, "total": 0.0})
        rt.flow.watcher.flag = self.flag
        real = rt.flow._go.wait

        def wait(timeout=None):
            if rt.flow._go.is_set():
                return real(timeout)
            assert self.flag.with_suffix(".flag.ready").exists()
            self.stops.append(len(rt.raw_device.acts))
            self.user()
            if self.manual:
                self.flag.with_suffix(".flag.manual").touch()
            self.flag.unlink()
            return False  # 让真实 Watcher 读到旗标已经撤掉

        monkeypatch.setattr(rt.flow._go, "wait", wait)

    def press(self):
        self.flag.touch()


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setattr(guard, "word_at", lambda f, x, y: None)
    monkeypatch.setattr(Frame, "has_dialog", False)
    monkeypatch.setattr(Frame, "texts", [])
    game, clock = Game(), Clock()
    rt = Runtime(game, lambda img: UNKNOWN, clock=clock, sleep=clock.sleep, interrupts=())
    return game, rt, Pauser(monkeypatch, tmp_path, rt)


@pytest.fixture
def idol_world(world, monkeypatch):
    def at(xy):
        return NS(rect=Box(xy[0] - 5, xy[1] - 5, xy[0] + 5, xy[1] + 5))

    def find(f, name, **kw):
        page = int(f.img[0, 0, 0])
        table = {
            (STEP1, "Produce.TextStepIndicator1"): (100, 50),
            (STEP1, "Produce.ButtonPIdolOverview"): OPEN_BTN,
            (LIST, "Produce.IdolOverview.ButtonConfirm"): DECIDE_BTN,
            (LIST, "Common.ButtonConfirmNoIcon"): DECIDE_BTN,
        }
        xy = table.get((page, name))
        return at(xy) if xy else None

    monkeypatch.setattr(opening.nav, "find", find)
    monkeypatch.setattr(opening, "idol_selected", lambda f, skin: bool(f.img[0, 0, 2]))
    monkeypatch.setattr(card_search_filter, "enabled", lambda kind: False)
    monkeypatch.setattr(idol_select, "has_image", lambda skin: True)
    monkeypatch.setattr(idol_select, "card_names", lambda skin: None)
    monkeypatch.setattr(idol_select, "load_learned", lambda: None)
    monkeypatch.setattr(
        idol_select,
        "find_on_page",
        lambda img, *a, **k: Box(200, 700, 349, 897) if tuple(img[0, 0, :2]) == (LIST, TARGET) else None,
    )
    return world


def swipes(game):
    return [a for a in game.acts if a[0] == "swipe"]


def pause_after(game, pauser, n):
    """第 n 次动作一做完就点暂停。"""
    game.on_act = lambda: pauser.press() if len(game.acts) == n else None


# ---------------------------------------------------------------- 现场：偶像一览翻页
def test_pause_stops_the_idol_list_scroll_and_resumes(idol_world):
    game, rt, pauser = idol_world
    pause_after(game, pauser, 3)  # 打开一览 + 滑两下
    with rt.step_scope():
        opening.pick_idol(rt, rt.screen.shot(), "i_card-x")
    assert pauser.stops == [3]  # 点了暂停以后一下都没再滑
    assert game.chosen and game.page == STEP1
    assert len(swipes(game)) == TARGET  # 恢复后从停下的那一屏接着往下，没有重来


@pytest.mark.parametrize("where", ["scrolled", "closed", "chosen"])
def test_idol_search_goes_on_after_takeover(idol_world, where):
    """接管时用户滑过一览 / 关了一览 / 自己选好了：恢复后按现在的画面接着找，不停机。"""
    game, rt, pauser = idol_world
    pause_after(game, pauser, 3)
    pauser.manual = True

    def user():
        if where == "scrolled":
            game.pos = 9
        else:
            game.page, game.pos, game.chosen = STEP1, 0, where == "chosen"

    pauser.user = user
    with rt.step_scope():
        opening.pick_idol(rt, rt.screen.shot(), "i_card-x")
    assert pauser.stops == [3] and game.chosen and game.page == STEP1
    if where == "chosen":
        assert len(game.acts) == 3


def test_idol_search_survives_a_second_takeover_right_after_the_first(idol_world):
    game, rt, pauser = idol_world
    pause_after(game, pauser, 3)
    pauser.manual = True
    again = iter([True])

    def after_resume(seconds):  # 恢复后画面还在切换，等的时候又点了一次接管
        rt.clock.now += seconds
        if len(pauser.stops) == 1 and next(again, False):
            pauser.press()

    def user():
        game.page = LIST if len(pauser.stops) == 2 else OTHER

    rt.sleep, pauser.user = after_resume, user
    with rt.step_scope():
        opening.pick_idol(rt, rt.screen.shot(), "i_card-x")
    assert pauser.stops == [3, 3] and game.chosen


def test_idol_search_gives_up_when_takeover_left_the_page(idol_world):
    game, rt, pauser = idol_world
    pause_after(game, pauser, 3)
    pauser.manual, pauser.user = True, lambda: setattr(game, "page", OTHER)
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        opening.pick_idol(rt, rt.screen.shot(), "i_card-x")
    assert len(game.acts) == 3


# ---------------------------------------------------------------- 关口本身
@pytest.mark.parametrize("act", ["tap", "swipe", "real_tap", "shot", "screenshot"])
def test_every_device_call_stops_at_the_gate(world, act):
    game, rt, pauser = world
    rt.screen.shot()
    pauser.press()
    if act == "shot":
        rt.screen.shot()
    else:
        args = {"swipe": (1, 9, 1, 2), "screenshot": ()}.get(act, (5, 5))
        getattr(rt.device, act)(*args)
    assert pauser.stops == [0]
    assert len(game.acts) == (0 if act in ("shot", "screenshot") else 1)  # 画面没动过：恢复后照做


@pytest.mark.parametrize("manual", [True, False])
@pytest.mark.parametrize("act,args", [("tap", (5, 5)), ("swipe", (1, 9, 1, 2))])
def test_old_picture_is_not_acted_on_after_resume(world, manual, act, args):
    """截图之后、点之前暂停，画面变了（接管标记没有也算）：这一下不能发。步骤里抛出去重新判页，步骤外跳过这一下。"""
    game, rt, pauser = world
    pauser.manual, pauser.user = manual, lambda: setattr(game, "pos", 7)
    rt.screen.shot()
    pauser.press()
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        getattr(rt.device, act)(*args)
    assert game.acts == []

    rt.screen.shot()
    pauser.user = lambda: setattr(game, "pos", 1)
    pauser.press()
    getattr(rt.device, act)(*args)
    assert game.acts == []
    getattr(rt.device, act)(*args)
    assert game.acts == []  # 还没重新截图：一样不点
    rt.screen.shot()
    getattr(rt.device, act)(*args)
    assert len(game.acts) == 1


def test_takeover_without_visible_change_still_voids_the_tap(world):
    game, rt, pauser = world
    pauser.manual = True
    rt.screen.shot()
    pauser.press()
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        rt.device.tap(5, 5)
    assert game.acts == []


def test_pause_during_the_danger_check_voids_the_tap(world, monkeypatch):
    """点击前的危险检查会补截一张：暂停落在这里时，新截的图不能让旧坐标过关。"""
    game, rt, pauser = world
    rt.screen.shot()
    rt.clock.now += 5  # 让检查补截
    pauser.user = lambda: setattr(game, "pos", 7)
    check = guard.check_tap

    def late(*a):
        pauser.press()
        return check(*a)

    monkeypatch.setattr(guard, "check_tap", late)
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        rt.device.tap(5, 5)
    assert game.acts == []


def test_sleep_then_tap_on_old_picture(world, monkeypatch):
    """执行层的 sleep 里暂停、画面变了，之后不截图直接点：同样作废。"""
    from hiro.devices import active

    game, rt, pauser = world
    monkeypatch.setattr(active, "_RT", rt)
    pauser.user = lambda: setattr(game, "pos", 7)
    rt.screen.shot()
    pauser.press()
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        active.sleep(0.2)
        active.device.click(5, 5)
    assert game.acts == [] and len(pauser.stops) == 1


def test_takeover_swallowed_by_a_broad_except_is_raised_again(world):
    game, rt, pauser = world
    pauser.manual = True
    pauser.press()
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        with contextlib.suppress(Exception):  # 执行层里「读不到就算了」的写法
            rt.screen.shot()
        rt.device.tap(5, 5)
    assert game.acts == []
    with rt.step_scope():  # 这一步结束后就过去了
        rt.screen.shot()
        rt.device.tap(5, 5)
    assert len(game.acts) == 1


def test_interrupt_tap_after_takeover_is_redone_not_fatal(world):
    """中断层要点弹窗时被接管：drive（步骤外）不能带着异常退出，下一拍重新看画面。"""
    game, rt, pauser = world
    pauser.manual = True
    seen = []

    def popup(f, rt):
        if seen:
            return None
        seen.append(1)
        pauser.press()
        rt.device.tap(5, 5)
        return "点掉弹窗"

    rt.interrupts = (popup,)
    assert rt.drive(lambda f: DONE, 5.0, "x") is DONE
    assert game.acts == [] and rt._step_depth == 0


def test_main_loop_redoes_the_page_after_takeover(world):
    game, rt, pauser = world
    pauser.manual = True

    def handler(rt, f, hit):
        if not pauser.stops:
            pauser.press()
        rt.device.tap(5, 5)
        return DONE

    rt.classify, rt.handlers = (lambda img: PageHit("P", "t")), {"P": handler}
    assert rt.step() == STAY and game.acts == []
    assert rt.step() == DONE and len(game.acts) == 1


def test_fallback_click_stops_too(world, monkeypatch):
    from hiro.devices import active

    game, rt, pauser = world
    monkeypatch.setattr(active, "_RT", rt)
    pauser.user = lambda: setattr(game, "pos", 7)
    rt.screen.shot()
    pauser.press()
    click = active.fallback_click()
    assert click is not None
    click(5, 5)
    assert pauser.stops == [0] and game.acts == []


def test_other_threads_are_never_held(world):
    _game, rt, pauser = world
    pauser.press()
    rt.flow.watcher.tick()  # 已经是暂停状态
    done = threading.Event()
    th = threading.Thread(target=lambda: (rt.screen.shot(), rt.device.screenshot(), done.set()), daemon=True)
    th.start()
    assert done.wait(5) and pauser.stops == []


def test_gate_leaves_the_handler_watchdog_alone(world):
    """截图 / 点击的关口只管暂停：处理器没进展的看门狗照旧只在原来的检查点（tick / 执行层 sleep）打断。"""
    from hiro.runtime.loop import ExecStalled

    _game, rt, _ = world
    rt._exec = ["P", 0.0, None, 0.0]
    rt.clock.now = 299.0
    rt.checkpoint()
    rt.clock.now = 400.0
    rt.screen.shot()
    rt.device.tap(5, 5)
    with pytest.raises(ExecStalled):
        rt.checkpoint()


def test_paused_time_is_not_counted(world, monkeypatch):
    """关口里停的时间不走 active_clock（drive 的超时用它）。"""
    _game, rt, pauser = world
    now = [100.0]
    monkeypatch.setattr(pause_flag.time, "monotonic", lambda: now[0])
    rt.clock = pause_flag.active_clock
    t0 = rt.clock()
    pauser.user = lambda: now.__setitem__(0, now[0] + 600)
    pauser.press()
    rt.screen.shot()
    assert pauser.stops == [0] and rt.clock() - t0 < 1
