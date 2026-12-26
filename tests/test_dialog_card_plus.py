"""选卡弹窗里的卡有没有强化「+」：按「+」的样子认，不按红色像素数认。

以前数红色像素：始まりの笑顔 的粉色嘴（12-25 选拔第 1 天）、粉底的卡面都会读成强化，全部卡面里约三分之一。
真「+」不能漏：压暗、淡入发白、DMM 小窗口放大、图标还在弹跳时都要认得出。
"""

from hiro.vision import assets, card_icon_render
from hiro.vision import cards as mod
from hiro.vision.ocr import Box

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.synthetic  # 全是合成图和仓库自带的卡面，不用截图

CX, TOP, SIZE = 360, 930, 132  # 类别字母框的中心 x / 上边、卡图标边长（720x1280 选卡弹窗实测）
LETTER = Box(CX - 8, TOP, CX + 8, TOP + 14)


def _plus() -> tuple[np.ndarray, np.ndarray]:
    """完整的「+」小图（红黄十字 + 白边）和它的形状，贴到卡面上用。"""
    t = cv2.imdecode(np.fromfile(str(mod.PLUS_TEMPLATE), np.uint8), cv2.IMREAD_UNCHANGED)
    return t[..., :3], t[..., 3] > 0


def _screen(card: np.ndarray, *, plus=False, shift=(0, 0)) -> np.ndarray:
    img = np.full((1280, 720, 3), 255, np.uint8)
    x, y = CX - 65 + shift[0], TOP - 111 + shift[1]
    img[y : y + SIZE, x : x + SIZE] = card
    if plus:
        t, mask = _plus()
        px, py = CX + mod.PLUS_AT[0] + shift[0], TOP + mod.PLUS_AT[1] + shift[1]
        img[py : py + t.shape[0], px : px + t.shape[1]][mask] = t[mask]
    return img


def _flat(bgr) -> np.ndarray:
    return np.full((SIZE, SIZE, 3), bgr, np.uint8)


def _mouth() -> np.ndarray:
    """灰紫底上一张粉色的嘴（始まりの笑顔 的样子）。"""
    card = _flat((190, 160, 165))
    cv2.ellipse(card, (97, 53), (17, 11), 0, 0, 180, (170, 160, 250), -1)
    return card


def _small_window(img):
    return cv2.resize(cv2.resize(img, (547, 972), interpolation=cv2.INTER_AREA), (720, 1280))


BACKS = {
    "白底": _flat((255, 255, 255)),
    "粉底": _flat((200, 190, 250)),
    "大红底": _flat((40, 40, 230)),
    "橙底": _flat((40, 130, 250)),
    "深色底": _flat((60, 50, 45)),
    "粉色的嘴": _mouth(),
}
LOOKS = {
    "原样": lambda im: im,
    "压暗": lambda im: (im * 0.5).astype(np.uint8),
    "淡入发白": lambda im: (im * 0.7 + 255 * 0.3).astype(np.uint8),
    "小窗口": _small_window,
    "压缩": lambda im: cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 50])[1], 1),
}


@pytest.mark.parametrize("look", LOOKS)
@pytest.mark.parametrize("back", BACKS)
def test_plus_is_found_whatever_the_card_looks_like(back, look):
    assert mod.dialog_card_upgraded(LOOKS[look](_screen(BACKS[back], plus=True)), LETTER)[0]


@pytest.mark.parametrize("look", LOOKS)
@pytest.mark.parametrize("back", BACKS)
def test_red_or_pink_art_is_not_a_plus(back, look):
    assert not mod.dialog_card_upgraded(LOOKS[look](_screen(BACKS[back])), LETTER)[0]


def test_plus_touched_by_the_effect_icon():
    """右下的蓝色效果图标会盖住「+」的下面一点点。"""
    img = _screen(BACKS["粉底"], plus=True)
    x, y = CX + mod.PLUS_AT[0] + 14, TOP + mod.PLUS_AT[1] + mod.PLUS_ROWS + 22
    cv2.fillConvexPoly(img, np.array([[x, y - 22], [x + 22, y], [x, y + 22], [x - 22, y]]), (250, 170, 30))
    assert mod.dialog_card_upgraded(img, LETTER)[0]


@pytest.mark.parametrize("shift", [(-4, 0), (4, 0), (0, -4), (0, 4), (3, 3)])
def test_plus_is_found_while_the_icon_still_moves(shift):
    assert mod.dialog_card_upgraded(_screen(BACKS["粉底"], plus=True, shift=shift), LETTER)[0]


def test_box_cut_by_the_image_edge():
    """字母框认在画面边上（误认）：检测框不完整就当没有「+」，不报错。"""
    img = _screen(BACKS["白底"], plus=True)
    for x, y in ((0, 10), (715, 930), (360, 20)):
        assert mod.dialog_card_upgraded(img, Box(x, y, x + 5, y + 14))[0] is False


def test_sampled_card_art_with_and_without_plus():
    """仓库里的卡面每 12 张抽 1 张：没贴「+」的都不算强化，贴了的都算（贴的就是模板那张「+」，真截图上的字形靠离线对比）。"""
    cards, sprites = assets.card_art_dir(), assets.sprites_dir()
    if cards is None or sprites is None:
        pytest.skip("没有卡面素材")
    from hiro.vision.card_icon_render import _from_name, render

    wrong, seen = [], 0
    for png in sorted(cards.glob("*.png"))[::12]:
        rc = _from_name(png.stem)
        if rc is None or rc[1] not in card_icon_render.CATEGORY:
            rc = ("Ssr", "ActiveSkill")  # 偶像固有卡等名字里看不出类别的
        art = cv2.imdecode(np.fromfile(str(png), np.uint8), cv2.IMREAD_COLOR)
        card = render(art, rc[0], rc[1], sprites, out_size=SIZE)
        seen += 1
        for plus in (False, True):
            if mod.dialog_card_upgraded(_screen(card, plus=plus), LETTER)[0] is not plus:
                wrong.append((png.stem, plus))
    assert seen > 180 and not wrong
