"""12-08 Mac 偶像之路：考试最后一回合弹「通信エラー / 別の端末でログイン…」，考试循环原来要等 180 s 才交回主循环。"""

from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "exam"


@pytest.mark.fixtures
def test_comm_error_dialog_on_real_exam_frames():
    from hiro.exec import exam

    import cv2

    kicked = cv2.imread(str(FIX / "tower-comm-kicked-mac-20261208.jpg"))
    normal = cv2.imread(str(FIX / "tower-exam-last-turn-mac-20261208.jpg"))
    assert kicked is not None and normal is not None
    assert exam._comm_error_dialog(kicked)
    assert not exam._comm_error_dialog(normal)


def test_handle_dialogs_hands_back_on_comm_error(monkeypatch):
    from hiro.exec import exam
    from hiro.loop.errors import HandBack

    monkeypatch.setattr(exam, "_comm_error_dialog", lambda img: True)
    monkeypatch.setattr(exam, "_deck_list_open", lambda img: pytest.fail("通信エラー 时不该再往下判"))
    with pytest.raises(HandBack) as e:
        exam._handle_dialogs(object())
    assert e.value.kind == "comm_error"


def test_comm_error_dialog_skips_ocr_without_dialog_header(monkeypatch):
    from hiro.exec import exam
    from hiro.vision import pages

    import numpy as np

    seen = []
    monkeypatch.setattr(pages, "dialog_header", lambda img: seen.append(img.shape))
    monkeypatch.setattr(pages, "read_dialog", lambda img: pytest.fail("没有弹窗标题条时不该读字"))
    assert not exam._comm_error_dialog(np.zeros((1280, 720, 3), np.uint8))
    assert seen == [(1280, 720, 3)]  # 截图照常走像素判
    assert not exam._comm_error_dialog("img")  # 不是截图（测试替身）：不判
