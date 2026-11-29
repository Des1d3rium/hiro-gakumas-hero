"""初 LEGEND 考试的 6 人名次条：自己那列底色随偶像变（麻央是粉色），按白框认名次（11-28：原来只认青色，分数读成 4.96 亿）。"""

from hiro.vision import tower

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.synthetic


def _strip(me: int, frame=True, cyan=False):
    img = np.full((1280, 720, 3), (60, 90, 120), np.uint8)
    for rank, left, right in tower.layout(me):
        color = (200, 160, 40) if (cyan and rank == me) else ((180, 80, 200) if rank == me else (90, 200, 120))
        img[10:165, left + (tower.ME_FRAME_INSET if rank == me else 0) : right] = color
        if rank == me and frame:
            cv2.rectangle(img, (left + tower.ME_FRAME_INSET, 8), (right, 166), (255, 255, 255), 3)
    return img


@pytest.mark.parametrize("me", [1, 3, 6])
def test_white_frame_finds_my_rank_for_score_reading(me):
    img = _strip(me)
    assert tower.my_rank(img, white_frame=True)[0] == me
    assert tower.my_rank(img)[0] is None  # 判页（is_tower_exam）不用白框：初 LEGEND 不会被判成偶像之路考试


def test_no_frame_no_rank():
    assert tower.my_rank(_strip(3, frame=False), white_frame=True)[0] is None
    assert tower.read_tower_ranking(_strip(3, frame=False)) is None
