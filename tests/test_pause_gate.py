"""暂停关口：流程直接用 rt.screen.shot / rt.device.* / rt.sleep 写的循环，暂停也要停得住。

实机（2026-12-27 N.I.A PRO 开局）：在偶像一览里翻页找偶像时点了暂停，画面仍一直滑，最后只能点停止。
翻页循环直接拿 rt.screen.shot / rt.device.swipe / rt.sleep，一个检查点都不过。全用假设备。"""

import contextlib
import threading
from types import SimpleNamespace as NS

from hiro.loop import pause_flag
from hiro.produce import card_search_filter, idol_select
from hiro.runtime import DONE, STAY, UNKNOWN, PageHit, Runtime, guard, opening
from hiro.runtime.frame import Frame, Screen
from hiro.runtime.loop import TakeoverInterrupted, _Flow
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


def test_pause_at_the_next_look_voids_coordinates_from_the_old_picture(world):
    """步骤先算好坐标、再截一张图、然后点旧坐标（选卡、选偶像确认都这么写）：暂停落在那次截图上也不能点。"""
    game, rt, pauser = world
    pauser.user = lambda: setattr(game, "pos", 7)
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        rt.screen.shot()
        old = (5, 5)
        pauser.press()
        rt.device.screenshot()
        rt.device.tap(*old)
    assert game.acts == []


def animate(game, rt, *, until, spot=(slice(0, 160), slice(0, 160))):
    """画面一角在动：时钟走到 until 为止每 0.1 秒换个样子（选中动画 / 舞台循环动画）。"""
    still = game.screenshot

    def shot():
        img = still()
        img[spot] = int(min(rt.clock.now, until) * 10) * 97 % 256
        return img

    game.screenshot = shot


@pytest.mark.parametrize("until", [0.6, 1e9])  # 播一会儿就停 / 一直在动
def test_an_animation_is_not_a_changed_picture(world, until):
    """只点了暂停、没碰游戏：刚点下去的动画、循环动画不算画面变了，恢复后照做。"""
    game, rt, pauser = world
    animate(game, rt, until=until)
    pauser.user = lambda: setattr(rt.clock, "now", rt.clock.now + 60)
    rt.screen.shot()
    pauser.press()
    with rt.step_scope():
        rt.device.tap(5, 5)
    assert pauser.stops and len(game.acts) == 1


def test_a_change_beside_an_endless_animation_is_still_seen(world):
    game, rt, pauser = world
    animate(game, rt, until=1e9)
    pauser.user = lambda: setattr(game, "pos", 7)
    rt.screen.shot()
    pauser.press()
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        rt.device.tap(5, 5)
    assert game.acts == []


def test_a_hung_window_does_not_delay_the_pause(world):
    """游戏窗口无响应：不为了比图去等它（截图要等一分钟），恢复后当画面变了。"""
    game, rt, pauser = world
    rt.screen.shot()
    game.hung = lambda: True
    game.screenshot = lambda: pytest.fail("无响应时还去截图")
    pauser.press()
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        rt.device.tap(5, 5)
    assert pauser.stops == [0] and game.acts == []


@pytest.mark.parametrize("shown_after", [2.0, None])
def test_prepare_waits_for_the_step_page_after_resume(idol_world, monkeypatch, shown_after):
    """恢复时页面还在切换：等几秒再认步骤页；一直认不出才停机。"""
    _game, rt, _ = idol_world
    find = opening.nav.find

    def late(f, name, **kw):
        return None if shown_after is None or rt.clock.now < shown_after else find(f, name, **kw)

    monkeypatch.setattr(opening.nav, "find", late)
    monkeypatch.setattr(opening, "_finals_start", lambda f: False)
    monkeypatch.setattr(opening, "_in_produce", lambda rt, f: False)
    assert opening._prepare_page_after_takeover(rt, "qualify") == (1 if shown_after else None)
    assert rt.clock.now >= (shown_after or opening.RESUME_PAGE_WAIT_S)


def test_tool_device_stops_when_the_picture_changed_without_takeover(monkeypatch, tmp_path):
    """写编成：只点暂停、直接在游戏窗口里动过，恢复后也不能接着点。"""
    from hiro import tool_device

    monkeypatch.setattr(tool_device.time, "sleep", lambda s: None)
    monkeypatch.setattr(guard, "word_at", lambda f, x, y: None)
    monkeypatch.setattr(Frame, "has_dialog", False)
    monkeypatch.setattr(Frame, "texts", [])
    game = Game()
    flow = _Flow()
    dev = tool_device.ToolDevice(game, Screen(game, lambda: 0.0), flow=flow)
    pauser = Pauser(monkeypatch, tmp_path, NS(flow=flow, raw_device=game))
    dev.screenshot()
    pauser.press()
    dev.tap(5, 5)
    assert len(game.acts) == 1  # 没动过：照做
    pauser.user = lambda: setattr(game, "pos", 7)
    pauser.press()
    with pytest.raises(TakeoverInterrupted):
        dev.tap(5, 5)
    assert len(game.acts) == 1 and len(pauser.stops) == 2


def test_execution_waits_do_not_count_paused_time(world, monkeypatch):
    """出牌后等画面变化时暂停了很久：恢复后还接着等剩下的时间，不当成超时（会再打一遍）。"""
    from hiro.devices import active
    from hiro.exec import exam

    _game, rt, _ = world
    monkeypatch.setattr(active, "_RT", rt)
    real = [1000.0]
    monkeypatch.setattr(exam.time, "monotonic", lambda: real[0])
    looks = []

    def frame(img):
        looks.append(1)
        real[0] += 600  # 墙钟走了十分钟，活动时钟没走
        return NS(remaining=5, signature="new" if len(looks) == 3 else "old")

    monkeypatch.setattr(exam, "Frame", frame)
    monkeypatch.setattr(exam, "_handle_dialogs", lambda img, select: False)
    assert exam._wait_change("old") and len(looks) == 3


def test_execution_layer_has_no_wall_clock_deadlines():
    """新写的等待也得用活动时钟（devices.active.clock），墙钟会把暂停算进超时。计时用的 time.monotonic 不管。"""
    import re
    from pathlib import Path

    import hiro

    bad = re.compile(r"(while |deadline|\bend\b|settle = |clock.{0,30}= ?).*time\.monotonic")
    root = Path(hiro.__file__).parent
    hits = [
        f"{p.name}:{n}"
        for d in ("exec", "produce")
        for p in sorted((root / d).rglob("*.py"))
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if bad.search(line)
    ]
    assert hits == []


def _receive(game, rt):
    """三选一：点选项 → 「受け取る」亮 → 点它 → 等它消失（produce.ops.fast_acquire 的样子）。返回后调用方记账。"""
    rt.device.screenshot()
    rt.device.tap(5, 5)
    rt.sleep(0.2)
    while game.pos == 0:
        rt.checkpoint()
        rt.device.screenshot()
    return True


def test_pause_after_the_confirm_tap_still_books_the_step(world):
    """点完「受け取る」、等它消失时只点了暂停，游戏自己换了页：步骤要做完、记上账，不能被打断。"""
    game, rt, pauser = world
    pauser.user = lambda: setattr(game, "pos", 7)  # 暂停时动画播完，页面换了
    game.on_act = pauser.press
    booked = []

    def handler(rt, f, hit):
        booked.append(_receive(game, rt))
        return DONE

    rt.classify, rt.handlers = (lambda img: PageHit("P", "t")), {"P": handler}
    assert rt.step() == DONE and booked == [True] and len(pauser.stops) == 1


def test_real_fast_acquire_survives_the_pause(world, monkeypatch):
    from hiro.devices import active
    from hiro.produce import ops

    game, rt, pauser = world
    monkeypatch.setattr(active, "_RT", rt)
    monkeypatch.setattr(ops, "button_sv", lambda img, roi: (0.0, 0.0))
    monkeypatch.setattr(ops, "orange_lit", lambda img, *a: len(game.acts) >= 1 and game.pos == 0)
    monkeypatch.setattr(ops, "find_receive", lambda img: None)
    pause_after(game, pauser, 2)  # 选项、受け取る
    pauser.user = lambda: setattr(game, "pos", 7)
    with rt.step_scope():
        assert ops.fast_acquire((5, 5))
    assert pauser.stops == [2] and len(game.acts) == 2


def test_polling_taps_from_the_new_picture_go_on(world, monkeypatch):
    """等结果的轮询里按刚截的图点（跳过提示条）：照点；出了轮询再点暂停前的旧坐标仍作废。"""
    from hiro.devices import active
    from hiro.produce import ops

    game, rt, pauser = world
    monkeypatch.setattr(active, "_RT", rt)
    pauser.user = lambda: setattr(game, "pos", 7)
    rt.screen.shot()
    pauser.press()
    r = ops.Run("a", None, rt.device.screenshot, rt.device.tap, rt.clock, active.sleep, ocr=lambda img: [])
    with pytest.raises(TakeoverInterrupted), rt.step_scope():
        ok, _ = r.until(lambda img: len(game.acts) >= 1, 5.0, tick=lambda img: r.tap((9, 9)))
        assert ok and game.acts == [("tap", 9, 9)]
        r.tap((5, 5))
    assert len(game.acts) == 1


@pytest.mark.parametrize("tapped", [True, False])
def test_step_interrupted_after_a_tap_marks_the_deck_for_review(world, tapped):
    game, rt, pauser = world
    pauser.manual = True
    events = []
    rt.session = NS(
        state=NS(produce={"deck": [1]}, pending_review=[]),
        trace=NS(next_seq=lambda: 9),
        emit=events.append,
        observe=lambda **k: None,
    )

    def handler(rt, f, hit):
        if tapped:
            rt.device.tap(5, 5)
        pauser.press()
        rt.device.tap(6, 6)
        return DONE

    rt.classify, rt.handlers = (lambda img: PageHit("P", "t")), {"P": handler}
    assert rt.step() == STAY and len(game.acts) == tapped
    assert [(e.kind, e.args["field"]) for e in events] == [("UNMODELED_CHANGE", "produce.deck")] * tapped


@pytest.mark.parametrize("mode", ["qualify", "finals"])
def test_prepare_leaves_an_open_list_with_cancel(idol_world, monkeypatch, mode):
    """停在租借 / 回忆列表里恢复：点キャンセル退回编成页，不停机、不点決定。"""
    game, rt, _ = idol_world
    game.page = OTHER
    words = [
        NS(text=t, rect=NS(center=NS(x=x, y=1160), contains=lambda *a: False))
        for t, x in (("キャンセル", 200), ("決定", 500))
    ]
    monkeypatch.setattr(Frame, "texts", words)
    monkeypatch.setattr(opening, "_finals_start", lambda f: False)
    monkeypatch.setattr(opening, "_in_produce", lambda rt, f: False)
    game.on_act = lambda: setattr(game, "page", STEP1)
    assert opening._prepare_page_after_takeover(rt, mode) == 1
    assert game.acts == [("tap", 200, 1160)]


def test_tool_clock_does_not_count_paused_time(monkeypatch):
    """写编成没有 Runtime：执行层的时钟一样不算暂停。"""
    from hiro.devices import active

    monkeypatch.setattr(active, "_RT", None)
    now = [100.0]
    monkeypatch.setattr(pause_flag.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(pause_flag, "_state", {"since": 100.0, "total": 0.0})
    t0 = active.clock()
    now[0] += 60
    assert active.clock() == t0


def test_slow_screenshots_do_not_hold_up_the_paused_notice(world, monkeypatch):
    """截一张要 1 秒的设备：停稳那几眼最多花两秒左右就告诉界面「已暂停」。"""
    from hiro.runtime import loop

    game, _rt, _ = world
    now, shots, still = [0.0], [], game.screenshot

    def shot():
        now[0] += 1.0
        shots.append(1)
        return still()

    game.screenshot = shot
    monkeypatch.setattr(loop.time, "monotonic", lambda: now[0])
    look, _moving = loop._settled_look(game, lambda s: None)
    assert look is not None and len(shots) <= 3


def test_idol_found_before_the_pause_is_not_tapped_at_the_old_place(idol_world, monkeypatch):
    """一览里刚找到卡就暂停、用户滚了列表：不能点旧位置再点決定，要重新找到再点。"""
    game, rt, pauser = idol_world
    locate = idol_select.locate

    def found(*a, **k):
        pos = locate(*a, **k)
        if not pauser.stops:
            pauser.press()
        return pos

    monkeypatch.setattr(idol_select, "locate", found)
    pauser.user = lambda: setattr(game, "pos", 9)
    taps = []
    game.on_act = lambda: taps.append((game.acts[-1], game.pos)) if game.acts[-1][0] == "tap" else None
    with rt.step_scope():
        opening.pick_idol(rt, rt.screen.shot(), "i_card-x")
    assert game.chosen and all(pos == TARGET for (_, x, y), pos in taps if (x, y) != OPEN_BTN)


@pytest.mark.parametrize("manual", [False, True])
def test_reading_formation_slots_starts_over_after_a_changed_picture(monkeypatch, manual):
    from hiro import tool_device
    from hiro.produce import formation_menu, formation_survey
    from hiro.runtime import prepare_start

    calls = []
    raw = NS(manual=manual, resume=lambda: calls.append("resume"))
    monkeypatch.setattr(tool_device, "open_tool_device", lambda **k: raw)
    monkeypatch.setattr(formation_menu, "tool_device", lambda d: d)

    def survey(*a, **k):
        calls.append("survey")
        if len(calls) == 1:
            raise TakeoverInterrupted
        return {"ok": 1}

    monkeypatch.setattr(formation_survey, "survey", survey)
    if manual:
        with pytest.raises(TakeoverInterrupted):
            prepare_start._survey("hajime")
    else:
        assert prepare_start._survey("hajime") == {"ok": 1} and calls == ["survey", "resume", "survey"]
