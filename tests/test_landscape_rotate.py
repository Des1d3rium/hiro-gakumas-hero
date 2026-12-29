"""LIVE 横屏黑屏改用旋转窗口（PlayCover「可调整大小 + 自由比例」）：转、还原、重试、退回切全屏，
以及旋转时不按全屏补点击偏移（12-23 实机：守卫把横向窗口当成全屏，跳过图标被点高 29px，两场 LIVE 都没跳过）。"""

import plistlib

from hiro.loop import landscape
from hiro.runtime import scenes

import numpy as np
import pytest

BLACK = np.zeros((1280, 720, 3), np.uint8)
LIVE = np.full((720, 1280, 3), 120, np.uint8)
PORTRAIT = np.full((1280, 720, 3), 120, np.uint8)
AREA = (0, 25, 1920, 1055)


class Win:
    """假窗口：记录 set 的 frame，window_state 读回。"""

    def __init__(self, frame=(1479, 80, 428, 789), fullscreen=False):
        self.frame, self.fullscreen, self.sets = frame, fullscreen, []
        self.fail = 0  # 接下来这么多次 set 失败

    def state(self, pid):
        return self.frame, self.fullscreen

    def set(self, pid, frame, *, size_first):
        self.sets.append((frame, size_first))
        if self.fail:
            self.fail -= 1
            return False
        self.frame = frame
        return True


@pytest.fixture
def env(monkeypatch):
    now = [0.0]
    win = Win()
    calls = []
    monkeypatch.setattr(landscape.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(landscape.time, "sleep", lambda s: None)
    monkeypatch.setattr(landscape, "rotate_available", lambda: True)
    monkeypatch.setattr(landscape, "_game_pid", lambda: 123)
    monkeypatch.setattr(landscape, "_front_app", lambda: None)
    monkeypatch.setattr(landscape, "_visible_area", lambda: AREA)
    monkeypatch.setattr(landscape, "window_state", win.state)
    monkeypatch.setattr(landscape, "_set_frame", win.set)
    monkeypatch.setattr(landscape, "_click_menu", lambda pid, items: calls.append(items[0]) or True)
    return now, win, calls


def feed(g, now, img, seconds, step=1.0):
    for _ in range(int(seconds / step)):
        g.tick(img)
        now[0] += step


def test_rotated_frame_swaps_content_area():
    assert landscape.rotated_frame((1479, 80, 428, 789), AREA) == (1159, 80, 761, 456)  # 12-23 实机同一组数
    x, y, w, h = landscape.rotated_frame((0, 25, 600, 2000), AREA)
    assert (w, h) == (1920, int(600 * 1920 / 1972) + 28) and (x, y) == (0, 25)  # 放不下等比缩小
    x, y, w, h = landscape.rotated_frame((0, 25, 1200, 700), AREA)
    assert y + h <= AREA[1] + AREA[3]  # 按高度缩小时标题栏不缩，先扣掉再算比例


def test_rotate_available_reads_playcover_settings(tmp_path, monkeypatch):
    path = tmp_path / "s.plist"
    monkeypatch.setattr(landscape, "PLAYCOVER_SETTINGS", path)
    path.write_bytes(plistlib.dumps({"resolution": 6, "resizableAspectRatioType": 0}))
    monkeypatch.delenv("HIRO_LIVE_ROTATE", raising=False)
    assert landscape.rotate_available() is False  # 开关默认关
    monkeypatch.setenv("HIRO_LIVE_ROTATE", "1")
    assert landscape.rotate_available() is True
    path.write_bytes(plistlib.dumps({"resolution": 6, "resizableAspectRatioType": 1}))
    assert landscape.rotate_available() is False  # 固定长宽比：改不成横向
    path.write_bytes(b'<?xml version="1.0"?><plist><dict><key>resolution</key>')
    assert landscape.rotate_available() is False  # 设置文件读坏了：照旧切全屏
    path.unlink()
    assert landscape.rotate_available() is False  # 没有设置文件


def test_rotate_then_restore_after_live(env):
    now, win, calls = env
    g = landscape.LandscapeGuard()
    feed(g, now, BLACK, 6)
    assert g.rotated and not g.fullscreen and win.frame == (1159, 80, 761, 456) and win.sets[-1][1] is False
    feed(g, now, LIVE, 120)
    assert g.rotated and g.in_live(LIVE)
    feed(g, now, np.zeros((720, 1280, 3), np.uint8), 9)  # LIVE 结束：横向窗口又黑
    assert not g.rotated and win.frame == (1479, 80, 428, 789) and win.sets[-1][1] is True  # 还原先改尺寸
    assert calls == []  # 全程没点全屏菜单


def test_rotated_live_tap_not_offset(env):
    """旋转后看到横向画面：fullscreen 保持 False，scenes 不补全屏偏移。"""
    now, _, _ = env
    g = landscape.LandscapeGuard()
    feed(g, now, BLACK, 6)
    feed(g, now, LIVE, 3)

    class Rt:
        landscape = g

    assert scenes._fullscreen_dy(Rt()) == 0


def test_landscape_window_left_by_earlier_process_is_rotation(env):
    """上一段进程转过的横向窗口（不在全屏里）：当成旋转，不当全屏（不补偏移），黑了就还原。"""
    now, win, calls = env
    win.frame = (1159, 80, 761, 456)
    g = landscape.LandscapeGuard()
    feed(g, now, LIVE, 2)
    assert g.rotated and not g.fullscreen
    feed(g, now, np.zeros((720, 1280, 3), np.uint8), 9)
    assert not g.rotated and win.frame == (1159, 80, 428, 789) and calls == []  # 没记录原位置：左上角不动、宽高对调回去


def test_real_fullscreen_window_is_still_fullscreen(env):
    now, win, _ = env
    win.fullscreen = True
    g = landscape.LandscapeGuard()
    feed(g, now, LIVE, 2)
    assert g.fullscreen and not g.rotated


def test_rotation_without_picture_retries_then_falls_back_to_fullscreen(env):
    now, _, calls = env
    g = landscape.LandscapeGuard()
    feed(g, now, BLACK, 6)
    assert g.rotated
    feed(g, now, BLACK, 9)  # 转了还黑：还原，第 1 次
    assert not g.rotated and g.rotate_fails == 1 and calls == []
    feed(g, now, BLACK, 6)
    assert g.rotated
    feed(g, now, BLACK, 9)  # 第 2 次
    assert not g.rotated and g.rotate_fails == 2
    feed(g, now, BLACK, 21)  # 这一场改回切全屏（BLACK_S）
    assert calls == [landscape.ENTER[0]] and g.fullscreen


def test_portrait_picture_after_rotation_restores(env):
    """长加载黑屏被当成 LIVE 转了：之后一直是竖屏画面就还原。"""
    now, win, _ = env
    g = landscape.LandscapeGuard()
    feed(g, now, BLACK, 6)
    feed(g, now, PORTRAIT, 11)
    assert not g.rotated and win.frame == (1479, 80, 428, 789)


def test_fullscreen_window_is_not_resized(env):
    """窗口已经在全屏里：不改尺寸，走原来的全屏菜单。"""
    now, win, calls = env
    win.fullscreen = True
    g = landscape.LandscapeGuard()
    feed(g, now, BLACK, 6)
    assert win.sets == [] and calls  # 转不了就直接切全屏（菜单）


def test_restore_failure_keeps_saved_frame(env):
    """还原失败：留着旋转状态和原窗口框，下次接着还原，不重新转、不把横向尺寸当原窗口。"""
    now, win, _ = env
    g = landscape.LandscapeGuard()
    feed(g, now, BLACK, 6)
    feed(g, now, LIVE, 30)
    win.fail = 1
    feed(g, now, np.zeros((720, 1280, 3), np.uint8), 9)
    assert g.rotated and g.saved_frame == (1479, 80, 428, 789) and win.frame == (1159, 80, 761, 456)
    feed(g, now, np.zeros((720, 1280, 3), np.uint8), 9)
    assert not g.rotated and win.frame == (1479, 80, 428, 789)


def test_restore_unconfirmed_still_skips_stale_frame(env, monkeypatch):
    """改了窗口但尺寸没等到位：仍返回 True（调用方重截），待还原状态保留。"""
    now, _win, _ = env
    monkeypatch.setattr(landscape.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    g = landscape.LandscapeGuard()
    feed(g, now, BLACK, 6)
    feed(g, now, LIVE, 30)
    monkeypatch.setattr(landscape, "window_state", lambda pid: ((1159, 80, 761, 456), False))  # 尺寸一直没变
    assert g._rotate_exit("LIVE 结束") is True
    assert g.rotated and g.saved_frame == (1479, 80, 428, 789)


def test_leftover_black_landscape_window_turns_back_without_rotating(env):
    """上一段进程留下横向窗口、LIVE 已结束（黑的）：转回竖向，不进旋转状态，之后竖屏画面不会被转回横向。"""
    now, win, _ = env
    win.frame = (1159, 80, 761, 456)
    g = landscape.LandscapeGuard()
    feed(g, now, np.zeros((720, 1280, 3), np.uint8), 6)
    assert not g.rotated and win.frame == (1159, 80, 428, 789)
    feed(g, now, PORTRAIT, 15)
    assert not g.rotated and win.frame == (1159, 80, 428, 789) and len(win.sets) == 1


def test_adopted_window_restore_retry_keeps_target(env, monkeypatch):
    """接管的横向窗口第一次还原没确认到位：重试用同一个竖向目标，不按已经转回竖向的窗口重算成横向。"""
    now, win, _ = env
    win.frame = (1159, 80, 761, 456)
    g = landscape.LandscapeGuard()
    feed(g, now, LIVE, 2)
    assert g.rotated and g.saved_frame is None
    waits = iter([False, True])
    monkeypatch.setattr(landscape.LandscapeGuard, "_wait_size", staticmethod(lambda pid, target: next(waits)))
    feed(g, now, np.zeros((720, 1280, 3), np.uint8), 9)
    assert g.rotated and g.saved_frame == (1159, 80, 428, 789) and win.frame == (1159, 80, 428, 789)
    feed(g, now, np.zeros((720, 1280, 3), np.uint8), 9)
    assert not g.rotated and win.frame == (1159, 80, 428, 789)


def test_rotate_fails_survive_portrait_frames_until_live_ends(env):
    """还原后的竖屏画面不清零失败次数（不然同一场反复转、到不了切全屏）；退出全屏（这一场结束）才清零。"""
    now, _, _ = env
    g = landscape.LandscapeGuard()
    feed(g, now, BLACK, 6)
    feed(g, now, PORTRAIT, 11)
    assert not g.rotated and g.rotate_fails == 1
    feed(g, now, PORTRAIT, 3)
    assert g.rotate_fails == 1
    g.fullscreen = True
    g._exit()
    assert g.rotate_fails == 0
