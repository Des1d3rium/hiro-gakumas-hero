"""MuMu 截图走模拟器自带的 external_renderer_ipc.dll（N346，12-15 用户定：缺省关，拿不到帧退回 adb）。

adb exec-out screencap 一帧约 166 ms；MuMu 自带的截图接口（nemu_capture_display）约 5 ms（12-15 Windows MuMu 6.8.8 实测，
记录在私有库 .temp/collect-all-25min-20261213/n346-nemu-api-notes.md）。这里自己用 ctypes 调这个 dll 的 C 接口，不含第三方代码。
只换截图；点击、滑动照旧走 adb。

    HIRO_MUMU_IPC   1 / on = 开（缺省关）；只在 Windows + HIRO_DEVICE=mumu 时生效
    HIRO_MUMU_ROOT  MuMu 安装根目录（放 nx_main、nx_device 的那层）；不设就从 hiro.devices.mumu 找到的目录往上推

接口（MuMu 安装目录下 nx_device\\<安卓版本>\\shell\\sdk、shell\\sdk 或 nx_main\\sdk 里的 external_renderer_ipc.dll）：
- int nemu_connect(const wchar_t* root, int index)：返回句柄，0 = 失败
- void nemu_disconnect(int handle)
- int nemu_get_display_id(int handle, const char* package, int app_index)：游戏所在的显示，< 0 = 失败
  （MuMu 后台运行时游戏在单独的显示上：实测是 2；显示 0 是模拟器桌面，不能拿来顶）
- int nemu_capture_display(int handle, unsigned display, int size, int* w, int* h, unsigned char* pixels)：
  size=0 先问宽高，再给 w*h*4 的缓冲区取帧，返回 0 = 成功；像素是 RGBA、上下颠倒
任何一步失败（连不上、取不到显示、截图出错、宽高和 adb 截的不一样）这一张就退回 adb；连续 MAX_FAILS 次失败，这次会话不再试。
"""

from __future__ import annotations

import contextlib
import logging
import os
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import PureWindowsPath

import numpy as np

logger = logging.getLogger(__name__)

SWITCH = "HIRO_MUMU_IPC"
DLL = "external_renderer_ipc.dll"
DLL_DIRS = (r"nx_device\15.0\shell\sdk", r"nx_device\12.0\shell\sdk", r"shell\sdk", r"nx_main\sdk")  # 新到旧
MAX_FAILS = 3


def enabled(env: Mapping[str, str] | None = None, *, platform: str | None = None) -> bool:
    env = env if env is not None else os.environ
    on = (env.get(SWITCH) or "").strip().lower() in ("1", "on", "true", "yes")
    return on and (platform or sys.platform) == "win32"


def roots(install_dirs: Iterable[str]) -> list[str]:
    """hiro.devices.mumu.install_dirs（放 adb.exe 的 …\\nx_main、…\\shell）→ MuMu 安装根目录。"""
    out: list[str] = []
    for d in install_dirs:
        p = PureWindowsPath(d)
        r = str(p.parent) if p.name.lower() in ("nx_main", "shell") else str(p)
        if r.lower() not in {x.lower() for x in out}:
            out.append(r)
    return out


def find_dll(candidates: Iterable[str], *, exists: Callable[[str], bool] = os.path.exists) -> tuple[str, str] | None:
    """(根目录, dll 路径)：按根目录顺序、每个根目录按新到旧的目录找；都没有返回 None。"""
    for root in candidates:
        for sub in DLL_DIRS:
            path = str(PureWindowsPath(root) / sub / DLL)
            if exists(path):
                return root, path
    return None


class CtypesLib:
    """external_renderer_ipc.dll 的 ctypes 绑定（只在 Windows 上能用）。"""

    def __init__(self, dll: str):
        import ctypes

        self._ct = ctypes
        add = getattr(os, "add_dll_directory", None)  # 只有 Windows 有
        if add is not None:
            add(str(PureWindowsPath(dll).parent))
        lib = ctypes.CDLL(dll)
        lib.nemu_connect.argtypes = [ctypes.c_wchar_p, ctypes.c_int]
        lib.nemu_connect.restype = ctypes.c_int
        lib.nemu_disconnect.argtypes = [ctypes.c_int]
        lib.nemu_disconnect.restype = None
        lib.nemu_get_display_id.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        lib.nemu_get_display_id.restype = ctypes.c_int
        lib.nemu_capture_display.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                                             ctypes.POINTER(ctypes.c_int), ctypes.c_void_p]  # fmt: skip
        lib.nemu_capture_display.restype = ctypes.c_int
        self._lib = lib

    def connect(self, root: str, index: int) -> int:
        return int(self._lib.nemu_connect(root, index))

    def disconnect(self, h: int) -> None:
        self._lib.nemu_disconnect(h)

    def display_id(self, h: int, package: str) -> int:
        return int(self._lib.nemu_get_display_id(h, package.encode(), 0))

    def capture(self, h: int, display: int) -> tuple[int, int, bytes] | None:
        ct = self._ct
        w, hh = ct.c_int(0), ct.c_int(0)
        if self._lib.nemu_capture_display(h, display, 0, ct.byref(w), ct.byref(hh), None) != 0:
            return None
        if w.value <= 0 or hh.value <= 0:
            return None
        buf = (ct.c_ubyte * (w.value * hh.value * 4))()
        if self._lib.nemu_capture_display(h, display, len(buf), ct.byref(w), ct.byref(hh), buf) != 0:
            return None
        return w.value, hh.value, bytes(buf)


class NemuCapture:
    """一个 MuMu 实例的截图：frame(expect) 给 BGR 图，拿不到（或宽高不是 expect）给 None，调用方退回 adb。"""

    def __init__(self, lib, *, root: str, index: int, package: str):
        self.lib, self.root, self.index, self.package = lib, root, index, package
        self.handle = 0
        self.display: int | None = None
        self.fails = 0
        self.disabled = False

    def _fail(self, why: str) -> None:
        self.fails += 1
        self.display = None  # 下次重新按包名取（游戏重启后可能换了显示）
        if self.fails >= MAX_FAILS:
            self.disabled = True
            logger.warning("MuMu 截图接口连续 %d 次拿不到帧（%s）：这次改用 adb 截图", self.fails, why)
        else:
            logger.info("MuMu 截图接口这张没拿到（%s）：退回 adb", why)

    def frame(self, expect: tuple[int, ...] | None) -> np.ndarray | None:
        if self.disabled or expect is None:
            return None
        try:
            if not self.handle:
                self.handle = self.lib.connect(self.root, self.index)
                if not self.handle:
                    self._fail("连不上")
                    return None
            if self.display is None:
                d = self.lib.display_id(self.handle, self.package)
                if d < 0:
                    self._fail(f"找不到游戏所在的显示（{d}）")
                    return None
                self.display = d
            got = self.lib.capture(self.handle, self.display)
        except OSError as e:
            self._fail(str(e))
            return None
        if got is None:
            self._fail("截图出错")
            return None
        w, h, pixels = got
        if len(pixels) != w * h * 4 or (h, w) != tuple(expect[:2]):
            self._fail(f"宽高 {w}×{h} 和 adb 的 {expect[1]}×{expect[0]} 不一样")
            return None
        self.fails = 0
        rgba = np.frombuffer(pixels, np.uint8).reshape(h, w, 4)[::-1]
        return np.ascontiguousarray(rgba[..., 2::-1])

    def close(self) -> None:
        if self.handle:
            with contextlib.suppress(OSError):
                self.lib.disconnect(self.handle)
            self.handle = 0


def capture_for(index: int, package: str, env: Mapping[str, str] | None = None) -> NemuCapture | None:
    """开关开着、在 Windows 上、找得到 dll 时给一个 NemuCapture；否则 None（照旧只用 adb）。"""
    env = env if env is not None else os.environ
    if not enabled(env):
        return None
    from hiro.devices import mumu

    cands = [env["HIRO_MUMU_ROOT"]] if env.get("HIRO_MUMU_ROOT") else roots(mumu.install_dirs(env))
    found = find_dll(cands)
    if found is None:
        logger.warning("MuMu 截图接口：在 %s 下没找到 %s，改用 adb 截图", "、".join(cands), DLL)
        return None
    root, dll = found
    try:
        lib = CtypesLib(dll)
    except OSError as e:
        logger.warning("MuMu 截图接口：%s 加载不了（%s），改用 adb 截图", dll, e)
        return None
    logger.info("MuMu 截图走 %s（实例 %d），拿不到帧时退回 adb", dll, index)
    return NemuCapture(lib, root=root, index=index, package=package)
