"""考试移动框：第一次读空、重读时框已自动关掉，_handle_dialogs 还拿旧画面匹配移动框模板，判成「认不出」停机
（12-26 审查 matto49/hiro-gakumas-hero#672 合并时查出）。"""

from types import SimpleNamespace as NS

import pytest

pytest.importorskip("cv2")
pytest.importorskip("hiro.brain.battle")

import hiro.exec.exam as ex  # noqa: E402


@pytest.fixture
def screen(monkeypatch):
    """old = 判过的那帧（移动框模板在），new = 现在的画面。"""
    s = {"now": "new", "pages": []}
    monkeypatch.setattr(ex, "device", NS(screenshot=lambda: s["now"]))
    for name in ("_comm_error_dialog", "_forced_title_dialog", "_deck_list_open"):
        monkeypatch.setattr(ex, name, lambda img: False)
    monkeypatch.setattr(ex, "_close_skill_detail", lambda img, effects=False: False)
    monkeypatch.setattr(ex, "_exam_dialogs", lambda img, **k: False)
    monkeypatch.setattr(ex, "sleep", lambda t: None)
    monkeypatch.setattr(ex, "_card_move_page", lambda img: s["pages"].append(img) or False)
    move = "InProduce.IconTitleSkillCardMove"
    monkeypatch.setattr(ex, "tpl", lambda name: NS(exists=lambda img: name == move and img in ("old", "still")))
    return s


def test_dialog_already_closed_is_not_a_stop(screen, monkeypatch):
    monkeypatch.setitem(ex._RUN, "move_src", {"dest": "hand", "count": 2})
    assert ex._handle_dialogs("old") is True  # 处理了：调用方重新截图，不接着用旧画面
    assert screen["pages"] == ["old", "new"]
    assert ex._RUN["move_src"] is None  # 下一个移动框不沿用这次的目的地


def test_dialog_still_open_but_unreadable_stops(screen):
    screen["now"] = "still"
    with pytest.raises(ex.ResumeBlocked, match="不盲选"):
        ex._handle_dialogs("old")
