"""考试手牌的强化次数：卡名居中排版，末尾的「+」被下一张卡盖住时按左端位置反推（用合成的卡名栏，截图不进仓库）。"""

from types import SimpleNamespace

from hiro.vision import hif

import numpy as np
import pytest

ADV, PLUS = 19.45, 12.6  # 一个全角字 / 一个「+」的字距（720 宽）
W, H, MID = 190, 30, 95


def _bar(chars: int, plus: int, *, plus_like_last=False, cut: int | None = None):
    """卡名栏：全角字画成方块，「+」画成十字；整串居中。plus_like_last：最后一个字长得像「+」（キ / 手 / 芋）。"""
    img = np.full((H, W, 3), 240, np.uint8)
    x0 = MID - (chars * ADV + plus * PLUS) / 2

    def cross(cx, r, t):
        cy = H // 2
        img[cy - t : cy + t, int(cx - r) : int(cx + r)] = 30
        img[cy - r : cy + r, int(cx - t) : int(cx + t)] = 30

    for i in range(chars):
        x = x0 + i * ADV
        if plus_like_last and i == chars - 1:
            cross(x + ADV / 2, 8, 1)
        else:
            img[6:24, round(x + 1) : round(x + ADV - 1)] = 30
    for i in range(plus):
        cross(x0 + chars * ADV + (i + 0.5) * PLUS, 5, 1)
    return img if cut is None else img[:, :cut]


@pytest.mark.parametrize("name", ["頂点へ", "精一杯", "巻き返し", "笑顔の基本", "魅せ方の基本", "きらきら紙吹雪"])
@pytest.mark.parametrize("plus", [0, 1, 2])
def test_covered_plus_from_left_end(name, plus):
    n = len(name)
    cut = int(MID + (n * ADV - plus * PLUS) / 2) + 1  # 第一个「+」就被盖住，只露出卡名本身
    assert hif.hand_plus(_bar(n, plus, cut=cut), name, center_x=MID, covered=True) == plus


def test_second_plus_covered_is_not_read_as_one():
    n, cut = 6, int(MID + (6 * ADV + 0 * PLUS) / 2)  # 露出第一个「+」，第二个被盖住
    assert hif.hand_plus(_bar(n, 2, cut=cut), "えいえいおー", center_x=MID, covered=True) == 2


@pytest.mark.parametrize(("name", "plus"), [("キラメキ", 0), ("盛り上げ上手", 1), ("ほかほか焼き芋", 1)])
def test_last_character_shaped_like_plus_is_not_counted(name, plus):
    assert hif.hand_plus(_bar(len(name), plus, plus_like_last=True), name, center_x=MID, covered=False) == plus


@pytest.mark.parametrize(("text", "name", "fits"), [
    ("バートの合図", "ハートの合図", True),  # OCR 错一个字
    ("きらき", "きらきら紙吹雪", True),  # 右边被盖住
    ("盛り上げ上手+", "頂点へ", False), ("", "頂点へ", False),
])  # fmt: skip
def test_name_text_must_fit_before_layout_is_used(text, name, fits):
    """卡面没把握时，卡名栏读出的字对不上这张卡：字数不可信，不能按它反推「+」。"""
    assert hif._name_fits(text, name) is fits


@pytest.mark.parametrize(("text", "plus"), [("盛り上げ上手", 0), ("頂点へへ", 3)])
def test_read_card_skips_layout_when_name_does_not_fit(monkeypatch, text, plus):
    """画面上 6 个字、没有「+」，卡面没把握地认成 4 个字的卡：字对不上就数露出来的（0），不按 4 个字反推出 3 个。"""
    card = SimpleNamespace(_id="p_card-x", name="頂点へへ", category="")
    monkeypatch.setattr(hif, "_match_shifted", lambda *a: [("k", 0.5)])
    monkeypatch.setattr(hif, "_art_card", lambda top: ("k", 0.5, 3, card))
    monkeypatch.setattr(hif, "_card_from_name", lambda *a: (None, False))
    monkeypatch.setattr(hif, "ocr", lambda *a: [(text, 1.0)])
    monkeypatch.setattr(hif, "_name_crop", lambda *a: _bar(6, 0))
    monkeypatch.setattr(hif, "card_version", lambda *a: card)
    monkeypatch.setattr(hif, "card_summary", lambda c: {})
    monkeypatch.setattr(hif, "_available", lambda *a: True)
    letter = SimpleNamespace(center=SimpleNamespace(x=300), top_left=SimpleNamespace(y=1000), x1=290, w=20)
    assert hif._read_card(np.zeros((1280, 720, 3), np.uint8), 0, letter)["plus"] == plus


@pytest.mark.parametrize("name", ["トキメキ", "200%スマイル", "ブランディングの基本", None])
def test_layout_not_usable_keeps_old_reading(name):
    """首字留白大、带半角字、名字长到会缩字：左端说明不了什么，照旧（盖住的 = 未知）。"""
    n = len(name) if name else 4
    bar = _bar(min(n, 8), 1)
    assert hif.plus_by_layout(bar, name, center_x=MID) is None
    assert hif.hand_plus(bar[:, : MID + 20], name, center_x=MID, covered=True) is None
