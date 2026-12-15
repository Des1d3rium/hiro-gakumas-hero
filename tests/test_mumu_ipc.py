"""N346（12-15 用户定 (c)）：MuMu 截图走 external_renderer_ipc（nemu_capture_display），缺省关，拿不到帧退回 adb。

12-15 Windows MuMu 6.8.8 实测（.temp/collect-all-25min-20261213/n346-nemu-api-notes.md）：nx_device\\12.0\\shell\\sdk 的 dll +
MuMu 根目录 connect 成功；按游戏包名取到 display 2（900×1600 游戏画面），display 0 是模拟器桌面；帧是 RGBA、上下颠倒，
翻过来后和 adb screencap 除动画区域外逐字节相同；一帧 5.4 ms（adb 166 ms）。这里用假的底层接口测逻辑，ctypes 绑定只能在 Windows 上实测。
"""

from hiro.devices import mumu_ipc

import numpy as np
import pytest


def _rgba_flipped(bgr: np.ndarray) -> bytes:
    """把一张 BGR 图做成 nemu 给的样子：RGBA、上下颠倒。"""
    rgba = np.dstack([bgr[..., 2], bgr[..., 1], bgr[..., 0], np.full(bgr.shape[:2], 255, np.uint8)])
    return rgba[::-1].tobytes()


class FakeLib:
    def __init__(self, frame: np.ndarray | None, *, handle=1, display=2):
        self.frame, self.handle, self.display = frame, handle, display
        self.calls: list = []

    def connect(self, root: str, index: int) -> int:
        self.calls.append(("connect", root, index))
        return self.handle

    def disconnect(self, h: int) -> None:
        self.calls.append(("disconnect", h))

    def display_id(self, h: int, package: str) -> int:
        self.calls.append(("display", h, package))
        return self.display

    def capture(self, h: int, display: int):
        self.calls.append(("capture", h, display))
        if self.frame is None:
            return None
        hh, w = self.frame.shape[:2]
        return w, hh, _rgba_flipped(self.frame)


def _img(h=16, w=9):
    rng = np.random.default_rng(0)
    return rng.integers(0, 256, (h, w, 3), dtype=np.uint8)


@pytest.mark.parametrize(
    ("env", "platform", "want"),
    [({}, "win32", False), ({"HIRO_MUMU_IPC": "1"}, "win32", True), ({"HIRO_MUMU_IPC": "1"}, "darwin", False),
     ({"HIRO_MUMU_IPC": "0"}, "win32", False)],
)  # fmt: skip
def test_switch_defaults_off_and_windows_only(env, platform, want):
    assert mumu_ipc.enabled(env, platform=platform) is want


def test_dll_search_order_newest_layout_first():
    root = r"C:\Program Files\Netease\MuMu"
    have = {
        root + r"\nx_device\12.0\shell\sdk\external_renderer_ipc.dll",
        root + r"\nx_main\sdk\external_renderer_ipc.dll",
    }
    assert mumu_ipc.find_dll([root], exists=have.__contains__) == (
        root,
        root + r"\nx_device\12.0\shell\sdk\external_renderer_ipc.dll",
    )
    assert mumu_ipc.find_dll([root], exists=lambda p: False) is None


def test_roots_from_install_dirs():
    dirs = [r"C:\Program Files\Netease\MuMu\nx_main", r"C:\Program Files\Netease\MuMuPlayer-12.0\shell", r"D:\MuMu"]
    assert mumu_ipc.roots(dirs) == [
        r"C:\Program Files\Netease\MuMu",
        r"C:\Program Files\Netease\MuMuPlayer-12.0",
        r"D:\MuMu",
    ]


def test_frame_is_flipped_and_converted_to_bgr():
    img = _img()
    cap = mumu_ipc.NemuCapture(FakeLib(img), root="R", index=2, package="pkg")
    got = cap.frame(expect=img.shape)
    assert got is not None and np.array_equal(got, img)
    lib = cap.lib
    assert ("connect", "R", 2) in lib.calls and ("display", 1, "pkg") in lib.calls and ("capture", 1, 2) in lib.calls


def test_no_frame_until_adb_shape_known_or_when_shape_differs():
    img = _img()
    cap = mumu_ipc.NemuCapture(FakeLib(img), root="R", index=2, package="pkg")
    assert cap.frame(expect=None) is None  # 第一张让 adb 截：先知道画面多大
    assert cap.frame(expect=(9, 16, 3)) is None  # 和 adb 截的宽高不一样（横竖屏 / 拿错了显示）：退回 adb


def test_display_lookup_failure_falls_back_without_using_display_zero():
    """display 0 是模拟器桌面（12-15 实测）：按包名取不到显示时不拿 0 顶上，退回 adb。"""
    img = _img()
    lib = FakeLib(img, display=-1)
    cap = mumu_ipc.NemuCapture(lib, root="R", index=2, package="pkg")
    assert cap.frame(expect=img.shape) is None
    assert not any(c[0] == "capture" for c in lib.calls)


def test_connect_failure_falls_back():
    img = _img()
    cap = mumu_ipc.NemuCapture(FakeLib(img, handle=0), root="R", index=2, package="pkg")
    assert cap.frame(expect=img.shape) is None


def test_gives_up_for_the_session_after_repeated_failures():
    img = _img()
    lib = FakeLib(None)
    cap = mumu_ipc.NemuCapture(lib, root="R", index=2, package="pkg")
    for _ in range(mumu_ipc.MAX_FAILS):
        assert cap.frame(expect=img.shape) is None
    n = len(lib.calls)
    lib.frame = img
    assert cap.frame(expect=img.shape) is None and len(lib.calls) == n  # 这次会话不再试
    assert cap.disabled


def test_failure_rechecks_display_id_next_time():
    """游戏重启后 display id 可能变：截图失败后下次重新按包名取。"""
    img = _img()
    lib = FakeLib(None)
    cap = mumu_ipc.NemuCapture(lib, root="R", index=2, package="pkg")
    assert cap.frame(expect=img.shape) is None
    lib.frame = img
    assert cap.frame(expect=img.shape) is not None
    assert sum(c[0] == "display" for c in lib.calls) == 2


def test_adb_device_uses_capture_and_falls_back_to_screencap():
    from hiro.devices.adb import AdbDevice

    img = np.zeros((1600, 900, 3), np.uint8)
    img[0, 0] = (1, 2, 3)
    raw = np.zeros((1600, 900, 4), np.uint8)
    head = np.array([900, 1600, 1, 0], "<u4").tobytes()
    cmds = []

    def run(argv, timeout):
        cmds.append(argv)
        return 0, head + raw.tobytes(), b""

    class Cap:
        def __init__(self):
            self.expects = []
            self.out = None

        def frame(self, expect):
            self.expects.append(expect)
            return self.out

    cap = Cap()
    d = AdbDevice("127.0.0.1:16448", adb="adb", run=run, capture=cap)
    d.screenshot()
    assert sum("screencap" in a for a in cmds) == 1 and cap.expects == [None]
    cap.out = img
    out = d.screenshot()
    assert sum("screencap" in a for a in cmds) == 1  # 这张走 nemu，没调 adb
    assert cap.expects[-1] == (1600, 900, 3) and out.shape[:2] == (1280, 720)
    cap.out = None
    d.screenshot()
    assert sum("screencap" in a for a in cmds) == 2  # 拿不到帧：退回 adb
