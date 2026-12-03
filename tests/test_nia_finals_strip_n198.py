"""N198（12-03 Mac 第 45 张【カワイイ♡はじめました】藤田ことね N.I.A MASTER）：N.I.A 考试顶部的 6 人名次条也有橙色 1st / 2nd / 3rd
徽章，is_finals_strip（H.I.F 本战 3 人条）判成 True，read_ranking 走本战读法：自己分数读成 34 → 43,830 卡死（实际 400 / 1,189）。
6 人条右边（4th–6th）有 NPC 卡的黄绿底，本战 3 人条那里没有卡：有黄绿底就不是本战条。"""

from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"


def _img(rel):
    import cv2

    p = FIX / rel
    if not p.exists():
        pytest.skip(f"需要实机截图 tests/fixtures/{rel}")
    return cv2.imread(str(p))


@pytest.mark.parametrize(("rel", "rank", "score"), [
    ("nia/exam-rank3-divider-after-2nd-finals-badge-mac-20261203.jpg", 3, 400),
    ("nia/exam-rank3-score111-finals-badge-mac-20261203.jpg", 3, 111),
])  # fmt: skip
def test_nia_six_strip_is_not_finals(rel, rank, score):
    from hiro.vision import hif

    img = _img(rel)
    assert not hif.is_finals_strip(img)
    r = hif.read_ranking(img)
    assert r["my_rank_index"] == rank and r["my_score"] == score


@pytest.mark.parametrize("rel", [
    "finals/exam-r1-t8.jpg", "finals/exam-r2-t12.jpg", "finals/exam-r2seg-00143.jpg", "finals/hud-score-main9-00198.jpg",
    "finals/score-overhang-gkms4-196.jpg", "finals/badge-6digit-main8-00155.jpg",
])  # fmt: skip
def test_finals_frames_still_finals(rel):
    from hiro.vision import hif

    assert hif.is_finals_strip(_img(rel))
