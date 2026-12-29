"""横屏 LIVE 黑屏的处理（PlayCover 已知问题，PlayCover issue #1496、社区「画面回転でブラックアウトしたらフルスクリーン切替」）。

选拔赛 / 本战结束后的 LIVE 要求横屏，PlayCover 窗口不跟着转，游戏在跑但画面全黑、后台点击无效。
进入全屏（应用菜单「显示 → 进入全屏幕」）会让窗口重新布局，LIVE 就能渲染；LIVE 结束回到竖屏后再退出全屏，否则又是黑屏。
菜单操作需要把游戏短暂切到前台，结束后把原来的前台应用还回去。实机 2026-10-31 第四局验证。

旋转窗口（HIRO_LIVE_ROTATE=1，默认关）：PlayCover 里学マス的分辨率设成「可调整大小」、长宽比设成「自由比例」时
（PlayCover #1998 / PlayTools #202，hguandl 分支 v3.1.0.maa.1 起），游戏的屏幕尺寸跟着窗口走。
这时把窗口内容区宽高对调成横向，游戏就按横屏重新布局、LIVE 能渲染，不用切全屏：不抢前台、标题栏还在（点击不用补偏移）。
LIVE 结束后把窗口还原。转了还黑或画面不对就还原重试，第二次还不行这一场改回切全屏。
"""

from __future__ import annotations

import logging
import os
import plistlib
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING
from xml.parsers.expat import ExpatError

if TYPE_CHECKING:
    from AppKit import NSRunningApplication  # pyobjc，只在 macOS 上有

BUNDLE_ID = "jp.co.bandainamcoent.BNEI0421"
MENU_VIEW = "显示"  # 系统语言为中文；英文 / 日文系统按下面的候选找
ENTER = ("进入全屏幕", "Enter Full Screen", "フルスクリーンにする")
EXIT = ("退出全屏幕", "Exit Full Screen", "フルスクリーンを解除")
MENUS = ("显示", "View", "表示")

logger = logging.getLogger(__name__)


def _game_pid() -> int | None:
    from AppKit import NSRunningApplication

    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE_ID)
    return int(apps[0].processIdentifier()) if apps and len(apps) else None


def _front_app():
    from AppKit import NSWorkspace

    return NSWorkspace.sharedWorkspace().frontmostApplication()


def _click_menu(pid: int, items: tuple[str, ...]) -> bool:
    script = f"""
tell application "System Events" to tell (first process whose unix id is {pid})
  set frontmost to true
  delay 0.5
  repeat with mname in {{{", ".join(f'"{m}"' for m in MENUS)}}}
    try
      set theMenu to menu 1 of menu bar item (mname as text) of menu bar 1
      repeat with itm in {{{", ".join(f'"{i}"' for i in items)}}}
        if exists menu item (itm as text) of theMenu then
          click menu item (itm as text) of theMenu
          return "ok"
        end if
      end repeat
    end try
  end repeat
  return "none"
end tell"""
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
    global _LAST_ERR
    _LAST_ERR = r.stderr or ""
    return r.stdout.strip() == "ok"


_LAST_ERR = ""  # 上一次 osascript 的报错（看是不是没有「自动化」权限：-1743）
AUTOMATION_HINT = "系统设置 → 隐私与安全性 → 自动化 → 初星助手，打开「System Events」"


def _automation_denied() -> bool:
    """上一次点菜单被系统拒绝发送 Apple 事件（没有「自动化」权限控制 System Events，osascript 报 -1743）。"""
    return (
        "-1743" in _LAST_ERR
        or "Not authorized to send Apple events" in _LAST_ERR
        or "不允许发送 Apple 事件" in _LAST_ERR
    )


ROTATE_ENV = "HIRO_LIVE_ROTATE"
PLAYCOVER_SETTINGS = Path.home() / "Library/Containers/io.playcover.PlayCover/App Settings" / f"{BUNDLE_ID}.plist"
RESIZABLE = 6  # PlayCover 设置 resolution：可调整大小
FREE_ASPECT = 0  # resizableAspectRatioType：自由比例
TITLE_BAR = 28  # 窗口标题栏高度（点）；宽高按内容区对调，标题栏不算进去
RESTORE_WAIT_S = 5.0  # 还原后等窗口尺寸到位最多这么久
RESTORE_QUIET_S = 1.0  # 尺寸到位后再静默这么久才截下一张（重新布局的瞬间截图，实机见过游戏卡住，这是缓解）


def rotate_available() -> bool:
    """能不能用旋转窗口代替切全屏：开关 HIRO_LIVE_ROTATE=1（默认关），且 PlayCover 设置是「可调整大小 + 自由比例」。"""
    if os.environ.get(ROTATE_ENV) != "1":
        return False
    try:
        with PLAYCOVER_SETTINGS.open("rb") as f:
            settings = plistlib.load(f)
    except (OSError, plistlib.InvalidFileException, ExpatError):
        return False  # 没有这个设置文件（不是 PlayCover，或者没改过设置）或读坏了：照旧切全屏
    return settings.get("resolution") == RESIZABLE and settings.get("resizableAspectRatioType") == FREE_ASPECT


def _osa(script: str) -> str:
    global _LAST_ERR
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        logger.warning("osascript 20 秒没返回（多半没有辅助功能 / 自动化权限），这一步按失败处理")
        _LAST_ERR = "timeout"
        return ""
    _LAST_ERR = r.stderr or ""
    return r.stdout.strip()


def _main_window(pid: int, body: str) -> str:
    """在游戏进程面积最大的窗口（best）上执行 body。"""
    return _osa(f"""
tell application "System Events" to tell (first process whose unix id is {pid})
  set best to missing value
  set bestArea to 0
  repeat with w in windows
    try
      set {{ww, hh}} to size of w
      if ww * hh > bestArea then
        set best to w
        set bestArea to ww * hh
      end if
    end try
  end repeat
  if best is missing value then return "nowindow"
{body}
end tell""")


def window_state(pid: int) -> tuple[tuple[int, int, int, int], bool] | None:
    """主窗口 ((x, y, w, h), 是否全屏)，辅助功能坐标（左上原点，单位点）。读不到 None。"""
    out = _main_window(
        pid,
        """  set {xx, yy} to position of best
  set {ww, hh} to size of best
  return (xx as text) & "," & (yy as text) & "," & (ww as text) & "," & (hh as text) & "," & ((value of attribute "AXFullScreen" of best) as text)""",
    )
    parts = out.split(",")
    if len(parts) != 5:
        return None
    x, y, w, h = (int(float(v)) for v in parts[:4])
    return (x, y, w, h), parts[4] == "true"


def _set_frame(pid: int, frame: tuple[int, int, int, int], *, size_first: bool) -> bool:
    """改窗口位置和尺寸。转横向先挪位置再改尺寸；还原先改尺寸再挪位置。"""
    x, y, w, h = frame
    pos, size = f"  set position of best to {{{x}, {y}}}", f"  set size of best to {{{w}, {h}}}"
    body = "\n".join((size, pos) if size_first else (pos, size))
    return _main_window(pid, body + '\n  return "ok"') == "ok"


def _visible_area() -> tuple[int, int, int, int]:
    """主显示器可用区域（去掉菜单栏 / 程序坞），辅助功能坐标 (x, y, w, h)。"""
    from AppKit import NSScreen  # type: ignore[import-not-found]  # macOS play extra

    screen = NSScreen.screens()[0]
    full, vis = screen.frame(), screen.visibleFrame()
    top = full.size.height - (vis.origin.y + vis.size.height)
    return int(vis.origin.x), int(top), int(vis.size.width), int(vis.size.height)


def rotated_frame(frame, area, title_bar: int = TITLE_BAR) -> tuple[int, int, int, int]:
    """窗口内容区宽高对调后的 frame：左上角不动，放不下就往回挪，比可用区域还大就等比缩小。"""
    x, y, w, h = frame
    cw, ch = w, h - title_bar
    ax, ay, aw, ah = area
    scale = min(1.0, aw / ch, (ah - title_bar) / cw)
    nw, nh = int(ch * scale), int(cw * scale) + title_bar
    return max(ax, min(x, ax + aw - nw)), max(ay, min(y, ay + ah - nh)), nw, nh


def frozen_exit_enabled() -> bool:
    """开关 HIRO_LIVE_FROZEN_EXIT=1（默认关，协调 11-17 初 True End LIVE）：全屏里 LIVE 画面冻住（游戏其实暂停了，全屏里看不到暂停提示）
    FROZEN_S 秒就退出全屏；退出后竖屏显示「画面タップで再開」，由中断层 live_resume 点掉。"""
    import os

    return os.environ.get("HIRO_LIVE_FROZEN_EXIT") == "1"


class LandscapeGuard:
    """controller 每轮喂一帧：黑屏持续 BLACK_S 秒 → 进全屏；全屏中 LIVE 计时消失或又黑屏持续 → 退全屏并还原前台应用。
    能旋转时（rotate_available）黑屏 ROTATE_BLACK_S 秒就转窗口，LIVE 结束后还原；rotated 和 fullscreen 分开记，
    点击偏移（scenes._fullscreen_dy）只在真全屏时补。"""

    BLACK_S = 20.0
    ROTATE_BLACK_S = 5.0  # 旋转不抢前台，黑这么久就转
    ROTATE_TRIES = 2  # 转了没出画面（还黑 / 竖屏画面）就还原重试；这么多次都不行，这一场改回切全屏
    EXIT_PORTRAIT_S = 10.0  # 转了以后竖屏有画面持续这么久：不是 LIVE（长加载黑屏被当成 LIVE），还原
    EXIT_BLACK_S = 8.0
    FROZEN_S = 8.0  # 全屏横屏画面连续这么久几乎不变 = LIVE 暂停（演出镜头一直在动）
    FROZEN_DIFF = 1.0  # 相邻两帧 64x36 灰度缩略图平均差小于这个算没变（实机冻住的两帧完全相同）

    def __init__(self, *, active: bool = True):
        self.active = active  # 只有 PlayCover 有横屏黑屏问题；其他平台（模拟器 / DMM）只用 in_live 判断，不切全屏
        self.black_since: float | None = None
        self.fullscreen = False
        self.rotated = False
        self.saved_frame: tuple[int, int, int, int] | None = None  # 旋转前的窗口，还原用；None 时再对调一次
        self.seen_live = False  # 转了以后看到过横屏画面
        self.rotate_fails = 0  # 这一场转了没出画面的次数
        self.portrait_since: float | None = None
        self._rotate: bool | None = None  # rotate_available() 的结果，第一次要用时读
        self.prev_front: NSRunningApplication | None = None
        self.entered_at = 0.0
        self.frozen_since: float | None = None
        self._thumb = None

    def in_live(self, img) -> bool:
        """LIVE 演出中（横向画面、全屏中或黑屏）：画面本来就认不出，调用方不要按「持续未识别」停下。"""
        if img is None:
            return self.fullscreen
        mid = img[img.shape[0] // 8 : img.shape[0] * 7 // 8, img.shape[1] // 8 : img.shape[1] * 7 // 8]
        return self.fullscreen or self.rotated or img.shape[1] > img.shape[0] or float(mid.mean()) < 3.0

    def rotate_on(self) -> bool:
        if self._rotate is None:
            self._rotate = rotate_available()
        return self._rotate

    def can_rotate(self) -> bool:
        return self.rotate_on() and self.rotate_fails < self.ROTATE_TRIES

    def tick(self, img, texts: list[str] | None = None) -> bool:
        """返回 True 表示本轮做了窗口操作（调用方跳过本轮分发）。"""
        if not self.active:
            return False
        now = time.monotonic()
        # 只看中间区域：全屏后窗口顶部有一条白边，整帧均值会超过阈值（q8 / q9 LIVE 结束后一直没退出全屏）
        black = (
            img is not None
            and float(img[img.shape[0] // 8 : img.shape[0] * 7 // 8, img.shape[1] // 8 : img.shape[1] * 7 // 8].mean())
            < 3.0
        )
        if not black:
            self.black_since = None
        elif self.black_since is None:
            self.black_since = now
        if self.rotated:
            return self._tick_rotated(img, black, now)
        if not self.fullscreen and img is not None and img.shape[1] > img.shape[0] and not black:
            # 横向且有画面：已经在横向窗口里。窗口是横向普通窗口（上一段进程转的）就当旋转，否则当全屏（例如人工点了「进入全屏幕」），之后照常负责退出
            self._adopt(now)
            if self.rotated:
                return False
        if not self.fullscreen:
            if self.black_since is not None and self.can_rotate() and now - self.black_since >= self.ROTATE_BLACK_S:
                return self._rotate_enter() or self._enter()
            if black and now - self.black_since >= self.BLACK_S:
                return self._enter()
            return False
        # 全屏中：LIVE 结束后游戏回竖屏 → 横向全屏窗口又是黑的
        if black and now - self.black_since >= self.EXIT_BLACK_S and now - self.entered_at > 30:
            return self._exit()
        if self._frozen(img, black, now):
            logger.warning(
                "全屏 LIVE 画面 %.0fs 没变（游戏暂停了，全屏里看不到「画面タップで再開」）：退出全屏",
                now - self.frozen_since,
            )
            self.frozen_since = None
            return self._exit()
        return False

    def _frozen(self, img, black: bool, now: float) -> bool:
        if not frozen_exit_enabled() or img is None or black or img.shape[1] <= img.shape[0]:
            self.frozen_since, self._thumb = None, None
            return False
        import cv2

        thumb = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 36)).astype("float32")
        same = self._thumb is not None and float(abs(thumb - self._thumb).mean()) < self.FROZEN_DIFF
        self._thumb = thumb
        if not same:
            self.frozen_since = None
            return False
        if self.frozen_since is None:
            self.frozen_since = now
        return now - self.frozen_since >= self.FROZEN_S and now - self.entered_at >= self.FROZEN_S

    def _adopt(self, now: float) -> None:
        pid = _game_pid() if self.rotate_on() else None
        state = window_state(pid) if pid is not None else None
        if state is not None and not state[1]:
            logger.warning("已经是横向窗口（不在全屏里）：当成旋转，LIVE 结束后还原")
            self.rotated, self.saved_frame, self.seen_live, self.entered_at = True, None, True, now
        else:
            self.fullscreen, self.entered_at = True, now

    def _tick_rotated(self, img, black: bool, now: float) -> bool:
        landscape = img is not None and img.shape[1] > img.shape[0]
        if landscape and not black:
            self.seen_live = True
        portrait = img is not None and not landscape and not black
        if not portrait:
            self.portrait_since = None
        elif self.portrait_since is None:
            self.portrait_since = now
        if self.seen_live:
            if self.black_since is not None and now - self.black_since >= self.EXIT_BLACK_S:
                return self._rotate_exit("LIVE 结束")
            if self.portrait_since is not None and now - self.portrait_since >= self.EXIT_PORTRAIT_S:
                return self._rotate_exit("横向窗口里一直是竖屏画面")
            return False
        # 还没出过横屏画面：转得不对（只是加载黑屏），还原重试
        if (self.black_since is not None and now - self.black_since >= self.EXIT_BLACK_S) or (
            self.portrait_since is not None and now - self.portrait_since >= self.EXIT_PORTRAIT_S
        ):
            self.rotate_fails += 1
            return self._rotate_exit(f"转了 {now - self.entered_at:.0f}s 没出横屏画面（第 {self.rotate_fails} 次）")
        return False

    def _rotate_enter(self) -> bool:
        """转成横向窗口；成功 True。窗口在全屏里、读不到或改不了返回 False（调用方改走切全屏）。"""
        pid = _game_pid()
        state = window_state(pid) if pid is not None else None
        if pid is None or state is None or state[1]:
            return False
        frame = state[0]
        target = rotated_frame(frame, _visible_area())
        if frame[2] > frame[3] - TITLE_BAR:
            # 上一段进程留下的横向窗口，LIVE 已经结束（黑的）：转回竖向，不进旋转状态，免得把横向尺寸当原窗口记下
            ok = _set_frame(pid, target, size_first=True)
            logger.warning(
                "横向窗口黑屏 %.0fs：转回竖向 %s → %s（%s）",
                self.ROTATE_BLACK_S,
                frame,
                target,
                "成功" if ok else "失败",
            )
            if ok:
                self._wait_size(pid, target)
                self.black_since = None
            return ok
        ok = _set_frame(pid, target, size_first=False)
        logger.warning(
            "横屏 LIVE 黑屏 %.0fs：旋转窗口 %s → %s（%s）", self.ROTATE_BLACK_S, frame, target, "成功" if ok else "失败"
        )
        if not ok:
            return False
        self.rotated, self.saved_frame, self.seen_live = True, frame, False
        self.entered_at, self.black_since, self.portrait_since = time.monotonic(), None, None
        return True

    def _rotate_exit(self, why: str) -> bool:
        pid = _game_pid()
        state = window_state(pid) if pid is not None else None
        acted = ok = False
        if pid is not None and state is not None:
            # 接管的横向窗口：第一次还原时定下目标，没确认到位的重试接着用它，不按已改过的窗口重算
            if self.saved_frame is None:
                self.saved_frame = rotated_frame(state[0], _visible_area())
            target = self.saved_frame
            acted = _set_frame(pid, target, size_first=True)
            ok = acted and self._wait_size(pid, target)
            logger.warning("%s：还原窗口 %s → %s（%s）", why, state[0], target, "成功" if ok else "失败，稍后重试")
        else:
            logger.warning("%s：还原窗口，但读不到游戏窗口，稍后重试", why)
        self.black_since, self.portrait_since = None, None
        if ok:  # 没确认还原到位就留着待还原状态和原窗口框，下次接着还原，不重新转
            self.rotated, self.saved_frame = False, None
            if self.seen_live:
                self.rotate_fails = 0
        return acted  # 动过窗口就让调用方重截，不拿改窗口前的旧帧判页

    @staticmethod
    def _wait_size(pid: int, target: tuple[int, int, int, int]) -> bool:
        """窗口尺寸到位（位置可能被系统挪过，不比）再静默一会儿。"""
        deadline = time.monotonic() + RESTORE_WAIT_S
        while True:
            state = window_state(pid)
            if state is not None and state[0][2:] == target[2:]:
                time.sleep(RESTORE_QUIET_S)
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.2)

    def _enter(self) -> bool:
        pid = _game_pid()
        if pid is None:
            return False
        self.prev_front = _front_app()
        ok = _click_menu(pid, ENTER)
        if not ok and _click_menu(pid, EXIT):
            # 「进入全屏幕」点不到但有「退出全屏幕」：窗口还停在上一段进程留下的全屏里（DeviceGone 停机后 resume，11-25），
            # 全屏里又黑了这么久 = LIVE 已经结束、游戏回竖屏：退出全屏（同「全屏中黑屏就退」）。以前每 2 秒点一次进入全屏、永远不退
            logger.warning("横屏黑屏 %.0fs，但窗口已经在全屏里（上一段留下的）：退出全屏", self.BLACK_S)
            self.fullscreen, self.black_since = False, None
            self.prev_front = None
            return True
        logger.warning("横屏 LIVE 黑屏 %.0fs：进入全屏让窗口重新布局（%s）", self.BLACK_S, "成功" if ok else "失败")
        if not ok:
            from hiro.devices import mac_access
            from hiro.loop.errors import ResumeBlocked

            if mac_access.trusted() is False:
                # N101（11-29 Mac G1r8）：没有辅助功能权限，点不了菜单，原来每 3 秒再试、黑屏 3 分钟后停机报 LOADING。
                # 立刻停下说清楚；开好权限后「开始培育」→「继续当前培育」，LIVE 还黑着会再进全屏
                raise ResumeBlocked(
                    f"横屏 LIVE 黑屏，要让游戏窗口进全屏，但初星助手没有「辅助功能」权限：{mac_access.HINT}（{mac_access.STALE}，再点「+」加回来打开），开好后点「开始培育」→「继续当前培育」"
                )
            if _automation_denied():
                # 同上，另一种权限：osascript 控制 System Events 要「自动化」权限，拒绝过就一直 -1743（N101 审查）
                raise ResumeBlocked(
                    f"横屏 LIVE 黑屏，要让游戏窗口进全屏，但初星助手没有「自动化」权限：{AUTOMATION_HINT}，开好后点「开始培育」→「继续当前培育」"
                )
        if ok:
            self.fullscreen, self.entered_at, self.black_since = True, time.monotonic(), None
        return ok

    def _exit(self) -> bool:
        pid = _game_pid()
        ok = pid is not None and _click_menu(pid, EXIT)
        logger.warning("LIVE 结束：退出全屏（%s）", "成功" if ok else "失败")
        self.fullscreen, self.black_since = False, None
        self.rotate_fails = 0  # 这一场结束：下一场重新试旋转
        if self.prev_front is not None and int(self.prev_front.processIdentifier()) != pid:
            self.prev_front.activateWithOptions_(0)
        self.prev_front = None
        return ok
