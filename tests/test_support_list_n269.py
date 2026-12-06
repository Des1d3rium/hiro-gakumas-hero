"""N269（12-07 Mac 账号 3）：支援卡列表扫描整张漏卡。s_card-3-0029「夏を満喫するわよ！」插画在右下属性圆标旁边是饱和蓝，
和圆标连成 70 px 的竖条，_icon_rows（只认 12–30 px）丢了这一格；每次滑 2 行、一屏 3 行，中间那行的卡只在一屏完整出现，
前 5 次扫描都没出现。改：同一行别的列有卡时，缺的列按行位置直接认（素材库 ≥ 0.7 才算）。
帧：tests/fixtures/support/list-mac-n269-*.png（Mac PlayCover 720x1280，私有 fixtures）。"""

from pathlib import Path

import pytest

FIX = Path(__file__).with_name("fixtures") / "support"


def _cards(name):
    cv2 = pytest.importorskip("cv2")
    p = FIX / f"list-mac-n269-{name}.png"
    if not p.is_file():
        pytest.skip(f"需要实机截图 {p}")
    from hiro.vision.support_screens import read_support_list

    r = read_support_list(cv2.imread(str(p)))
    assert r is not None
    return [c for c in r["cards"] if not c["partial"]]


def test_tile_with_saturated_art_next_to_icon_is_read():
    cards = _cards("f007")
    got = {(c["row_y"] // 40, c["col"]): c["support_card_id"] for c in cards}
    assert "s_card-3-0029" in got.values()
    assert len(cards) == 9  # 3 行 × 3 列都在
    c = next(c for c in cards if c["support_card_id"] == "s_card-3-0029")
    assert c["col"] == 2 and (c["level"], c["breaks"]) == (1, 0)


def test_end_of_list_empty_slot_not_filled():
    """列表末尾最后一行只有 2 张：第 3 列是空的，不能补出卡来。"""
    cards = _cards("f022-end")
    assert len(cards) == 8
