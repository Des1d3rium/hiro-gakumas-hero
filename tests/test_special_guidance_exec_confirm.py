"""N186（12-03 Windows 倉本千奈 H.I.F 选拔第 19 天）：「カスタマイズ実行確認」还在滑入时 OCR 已读到标题，按钮还没进底部区域，
原来就用兜底坐标 (500,1160) 点在框体上；框停稳后没人点「実行する」→「定制只做了 0/1 级；没回到一览」→ 180s 停机。
现在等框停稳（标题 + 底部右侧「実行する」都读到）再点；点完框还在就再点一次。"""

from hiro.produce import special_guidance as sg
from hiro.produce.ops import Run

import numpy as np


def _box(text, x1, y1, x2, y2):
    return (text, 1.0, (x1, y1, x2, y2))


TITLE = _box("カスタマイズ実行確認", 60, 195, 380, 230)
TITLE_SLIDING = _box("カスタマイズ実行確認", 60, 455, 380, 490)  # 滑入中：框还在下半屏
EXEC = _box("実行する", 470, 1140, 575, 1176)
CANCEL = _box("キャンセル", 170, 1140, 310, 1176)
TOAST = _box("アイドル宣言+をカスタマイズしました", 120, 1010, 600, 1040)


def _run(frames):
    """frames(t, taps) → 这一刻的 OCR 结果；时钟由 sleep 推进。"""
    t = [0.0]
    taps = []
    r = Run(
        None,  # type: ignore[arg-type]  只测确认框这一步，不需要 Action
        sg.PAGE,
        lambda: np.zeros((1280, 720, 3), np.uint8),
        lambda x, y: taps.append((x, y)),
        lambda: t[0],
        lambda s: t.__setitem__(0, t[0] + s),
        ocr=lambda img: frames(t[0], taps),
    )
    return r, taps


def test_waits_for_button_before_tapping():
    """前 1 秒框在滑入（只读到标题），之后停稳：点的是读到的「実行する」，不点兜底坐标。"""

    def frames(t, taps):
        if taps:
            return [TOAST]
        return [TITLE_SLIDING] if t < 1.0 else [TITLE, CANCEL, EXEC]

    r, taps = _run(frames)
    assert sg._exec_confirm(r, 0) is True
    assert taps == [(522, 1158)]


def test_retaps_when_confirm_still_up():
    """第一下没落上（框还在）：再点一次，之后框消失。"""

    def frames(t, taps):
        if len(taps) >= 2:
            return [TOAST]
        return [TITLE, CANCEL, EXEC]

    r, taps = _run(frames)
    assert sg._exec_confirm(r, 0) is True
    assert taps == [(522, 1158), (522, 1158)]


def test_no_confirm_returns_false_without_tapping():
    r, taps = _run(lambda t, taps: [])
    assert sg._exec_confirm(r, 0) is False
    assert taps == []


def test_title_only_taps_default_position_once_and_does_not_retap():
    """一直读不到按钮（OCR 漏读）：沿用兜底坐标点一下；之后框还在但按钮仍读不到，不补点（可能第一下已被接受、框正在关，CodeRabbit #335）。"""

    def frames(t, taps):
        return [TITLE]

    r, taps = _run(frames)
    assert sg._exec_confirm(r, 0) is True
    assert taps == [sg.EXEC_CONFIRM_TAP]


def test_no_retap_when_button_disappears_but_title_lingers():
    """第一下之后按钮没了、标题还在（框正在淡出）：不补点。"""

    def frames(t, taps):
        return [TITLE] if taps else [TITLE, CANCEL, EXEC]

    r, taps = _run(frames)
    sg._exec_confirm(r, 0)
    assert taps == [(522, 1158)]


def test_real_frames_sliding_vs_settled():
    """实机帧（Windows 12-03 job 20261203-120351-7fb6）：滑入中只读到标题、读不到底部「実行する」；停稳后两样都读到。"""
    import os
    from pathlib import Path

    from hiro.produce.ops import find_text, ocr_boxes

    import cv2
    import pytest

    root = Path(os.environ.get("HIRO_FIXTURES", Path(__file__).parent / "fixtures")) / "pages"
    sliding, settled = (
        root / "sg-exec-confirm-sliding-win-20261203.jpg",
        root / "sg-exec-confirm-settled-win-20261203.jpg",
    )
    if not (sliding.exists() and settled.exists()):
        pytest.skip("需要实机截图 pages/sg-exec-confirm-*-win-20261203.jpg")

    def read(p):
        return ocr_boxes(cv2.resize(cv2.imread(str(p)), (720, 1280)))

    b = read(sliding)
    assert find_text(b, ("実行確認",)) is not None and find_text(b, ("実行する",), region=sg.BOTTOM_RIGHT) is None
    b = read(settled)
    assert find_text(b, ("実行確認",)) is not None and find_text(b, ("実行する",), region=sg.BOTTOM_RIGHT) is not None


def test_confirm_appearing_late_is_still_handled():
    """第 2 级之后确认框晚到（12-13 Windows 第 88 张 job 20261213-210643-af5c：上一级扣 P 的数字动画还在播，点「実行する」后
    3 s 多框才弹出）：原来等 STEP_TIMEOUT（3 s）没看到就判「没出确认框」退出，框弹出后没人点 → 180 s 停机。现在多等一会儿。"""

    def frames(t, taps):
        if taps:
            return [TOAST]
        return [] if t < 4.0 else [TITLE, CANCEL, EXEC]

    r, taps = _run(frames)
    assert sg._exec_confirm(r, 1) is True
    assert taps == [(522, 1158)]


MENU_EXEC = _box("実行する", 450, 1066, 545, 1100)  # 菜单页自己的「実行する」（y≈1083），不是确认框的
TOAST_SPLIT = [_box("アイドル宣言+をカスタマイズ", 120, 990, 600, 1020), _box("しました", 120, 1030, 240, 1060)]


def test_toast_without_confirm_dialog_counts_as_done():
    """12-08 起本机 14 次定制都没弹确认框，点「実行する」后直接出「〜をカスタマイズしました」：算做成，不点 (500,1160)，也不干等到超时。
    菜单页自己的「実行する」这时可能还读得到，不能当成确认框。"""
    for toast in ([TOAST], TOAST_SPLIT):
        r, taps = _run(lambda t, taps, toast=toast: [] if t < 1.0 else [MENU_EXEC, *toast])
        assert sg._exec_confirm(r, 0) is True
        assert taps == [] and r.clock() < 3.0


def test_toast_read_without_past_tense_counts_after_short_hold(monkeypatch, caplog):
    """提示折行、OCR 漏了「しました」：「〜をカスタマイズ」持续约 2 秒、一直没有确认框，也算做成。
    12-23 实机 デイドリーミング 每级都等满 8 秒才认。"""
    r, taps = _run(lambda t, taps: [_box("アイドル宣言+をカスタマイズ", 120, 990, 600, 1020)])
    kept = []
    monkeypatch.setattr(r, "keep", lambda img, tag: kept.append(tag))
    caplog.set_level("INFO")
    assert sg._exec_confirm(r, 0) is True and taps == []
    assert sg.LOOSE_TOAST_S <= r.clock() < 3.0
    assert kept == ["toast-loose-0"] and "アイドル宣言+をカスタマイズ" in caplog.text  # 留下读数和画面，方便查漏读


def test_loose_toast_hold_restarts_when_text_disappears():
    """只读到「〜をカスタマイズ」断断续续（没有连着 2 秒）：不提前认，之后出了确认框照旧点。"""
    body = _box("アイドル宣言+をカスタマイズします", 120, 1010, 600, 1040)

    def frames(t, taps):
        if taps:
            return [TOAST]
        if t < 3.0:
            return [body] if t % 1.5 < 1.0 else []
        return [TITLE, body, CANCEL, EXEC]

    r, taps = _run(frames)
    assert sg._exec_confirm(r, 0) is True
    assert taps == [(522, 1158)]


def test_confirm_body_mentioning_customize_is_not_a_toast():
    """确认框正文带「をカスタマイズ」：不是完成提示，照旧点「実行する」；第一下没落上还会补点。"""
    body = _box("アイドル宣言+をカスタマイズします", 120, 1010, 600, 1040)

    def frames(t, taps):
        if len(taps) >= 2:
            return [TOAST]
        return [body] if t < 1.0 else [TITLE, body, CANCEL, EXEC]

    r, taps = _run(frames)
    assert sg._exec_confirm(r, 0) is True
    assert taps == [(522, 1158), (522, 1158)]
