"""N158（12-02 Mac 探索第 30 张【一番星】十王星南）：写回忆编成第 1 格换成 men-3_058（アイドルになります）后核对，大图标右上角
压着「4」角标，图标比对最像的就是 men-3_058，但分数 31.6 / 分差 8.5 不够「认出」线，报「改完认成 men-3_058，不是 men-3_058」停机。
图标认不准、最像的正好是目标卡时，读这一格上方印的卡名跟主数据对一下，对上就算写对；卡名对不上照旧停。"""

from pathlib import Path

from hiro.produce import formation_writer as fw

import cv2
import pytest

FIX = Path(__file__).parent / "fixtures" / "formation" / "memory-verify-badge-mac-20261202.jpg"


def _img():
    if not FIX.exists():
        pytest.skip(f"需要实机截图 {FIX}")
    return cv2.imread(str(FIX))


@pytest.mark.master  # 卡名要跟主数据对：没有主数据库时跳过（不是失败）
def test_title_confirms_badge_covered_icon():
    """实机帧真跑 OCR：第 1 格上方「アイドルにな / ります+」对上 men-3_058；别的卡键对不上。"""
    img = _img()
    assert fw.slot_title_matches(img, 0, "men-3_058")
    assert not fw.slot_title_matches(img, 0, "act-3_065")
    assert fw.slot_title_matches(img, 2, "men-3_006")  # 「国民的アイド / ル+」


@pytest.mark.master  # 卡名要跟主数据对：没有主数据库时跳过（不是失败）
def test_verify_accepts_unsure_icon_when_title_matches():
    img = _img()
    reads = [{"slot": 0, "card": "men-3_058", "known": False, "score": 31.58, "margin": 8.53}]
    assert fw.verify_slot(img, reads, 0, "men-3_058") is None


def test_verify_still_rejects_other_card_or_wrong_title():
    img = _img()
    assert "认成 men-3_005" in fw.verify_slot(img, [{"card": "men-3_005", "known": True}], 0, "men-3_058")
    why = fw.verify_slot(img, [{"card": "act-3_065", "known": False}], 0, "act-3_065")  # 图上其实是 men-3_058
    assert why is not None and "认不准" in why
