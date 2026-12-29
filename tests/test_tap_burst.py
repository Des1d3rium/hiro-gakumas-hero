"""点击后连拍（hiro.devices.tap_burst）：缺省关；开着时点击后密集存帧，不和主线程同时用设备，出错 / 太慢 / 到上限就关掉。"""

import json
import threading
import time

from hiro.devices import base, tap_burst
from hiro.runtime.loop import Runtime
from hiro.vision.classify import PageHit

import numpy as np
import pytest

pytestmark = pytest.mark.synthetic  # 帧都是现造的，不要截图样例


class Dev:
    name = "fake"

    def __init__(self, slow=0.0, fail=False):
        self.slow, self.fail, self.taps, self.shots = slow, fail, [], 0
        self.busy, self.clash = threading.Lock(), False

    def _use(self, s):
        if not self.busy.acquire(blocking=False):
            self.clash = True
            return
        time.sleep(s)
        self.busy.release()

    def close(self):
        pass

    def screenshot(self):
        self.shots += 1
        self._use(0.005 + self.slow)
        if self.fail and self.taps:
            raise RuntimeError("截不了")
        return np.zeros((1280, 720, 3), np.uint8)

    def tap(self, x, y):
        self._use(0.02)
        self.taps.append((x, y))

    def swipe(self, x1, y1, x2, y2, *, duration=0.3, hold=0.0):
        self._use(0.02)


@pytest.fixture
def on(monkeypatch, tmp_path):
    monkeypatch.setenv("HIRO_TAP_BURST", "1")
    monkeypatch.setenv("HIRO_CALIB_DIR", str(tmp_path))
    monkeypatch.setattr(tap_burst, "SECONDS", 0.3)
    monkeypatch.setattr(tap_burst, "INTERVAL_S", 0.03)
    return tmp_path / "tap-burst"


def _attach(dev, page="CONSULT"):
    tap_burst.attach(dev, lambda: page)
    return dev._tap_burst


def test_off_by_default_leaves_device_alone(monkeypatch):
    monkeypatch.delenv("HIRO_TAP_BURST", raising=False)
    dev = Dev()
    Runtime(dev, lambda img: PageHit("unknown", "t"))
    assert "tap" not in vars(dev) and "screenshot" not in vars(dev)


def test_runtime_attaches_and_saves_frames_after_tap(on):
    dev = Dev()
    rt = Runtime(dev, lambda img: PageHit("unknown", "t"))
    rt._exec = ["CONSULT", 0, None, 0]
    dev.tap(535, 968)
    dev._tap_burst.thread.join(3)
    (d,) = on.iterdir()
    assert d.name.endswith("-CONSULT")
    meta = json.loads((d / "tap.json").read_text(encoding="utf-8"))
    assert meta["kind"] == "tap" and meta["at"] == [535, 968]
    ms = sorted(int(p.stem) for p in d.glob("*.jpg"))
    assert len(ms) >= 3 and ms[-1] <= 300


def test_next_tap_stops_previous_and_device_is_never_shared(on):
    dev = Dev()
    b = _attach(dev)
    threads = []
    for i in range(4):
        dev.tap(i, i)
        threads.append(b.thread)
        for _ in range(5):
            dev.screenshot()
    for t in threads:
        t.join(3)
    assert not dev.clash and not b.off and len(dev.taps) == 4
    assert len(list(on.iterdir())) == 4


def test_swipe_is_recorded(on):
    dev = Dev()
    b = _attach(dev)
    dev.swipe(360, 1050, 360, 890, duration=0.1)
    b.thread.join(3)
    (d,) = on.iterdir()
    assert json.loads((d / "tap.json").read_text(encoding="utf-8"))["at"] == [360, 1050, 360, 890]


@pytest.mark.parametrize("page", ["HIF_EXAM", "TOWER_EXAM", "PRACTICE", "TOPS_EXAM", "TOPS_LESSON"])
def test_exam_is_skipped(on, page):
    dev = Dev()
    b = _attach(dev, page)
    dev.tap(1, 1)
    assert b.thread is None and not on.exists()


def test_errors_end_one_burst_then_turn_it_off(on):
    dev = Dev(fail=True)
    b = _attach(dev)
    for i in range(tap_burst.BAD_MAX + 1):
        assert b.off == (i >= tap_burst.BAD_MAX)
        dev.tap(i, i)
        b.thread.join(3)
    assert len(dev.taps) == tap_burst.BAD_MAX + 1 and len(list(on.iterdir())) == tap_burst.BAD_MAX


def test_one_slow_capture_does_not_turn_it_off(on, monkeypatch):
    monkeypatch.setattr(tap_burst, "SLOW_S", 0.1)
    dev = Dev(slow=0.15)
    b = _attach(dev)
    dev.tap(1, 1)
    b.thread.join(3)
    assert not b.off and b.bad == 1 and len(list(on.glob("*/*.jpg"))) == 1
    dev.slow = 0
    dev.tap(2, 2)
    b.thread.join(3)
    assert not b.off and b.bad == 0 and _full(on) == [False, True]


def test_scattered_slow_captures_do_not_add_up(on, monkeypatch):
    """慢一次、正常拍但被下一下点击打断，反复几轮：不算「连着」，不关。"""
    monkeypatch.setattr(tap_burst, "SLOW_S", 0.1)
    monkeypatch.setattr(tap_burst, "SECONDS", 5.0)
    dev = Dev()
    b = _attach(dev)
    for _ in range(tap_burst.BAD_MAX + 1):
        dev.slow = 0.15
        dev.tap(1, 1)
        b.thread.join(3)
        assert b.bad == 1 and not b.off
        dev.slow = 0
        shots = dev.shots
        dev.tap(2, 2)
        while dev.shots < shots + 3:
            time.sleep(0.01)
    dev.close()
    assert not b.off


def test_always_slow_turns_it_off(on, monkeypatch):
    monkeypatch.setattr(tap_burst, "SLOW_S", 0.03)
    dev = Dev(slow=0.06)
    b = _attach(dev)
    for i in range(tap_burst.BAD_MAX):
        dev.tap(i, i)
        b.thread.join(3)
    assert b.off


def _full(root):
    return [
        json.loads((d / "tap.json").read_text(encoding="utf-8"))["full"]
        for d in sorted(root.iterdir(), key=lambda d: d.name.split("-")[2])
    ]


@pytest.mark.parametrize("act", ["tap", "close"])
def test_next_action_really_stops_the_burst(on, monkeypatch, act):
    """拍 5 秒的连拍，0.1 秒后被下一下点击 / 关设备停掉，不靠自己到时间。"""
    monkeypatch.setattr(tap_burst, "SECONDS", 5.0)
    dev = Dev()
    b = _attach(dev)
    dev.tap(1, 1)
    first = b.thread
    time.sleep(0.1)
    if act == "tap":
        dev.tap(2, 2)
    else:
        dev.close()
    first.join(1)
    assert not first.is_alive()
    shots = dev.shots
    dev.close()
    b.thread.join(1)
    time.sleep(0.1)
    assert dev.shots <= shots + 1  # 关了以后不再截
    assert not any(_full(on))  # 都停了再读：后台可能正在写第二次的 tap.json


def test_entering_exam_stops_the_burst(on, monkeypatch):
    monkeypatch.setattr(tap_burst, "SECONDS", 5.0)
    dev, page = Dev(), ["HIF_EXAM_BRIEFING"]
    tap_burst.attach(dev, lambda: page[0])
    dev.tap(1, 1)
    page[0] = "HIF_EXAM"
    dev._tap_burst.thread.join(1)
    assert not dev._tap_burst.thread.is_alive() and _full(on) == [False]


def test_burst_leaves_no_trace_in_the_device(on, monkeypatch):
    """主线程按最近一帧记的原生尺寸、原生图不被后台截图改掉。"""
    dev = Dev()
    dev.screen = base.LogicalScreen()
    orig = Dev.screenshot

    def shoot(self):
        img = orig(self)
        self.screen.native = (1280, 720) if self.taps else (720, 1280)
        base._LAST = (img, None, self.screen.native)
        return img

    monkeypatch.setattr(Dev, "screenshot", shoot)
    monkeypatch.setattr(base, "_LAST", None)
    b = _attach(dev)
    mine = dev.screenshot()
    dev.tap(1, 1)
    b.thread.join(3)
    assert dev.shots > 2 and dev.screen.native == (720, 1280)
    assert base.native_for(mine)[1] == (720, 1280)


def test_hung_window_is_left_to_the_main_thread(on):
    dev = Dev()
    dev.hung = lambda: True
    b = _attach(dev)
    dev.tap(1, 1)
    b.thread.join(3)
    assert dev.shots == 0 and b.bad == 1


def test_scrcpy_is_not_supported(on):
    dev = Dev()
    dev.name = "scrcpy"
    tap_burst.attach(dev, lambda: "CONSULT")
    assert "tap" not in vars(dev) and not hasattr(dev, "_tap_burst")


def test_size_limit_turns_it_off(on, monkeypatch):
    monkeypatch.setenv("HIRO_TAP_BURST_MB", "0.001")
    dev = Dev()
    b = _attach(dev)
    dev.tap(1, 1)
    b.thread.join(3)
    assert b.off and len(list(on.glob("*/*.jpg"))) == 1


def test_attach_twice_only_changes_page(on):
    dev = Dev()
    b = _attach(dev, "HIF_EXAM")
    tap = dev.tap
    assert _attach(dev, "CONSULT") is b and dev.tap is tap and b.page() == "CONSULT"
