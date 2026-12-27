"""12-23 秦谷美铃 H.I.F 本战轮间续跑（job 20261223-234458-2c36）：取消残留的「交換確認」后商品还选中着，说明框盖住货架上方的提示行
「Pポイントで利用するものを選んでください」，连续 4 帧判成没读到货架。体力没满，先去回体力才碰巧消掉选中；体力满时会一件不买直接结束轮间。
选中时货架本身没被挡：「交換する」亮着就算完整。"""

from types import SimpleNamespace as NS

from hiro.brain import deciders
from hiro.contracts import ActionKind
from hiro.vision import shop as vision

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.synthetic

HINT = ("Pポイントで利用するものを選んでください", (100, 280, 620, 305))
END = ("終了", (630, 1070, 700, 1100))


def _img(button_sv, cell_sat=150):
    hsv = np.zeros((1280, 720, 3), np.uint8)
    hsv[...] = (12, 60, 120)
    for y in vision.INTERVAL_ROWS:
        for x in vision.INTERVAL_COLS:
            hsv[y : y + vision.CELL, x : x + vision.CELL] = (100, cell_sat, 200)
    hsv[1050:1120, 250:470] = (12, *button_sv)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


# 实机读数：选中 S180 / V252；没选中 S137 / V186；获得动画 S55 / V236；确认框盖着时压暗
@pytest.mark.parametrize(
    "button, texts, cell_sat, complete",
    [
        ((180, 252), [END], 150, True),  # 选中着，提示行被说明框盖住
        ((137, 186), [HINT, END], 150, True),  # 平常
        ((137, 186), [END], 150, False),  # 没选中又没有提示行：别的东西盖着
        ((55, 236), [END], 150, False),  # 获得动画
        ((180, 252), [], 150, False),  # 「終了」没出来
        ((180, 252), [END], 30, False),  # 淡入半透明
    ],
)
def test_selected_item_does_not_hide_shelf(monkeypatch, button, texts, cell_sat, complete):
    x0, y0, *_ = vision.INTERVAL_REGION
    monkeypatch.setattr(vision, "INTERVAL_REGION", (x0, min(y0, 250), 720, 1140))
    monkeypatch.setattr(
        vision, "ocr_boxes", lambda img, **k: [(t, 1.0, (a, b - 250, c, d - 250)) for t, (a, b, c, d) in texts]
    )
    monkeypatch.setattr(vision, "_card", lambda *a: {"card_id": "c", "name": "n", "upgrade": 0})
    monkeypatch.setattr(vision, "_drink", lambda *a: {"drink_id": None, "name": None, "confidence": 0.0})
    monkeypatch.setattr(vision, "_cell_price", lambda *a, **k: [50])
    monkeypatch.setattr(vision, "_vote_price", lambda *a, **k: 50)
    monkeypatch.setattr(vision, "_purchased_mark", lambda *a: False)
    assert vision.read_interval_shelf(_img(button, cell_sat))["complete"] is complete


def test_unread_shelf_with_full_stamina_ends_interval():
    """为什么要紧：货架没读到、体力又是满的，决策直接结束轮间（现有行为，这里只记下来）。"""
    cls = next(c for c in vars(deciders).values() if isinstance(c, type) and hasattr(c, "_interval_without_shelf"))
    state = NS(page_fields={"stamina": 35, "max_stamina": 35, "produce_point": 505}, produce={})
    assert cls.__new__(cls)._interval_without_shelf(state).action.kind is ActionKind.INTERVAL_END
