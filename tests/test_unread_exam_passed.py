"""选拔突破后的「第N回突破!」过场不当未读剧情停下（HIRO_UNREAD_STORY=stop）。

这段过场没有台词，点キャンセル后自己走进结算（右上「審査基準」HUD），再播「〜を削除しました」。11-24 只修了暂停后认不出删卡提示、
干等 23 秒，暂停和通知照样弹（11-20 到 12-21 本机至少 7 次，用户 12-21 又碰到）。
离线：本机 155 张未读帧，放过的 6 张都是「選抜試験 第N回」演出；授業、外出、本戦开场和其余剧情照常停。
"""

from __future__ import annotations

from types import SimpleNamespace as NS

from hiro.loop.errors import ResumeBlocked
from hiro.runtime import scenes
from hiro.runtime import unread_story as us
from hiro.vision.ocr import Box, Text

import numpy as np
import pytest

# 底栏的 ▷▷ 图标真实帧上会读成「D」「DD」「C3」
BAR = [("SKIP", 1200), ("ログ", 1200), ("DD", 1200), ("AUTO", 1200), ("C3", 1200), ("早送り", 1200)]
DIALOG = [
    ("スキップ確認", 938),
    ("未読のコミュです", 1020),
    ("スキップしますか?", 1056),
    ("キャンセル", 1162),
    ("決定", 1161),
]
PASSED = [("プロデュースコミュ", 50), ("『H.I.F選抜試験』第2回突破!", 85), *BAR]  # 过场：有底栏、没台词
RESULT = [("H.I.F選抜試験", 60), ("第2回", 110), ("審査基準", 55), ("45/45", 75), ("試験", 600)]  # 结算演出：有 HUD
FADING = [("スキップしますか?", 1056), ("キャンセル", 1100), *BAR]
DELETED = [*RESULT, ("思考の基本と視線の基本を削除しました", 1010)]
STORY = [("プロデュースコミュ", 50), ("第2回『選抜試験』", 85), ("選抜試験の日が近づいてきました", 1000), *BAR]


class Rig:
    def __init__(self, tmp_path, screens):
        self.env = {"HIRO_UNREAD_STORY": "stop", "HIRO_UNREAD_TIMEOUT_S": "60", "HIRO_WAIT_FILE": str(tmp_path / "w")}
        self.screens, self.t, self.calls, self.notes = list(screens), 0.0, [], []
        self.noted_at: float | None = None
        us._allow_until[0] = 0.0

    def sleep(self, s):
        self.t += s

    def texts(self):
        s = self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]
        if isinstance(s, Exception):
            raise s
        return us.Screen(s)

    def notify(self, title, body):
        self.notes.append(title)
        self.noted_at = self.t

    def run(self):
        return us.handle(
            cancel=lambda: self.calls.append("cancel"),
            confirm=lambda: self.calls.append("confirm"),
            texts=self.texts,
            sleep=self.sleep,
            clock=lambda: self.t,
            close=lambda what, why: self.calls.append("close"),
            notifier=self.notify,
            env=self.env,
        )


@pytest.mark.parametrize(
    "screens",
    [
        [RESULT, RESULT, DELETED],  # 12-21 实机：点完キャンセル已经是结算演出
        [DIALOG, PASSED, PASSED, RESULT, DELETED],  # 框淡出、过场还没播完
        [RuntimeError("截图失败"), RESULT, RESULT],
        [[(t.replace("抜", "拔"), y) for t, y in RESULT]] * 2,  # 小窗口下「選抜」会读成「選拔」
        [FADING, PASSED, RESULT, RESULT],  # 确认框淡出一半：「未読」已读不出、残字和底栏都在，只有一帧，不算台词
    ],
)
def test_passed_scene_does_not_pause_or_notify(tmp_path, screens):
    r = Rig(tmp_path, screens)
    assert r.run() == "passed"
    assert r.calls == ["cancel"] and r.notes == [] and r.t <= us.PASSED_CHECK_S
    assert not us.wait_file(r.env).exists()


@pytest.mark.parametrize("before", [[], [DIALOG], [PASSED, PASSED]])
def test_real_story_still_notifies_right_after_its_first_line(tmp_path, before):
    """真剧情照常停下、通知；连续两帧有台词就判定，不等满 PASSED_CHECK_S。"""
    r = Rig(tmp_path, [*before, STORY, STORY, *[DELETED] * 9])
    assert r.run() == "left" and len(r.notes) == 1
    assert r.noted_at is not None and r.noted_at <= (len(before) + 1) * us.INTRO_POLL_S < us.PASSED_CHECK_S


def test_unclear_screen_notifies_after_the_check_window(tmp_path):
    """一直没有台词也没有 HUD（黑屏 / 空场景）：等满时限后照常当剧情停下。"""
    r = Rig(tmp_path, [*[PASSED] * 30, *[DELETED] * 9])
    assert r.run() == "left" and len(r.notes) == 1
    assert r.noted_at is not None and us.PASSED_CHECK_S <= r.noted_at <= us.PASSED_CHECK_S + us.INTRO_POLL_S


def test_stop_request_is_not_swallowed(tmp_path):
    """看过场时来了停机类异常：照样往外抛，不当成截图失败重试。"""
    with pytest.raises(ResumeBlocked):
        Rig(tmp_path, [ResumeBlocked("停")]).run()


def test_unread_confirm_returns_to_the_main_loop_without_pausing(monkeypatch, tmp_path):
    """从确认框处理器走完整条路：只点一下「キャンセル」，不通知、不写等人文件。"""

    def boxes(items):
        return [Text(t, Box(200, y - 10, 300, y + 10)) for t, y in items]

    shots = [boxes(DIALOG), *[boxes(RESULT)] * 9]
    taps: list = []
    monkeypatch.setenv("HIRO_UNREAD_STORY", "stop")
    monkeypatch.setenv("HIRO_WAIT_FILE", str(tmp_path / "w"))
    monkeypatch.setattr(us, "_allow_until", [0.0])
    monkeypatch.setattr(us, "notify", lambda *a: pytest.fail("不该通知"))
    monkeypatch.setattr(us, "_show_game", lambda *a: pytest.fail("不该进等人"))
    monkeypatch.setattr(scenes, "screen_texts", lambda img: shots.pop(0) if len(shots) > 1 else shots[0])
    monkeypatch.setattr("hiro.vision.ocr.screen_texts", scenes.screen_texts)
    rt = NS(
        session=None,
        screen=NS(shot=lambda: NS(img=np.zeros((1280, 720, 3), np.uint8))),
        device=NS(tap=lambda x, y: taps.append((x, y))),
        sleep=lambda s: None,
    )
    assert scenes.first_run_settings(rt, NS(texts=boxes(DIALOG))) is True
    assert taps == [(250, 1162)] and not (tmp_path / "w").exists()


def test_one_hud_frame_is_not_enough(tmp_path):
    """单帧读到「審査基準」不算（OCR 漏读底栏 / 残影），接着是台词就按剧情停。"""
    r = Rig(tmp_path, [RESULT, STORY, STORY, *[DELETED] * 9])
    assert r.run() == "left" and len(r.notes) == 1


def test_hud_over_a_story_line_still_counts_as_story(tmp_path):
    """11-24 おでかけ：剧情里花 50P，HUD 盖出来、底栏收起，台词框还在 = 还在剧情里，照常停下。"""
    paid = [
        ("おでかけ", 60),
        ("審査基準", 55),
        ("427", 125),
        ("-50", 700),
        ("麻央", 928),
        ("うっ……た、たしかに……", 972),
    ]
    r = Rig(tmp_path, [paid, paid, STORY, STORY, *[DELETED] * 9])
    assert r.run() == "left" and len(r.notes) == 1


@pytest.mark.parametrize("tab", [["授業"], ["おでかけ"], ["H.I.F本戦", "ラウンド1"]])
def test_other_scenes_still_stop(tmp_path, tab):
    """只放过选拔后的删卡：授業 / 外出这类凑数剧情、本戦开场，就算台词框没读到也照常停（用户 12-21）。"""
    screen = [*((t, 60) for t in tab), ("審査基準", 55), ("45/45", 75)]
    r = Rig(tmp_path, [*[screen] * 30, *[DELETED] * 9])
    assert r.run() == "left" and len(r.notes) == 1


def test_ocr_noise_in_the_result_scene_is_not_a_line(tmp_path):
    """结算演出的背景（桌椅）会读出一两个乱字（离线实读「美」「ff4」「dyB」）。"""
    for noise in ("美", "ff4", "dyB"):
        assert Rig(tmp_path, [[*RESULT, (noise, 1000)]]).run() == "passed"


def test_word_in_dialogue_or_with_story_bar_is_not_the_hud(tmp_path):
    line = [("審査基準について説明します", 1000), *BAR]
    assert not us.has_hud(us.Screen(line)) and not us.has_hud(us.Screen([("審査基準", 55), *BAR]))
    assert not us.has_hud(us.Screen([("審査基準について", 1000)])) and us.has_hud(us.Screen(RESULT))
