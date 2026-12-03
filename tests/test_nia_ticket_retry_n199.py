"""N199（12-03 用户定）：N.I.A 试镜不合格，免费用完也自动用再挑戦チケット（同 H.I.F），绝不花ジュエル。
「再挑戦確認：再挑戦が可能ですが本当に終了しますか」框（程序决定不再挑戦后点了次へ）：不替用户选「プロデュース終了」，停下写明。"""

from pathlib import Path

from hiro.loop.errors import ResumeBlocked

import pytest

FIX = Path(__file__).parent / "fixtures"


def test_nia_click_retry_allows_ticket():
    import inspect

    from hiro.runtime import nia_sample

    src = inspect.getsource(nia_sample)
    assert "free_only=True" not in src


def test_retry_end_confirm_stops_with_reason():
    from hiro.runtime import interrupts
    from hiro.vision.ocr import screen_texts

    import cv2

    p = FIX / "nia" / "retry-end-confirm-mac-20261203.png"
    if not p.exists():
        pytest.skip("需要实机截图")
    img = cv2.imread(str(p))

    from types import SimpleNamespace as NS

    f = NS(has_dialog=True, dialog={"title": "再挑戦確認"}, texts=screen_texts(img))
    with pytest.raises(ResumeBlocked, match="プロデュース終了"):
        interrupts.retry_end_confirm(f, object())


def test_retry_end_confirm_ignores_other_dialogs():
    from types import SimpleNamespace as NS

    from hiro.runtime import interrupts

    f = NS(has_dialog=True, dialog={"title": "確認"}, texts=[])
    assert interrupts.retry_end_confirm(f, object()) is None


def _core(left_text, *, used=0, cap=3, allowed=True):
    from types import SimpleNamespace as NS

    import hiro.produce.hif as hif

    c = hif.HifCore.__new__(hif.HifCore)
    c.retry_allowed = lambda: allowed
    c._retries_so_far = lambda label: used
    c.retry_cap = lambda: cap
    return c, [NS(text=left_text)]


def test_end_produce_blocked_when_retry_left(monkeypatch):
    """N200：画面还有「あと1回」、没到上限、允许再挑戦：不替用户点「プロデュース終了」。"""
    c, texts = _core("あと1回")
    monkeypatch.setattr("hiro.vision.ocr.screen_texts", lambda img: texts)
    why = c._end_produce_blocked("nia-mid1", None)
    assert why and "プロデュース終了" in why


@pytest.mark.parametrize(
    ("text", "used", "allowed"), [("あと0回", 0, True), ("あと1回", 3, True), ("あと1回", 0, False)]
)
def test_end_produce_allowed_when_no_retry(monkeypatch, text, used, allowed):
    c, texts = _core(text, used=used, allowed=allowed)
    monkeypatch.setattr("hiro.vision.ocr.screen_texts", lambda img: texts)
    assert c._end_produce_blocked("nia-mid1", None) is None
