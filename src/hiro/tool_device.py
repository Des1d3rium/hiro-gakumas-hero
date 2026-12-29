"""工具脚本用的设备：hiro.devices 的统一接口 + hiro.runtime 的危险点击拦截，不经 kotonebot / KAA。

    from hiro.tool_device import open_tool_device
    d = open_tool_device()            # 按 HIRO_DEVICE 连设备
    img = d.screenshot()              # 720x1280 BGR；同时记成「最近一帧」，点击前的拦截看它
    d.tap(360, 640)                   # 点在 ジュエル / 購入 / 課金 / 有償 / 破棄 / リタイア 上、或危险弹窗开着时点别处：抛 DangerBlocked
    d.swipe(360, 900, 360, 450, duration=0.8, hold=0.3)

截图都走 Screen.shot()，所以拦截看到的是工具自己刚截的那一帧；那一帧太旧（或还没截过）时，拦截（hiro.runtime.guard.check_tap）
自己会先补拍一张再判断。
只读的工具也用它：读页面时点的翻页 / キャンセル 不会碰到上面那些词，真碰到了说明页面不是预期的那一页，停下比点下去好。
"""

from __future__ import annotations

import time

from hiro.devices import open_device
from hiro.runtime.frame import Screen
from hiro.runtime.guard import GuardedDevice

LIST_HOLD_S = 0.3  # 滚动列表时拖到终点停这么久再松手（不带惯性），读列表靠行重叠拼接的工具都用它


class ToolDevice(GuardedDevice):
    """GuardedDevice，截图顺带更新拦截用的最近一帧。"""

    def __init__(self, device, screen: Screen, *, flow=None):
        super().__init__(device, screen)
        self._flow = flow
        self._interrupted = self._stale = False
        self.manual = False  # 打断的原因是接管（不只是画面变了）

    def resume(self) -> None:
        """接住 TakeoverInterrupted、要从头重新看画面接着做时调（tools/write_formation.py）。"""
        self._interrupted = self._stale = self.manual = False

    def _checkpoint(self, *, act: bool = True) -> None:
        """同 Runtime 的暂停关口：被接管过马上抛；只是画面变了，等下一次要点 / 滑时再抛。"""
        why = "" if self._interrupted or self._flow is None else self._flow.hold(self._device, time.sleep)
        self.manual = self.manual or why == "manual"
        self._stale = self._stale or bool(why)
        if self._interrupted or self.manual or (act and self._stale):
            from hiro.runtime.loop import TakeoverInterrupted

            self._interrupted = True  # 旧步骤的清理代码也可能点击，不能在接管后 / 变了的页面继续执行。
            raise TakeoverInterrupted()

    def screenshot(self):
        self._checkpoint(act=False)
        return self._screen.shot().img

    def tap(self, x: int, y: int) -> None:
        self._checkpoint()
        super().tap(x, y)

    def __getattr__(self, name):
        method = super().__getattr__(name)
        if self._flow is None or name not in ("swipe", "type_text", "backspace", "finish_text_input"):
            return method

        def checked(*args, **kwargs):
            self._checkpoint()
            return method(*args, **kwargs)

        return checked


def open_tool_device(name: str | None = None, *, clock=time.monotonic, pausable: bool = False) -> ToolDevice:
    """连接并包装设备。可暂停工具在读取或操作设备前确认检查点。"""
    flow = None
    if pausable:
        from hiro.runtime.loop import _Flow

        flow = _Flow()
        flow.wait()  # 初次连接前没有旧的画面或操作可作废。
    dev = open_device(name)
    dev.connect()
    return ToolDevice(dev, Screen(dev, clock), flow=flow)
