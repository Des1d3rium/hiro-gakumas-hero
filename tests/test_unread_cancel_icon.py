"""未读剧情确认框「スキップ確認」：「キャンセル」没被读成干干净净的五个字时也要点得到。

12-21 实机（DMM，授業开场）连续 10 次报「没找到「キャンセル」」停机。当时读到什么没有记录；停机帧（JPEG）离线读得对，
平移 1 像素 SIMD OCR 就把左边的 ✕ 图标一起读成「×キャンセル」——推测是这个原因。认不出时另有按「決定」对称位置点的退路。
"""

from __future__ import annotations

from types import SimpleNamespace as NS

from hiro.runtime import scenes, unread_story
from hiro.vision.ocr import Box, Text

import pytest

HEAD = [
    Text("スキップ確認", Box(60, 920, 245, 955)),
    Text("未読のコミュです", Box(60, 1005, 245, 1035)),
    Text("スキップしますか?", Box(60, 1040, 260, 1070)),
]
OK = Text("決定", Box(496, 1145, 550, 1177))


def _cancel(word: str) -> Text:
    return Text(word, Box(115, 1145, 309, 1179))


def _run(
    monkeypatch, *shots: list[Text], which: str = "cancel", taps: list | None = None
) -> tuple[list[tuple[int, int]], list]:
    """处理一次确认框，返回（点过的位置，另存的帧）。shots 是依次重截到的画面（截完了停在最后一张）；
    handle 只按 which 点一下，不进等人循环。"""
    taps = [] if taps is None else taps
    saved: list = []
    queue = list(shots)
    monkeypatch.setenv("HIRO_UNREAD_STORY", "stop")
    monkeypatch.setattr(scenes, "screen_texts", lambda img: queue.pop(0) if len(queue) > 1 else queue[0])
    monkeypatch.setattr(unread_story, "handle", lambda **kw: kw[which]() or "left")
    monkeypatch.setattr(unread_story, "_save_frame", lambda snap: saved.append(snap()))
    rt = NS(
        session=None,
        screen=NS(shot=lambda: NS(img="帧")),
        device=NS(tap=lambda x, y: taps.append((x, y))),
        sleep=lambda s: None,
    )
    assert scenes.first_run_settings(rt, NS(texts=HEAD)) is True
    return taps, saved


@pytest.mark.parametrize("word", ["キャンセル", "×キャンセル", "✕ キャンセル", "Xキャンセル", "キヤンセル"])
def test_cancel_is_tapped_with_icon_or_one_misread_char(monkeypatch, word):
    assert _run(monkeypatch, [*HEAD, _cancel(word), OK]) == ([(212, 1162)], [])


@pytest.mark.parametrize("extra", [[], [_cancel("×")], [_cancel("×キヤソセル")]])
def test_unreadable_cancel_is_tapped_opposite_to_ok(monkeypatch, caplog, extra):
    with caplog.at_level("WARNING"):
        taps, saved = _run(monkeypatch, [*HEAD, *extra, OK])
    assert taps == [(197, 1161)]  # 「決定」(523, 1161) 的对称位置，落在キャンセル按钮（x 92–346）里
    assert saved == ["帧"] and "スキップ確認" in caplog.text


def test_second_shot_is_read_before_using_the_fallback(monkeypatch):
    """第一帧框还在弹出、第二帧读到了：点真正的按钮，不走退路。"""
    assert _run(monkeypatch, [*HEAD, OK], [*HEAD, _cancel("キャンセル"), OK]) == ([(212, 1162)], [])


CENTER_OK = Text("決定", Box(334, 1145, 388, 1177))  # 只有一个居中按钮的框，中心 x 361


@pytest.mark.parametrize(
    "later",
    [
        [Text("お知らせ", Box(60, 920, 245, 955)), CENTER_OK],  # 变成别的框
        [Text("早送り", Box(500, 1175, 600, 1200)), OK],  # 回到剧情页，「決定」还在淡出
        [],
    ],
)
def test_fallback_never_taps_when_the_screen_changed(monkeypatch, later):
    """重截到的画面已经不是这个确认框：什么都不点、不报错（框自己关了，12-27），主循环下一拍重判。"""
    assert _run(monkeypatch, later) == ([], [])


def test_fallback_never_taps_when_ok_is_not_on_the_right(monkeypatch):
    """框还在、「決定」不在右边按钮的位置：什么都不点，抛错让主循环下一拍重判。"""
    taps: list = []
    with pytest.raises(RuntimeError, match="没找到「キャンセル」"):
        _run(monkeypatch, [*HEAD, CENTER_OK], taps=taps)
    assert taps == []


def test_dialog_still_opening_raises_with_fixed_text(monkeypatch):
    """两个按钮都没出来：抛错等下一拍。异常文字固定（Runtime.absorb 按它数连续次数到 10 次停机）。"""
    with pytest.raises(RuntimeError) as e:
        _run(monkeypatch, HEAD)
    assert str(e.value) == "未读剧情确认框上没找到「キャンセル」"


def test_confirm_taps_ok_only(monkeypatch):
    assert _run(monkeypatch, [*HEAD, _cancel("キャンセル"), OK], which="confirm")[0] == [(523, 1161)]
    with pytest.raises(RuntimeError, match="没找到「決定」"):
        _run(monkeypatch, [*HEAD, _cancel("キャンセル")], which="confirm")
