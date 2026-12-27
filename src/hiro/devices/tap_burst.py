"""点击后连拍（开发者用，缺省关）：每次点击 / 滑动后几秒内密集存帧，用来量动画多久停、收集「没停稳」的画面做离线测试。

    HIRO_TAP_BURST=1       打开
    HIRO_TAP_BURST_MB      每个进程最多存多少 MB（缺省 600），到了就不再拍

存在 <排查截图目录>/tap-burst/<时间>-<序号>-<页面>/：tap.json 记点击，NNNN.jpg 是点完后第 NNNN 毫秒的画面；
tap.json 的 full 是拍满了没有（很快又点了下一下、进了考试、截图出错都算没拍满）。
排查截图目录跟着任务走（hiro.imgio.calib_root），设置里截图选「不保存」时正常结束后一起删掉。用 tools/audit/tap_settle.py 统计。

做法：attach 把设备实例上的方法换成带锁的，后台线程和主线程不会同时用设备；连拍每张之间放开锁，主线程最多多等一张截图。
考试里不拍（出牌的等待单独调过速度）。截图出错或太慢就结束这一次，连着 BAD_MAX 次（adb 一张要 1 秒多）才关掉、本次运行不再拍。
scrcpy 不接：它点击前拿「最近一帧的方向」核对有没有转屏，后台截图会把这个值刷新、让核对失效。
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path

from hiro import imgio
from hiro.devices import base

logger = logging.getLogger(__name__)

ENV, MB_ENV = "HIRO_TAP_BURST", "HIRO_TAP_BURST_MB"
SECONDS = 3.0  # 点完拍多久
INTERVAL_S = 0.2  # 两张之间
SLOW_S = 0.6  # 一张截图超过这么久算慢：会拖慢主线程
BAD_MAX = 3  # 又慢或出错连着这么多次、中间一张正常的都没有，就关掉
MAX_MB = 600.0
JPEG_QUALITY = 90
ACTS = ("tap", "real_tap", "swipe")  # 做完开始连拍
CUTS = (*ACTS, "connect", "close")  # 做之前先让正在拍的停下
LOCKED = ("screenshot", "orientation", "type_text", "backspace", "shell", "connect", "close")  # 只加锁
NO_BURST = ("scrcpy",)  # 见模块说明
EXAM = frozenset(
    {"HIF_EXAM", "EXAM", "TOWER_EXAM", "EXAM_CARD_MOVE", "PRACTICE", "TOPS_EXAM", "TOPS_LESSON"}
)  # 出牌的页面；考前说明、结算页照拍


def enabled(env=None) -> bool:
    return str((os.environ if env is None else env).get(ENV, "")).strip().lower() in ("1", "on", "true", "yes")


def _max_bytes() -> float:
    try:
        return float(os.environ.get(MB_ENV) or MAX_MB) * 1e6
    except ValueError:
        return MAX_MB * 1e6


def skip_page(page: str) -> bool:
    return page in EXAM


class TapBurst:
    def __init__(self, device, page: Callable[[], str], root: Path | None = None):
        self.page = page
        self.root = root
        self.lock = threading.RLock()  # 设备自己的 tap 里会再调 screenshot，要能重入
        self.off, self.bad = False, 0
        self.device = device
        self.bytes, self.limit = 0, _max_bytes()
        self.n = 0  # 第几次动作；也是「当前这次」的标记，变了旧的连拍就停
        self.thread: threading.Thread | None = None
        self._shoot = device.screenshot
        for name in (*ACTS, *LOCKED):
            fn = getattr(device, name, None)
            if callable(fn):
                setattr(device, name, self._wrap(name, fn))

    def _wrap(self, name: str, fn):
        def call(*a, **kw):
            if name in CUTS:
                self.n += 1  # 先让上一次的连拍停下，再等锁
            with self.lock:
                out = fn(*a, **kw)
            if name in ACTS:
                self._start(name, a)
            return out

        return call

    def _start(self, kind: str, args: tuple) -> None:
        if self.off:
            return
        try:
            page = re.sub(r"[^\w-]", "_", self.page() or "main")[:40]
            if skip_page(page):
                return
            n, t0 = self.n, time.monotonic()
            meta = {"kind": kind, "at": [int(v) for v in args[:4]], "page": page, "t": time.time(), "full": False}
            self.thread = threading.Thread(target=self._run, args=(n, t0, meta), name="tap-burst", daemon=True)
            self.thread.start()
        except Exception as e:  # noqa: BLE001  旁路，出错不影响点击
            self._stop(f"起不来：{e}")

    def _stop(self, why: str) -> None:
        if not self.off:
            self.off = True
            logger.warning("点击后连拍关掉，本次运行不再拍（不影响对局）：%s", why)

    def _bad(self, why: str) -> None:
        self.bad += 1
        logger.info("点击后连拍：这一次没拍完（连着第 %d 次）：%s", self.bad, why)
        if self.bad >= BAD_MAX:
            self._stop(why)

    def _shot(self):
        """截一张，不留痕迹：主线程按「最近一帧」记着的原生尺寸和原生图（base._LAST）截完还原。
        还原前那一瞬主线程正好存帧的话，那一帧只是少记原生尺寸，不影响点击。"""
        screen, last = getattr(self.device, "screen", None), base._LAST
        kept = (screen.native, screen.crop) if screen is not None else None
        try:
            return self._shoot()
        finally:
            base._LAST = last
            if screen is not None and kept is not None and kept[0] is not None:
                screen.native, screen.crop = kept

    def _run(self, n: int, t0: float, meta: dict) -> None:
        try:
            root = self.root or imgio.calib_root() / "tap-burst"
            folder = root / f"{time.strftime('%Y%m%d-%H%M%S')}-{n:04d}-{meta['page']}"
            folder.mkdir(parents=True, exist_ok=True)
            note = folder / "tap.json"
            note.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            hung = getattr(self.device, "hung", None)
            while not self.off:
                with self.lock:
                    start = time.monotonic()
                    if self.n != n or skip_page(self.page()):
                        return
                    if start - t0 > SECONDS:
                        note.write_text(json.dumps({**meta, "full": True}, ensure_ascii=False), encoding="utf-8")
                        return
                    if hung is not None and hung():
                        return self._bad("游戏窗口无响应")  # 等它恢复是主线程的事，不占着锁等
                    img = self._shot()
                    took = time.monotonic() - start
                path = folder / f"{int((start - t0) * 1000):04d}.jpg"
                imgio.imwrite(str(path), img, [1, JPEG_QUALITY])  # 1 = cv2.IMWRITE_JPEG_QUALITY
                self.bytes += path.stat().st_size
                if took > SLOW_S:
                    return self._bad(f"截一张要 {took:.1f} 秒")
                self.bad = 0  # 正常存下一张就不算「连着」了：对局里多数连拍会被下一下点击打断，不能只在拍满时清
                if self.bytes >= self.limit:
                    return self._stop(f"已存 {self.bytes / 1e6:.0f} MB，到上限（{MB_ENV}）")
                time.sleep(max(0.02, INTERVAL_S - (time.monotonic() - start)))
        except Exception as e:  # noqa: BLE001  旁路，出错不影响对局
            self._bad(f"{type(e).__name__}: {e}")


def attach(device, page: Callable[[], str]) -> None:
    """开关开着就给 device 接上连拍；同一个设备再接一次（日常、培育先后各建一个 Runtime）只换判页函数。"""
    if not enabled():
        return
    if (b := getattr(device, "_tap_burst", None)) is not None:
        b.page = page
        return
    if getattr(device, "name", "") in NO_BURST:
        logger.warning("点击后连拍（%s）不支持 %s，没打开", ENV, device.name)
        return
    device._tap_burst = TapBurst(device, page)
    logger.info("点击后连拍开着（%s）：每次点击后 %.0f 秒内存帧到 tap-burst/", ENV, SECONDS)
