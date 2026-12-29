"""考试左侧状态栏的红底槽（低下状态 / デバフ）：偶像之路 g5c（11-17）的红心是「消費体力増加」（游戏内说明里的名字）。
以前红底不算状态，交给卡面比对，读成「ダークヒーローの誕生」N ターン 或「消費体力減少」0，引擎因此少算一倍体力消耗；
图库里没有「増加」的图标，字形和「消費体力減少」一样，按底色翻过来。#19 菱形外面背景发亮，曾和「体力回復無効」（×）排反。
实机帧在私有 fixtures。"""

from pathlib import Path

from hiro.vision import status
from hiro.vision.offline import load

import cv2
import numpy as np
import pytest

FIX = Path(__file__).parent / "fixtures" / "tower"


def _read(name):
    p = FIX / name
    if not p.exists():
        pytest.skip(f"需要样例 {p}")
    return status.read_status_column(load(cv2.imread(str(p))))


@pytest.mark.parametrize("n, slot, value", [(14, 3, 2), (18, 3, 1), (19, 3, 3), (23, 2, 2)])
def test_red_heart_is_consumption_add(n, slot, value):
    es = _read(f"status-red-heart-g5c-{n}.jpg")
    e = next(e for e in es if e["slot"] == slot)
    assert e["key"] == "examstaminaconsumptionadd" and e["name"] == "消費体力増加" and e.get("debuff")
    assert e["type"] == "ProduceExamEffectType_ExamStaminaConsumptionAdd"
    assert e["value"] == value
    assert "alternatives" not in e  # 「体力回復無効」已按角标重比分开
    assert not any(x.get("key") == "examstaminaconsumptiondown" for x in es)


def _icon_patch(key: str, bg: tuple[int, int, int]) -> np.ndarray:
    """合成一个槽：底色菱形 + 图库里的白色字形（38px），放在 56×56 槽里。"""
    _meta, templates = status._icon_index()
    if key not in templates:
        pytest.skip("没有考试效果图标")
    patch = np.full((2 * status.SLOT_HALF, 2 * status.SLOT_HALF, 3), 40, np.uint8)
    c = status.SLOT_HALF
    diamond = np.array([[c, 2], [2 * c - 2, c], [c, 2 * c - 2], [2, c]], np.int32)
    cv2.fillConvexPoly(patch, diamond, bg)
    t = templates[key][2]
    n = t.shape[0]
    y0 = x0 = c - n // 2
    a = (t / 255.0)[..., None]
    patch[y0 : y0 + n, x0 : x0 + n] = (patch[y0 : y0 + n, x0 : x0 + n] * (1 - a) + 255 * a).astype(np.uint8)
    return patch


@pytest.mark.parametrize("key", ["examstaminaconsumptiondown", "examstaminarecoverrestriction"])
def test_split_pair_keeps_synthetic_icon(key):
    patch = _icon_patch(key, (80, 80, 230))  # 红底（BGR）
    top = status._split_pair(patch, status.match_status_icon(patch))
    assert top[0][1] == key


def test_split_pair_ignores_other_pairs():
    top = [(0.9, "examreview"), (0.89, "examcardplayaggressive")]
    assert status._split_pair(np.zeros((56, 56, 3), np.uint8), top) is top


def test_icon_index_excludes_non_bar_effects_synthetic(tmp_path, monkeypatch):
    """当场结算（体力回復）和纯牌面提示（うわの空）绝不会常驻状态栏，不进匹配模板池（离线不依赖素材包）。"""
    import json

    index = {
        "examreview": {"type": "ProduceExamEffectType_ExamReview", "name": "好印象"},
        "examstaminarecoverfix": {"type": "ProduceExamEffectType_ExamStaminaRecoverFix", "name": "体力回復"},
        "examlessonchangespecifymorethan": {
            "type": "ProduceExamEffectType_ExamLessonChangeSpecifyMoreThan",
            "name": "うわの空",
        },
    }
    (tmp_path / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    for i, key in enumerate(index):
        rgba = np.zeros((48, 48, 4), np.uint8)
        rgba[10 + i : 30 + i, 10:30, 3] = 255
        cv2.imwrite(str(tmp_path / f"{status.ICON_PREFIX}{key}.png"), rgba)

    monkeypatch.setattr(status.assets, "icon_dir", lambda _: tmp_path)
    status._icon_index.cache_clear()
    try:
        meta, templates = status._icon_index()
        assert "examreview" in templates
        assert "examstaminarecoverfix" not in templates
        assert "examlessonchangespecifymorethan" not in templates
        assert "examstaminarecoverfix" in meta
    finally:
        status._icon_index.cache_clear()


def test_icon_index_excludes_non_bar_effects_in_pack():
    """本地有状态图标素材包时：确认全部 NON_BAR_EFFECT_TYPES 都不在匹配模板池里，真实常驻状态照常保留。"""
    meta, templates = status._icon_index()
    if not templates:
        pytest.skip("没有考试效果图标")
    loaded_types = {meta[k]["type"] for k in templates if isinstance(meta.get(k), dict) and meta[k].get("type")}
    assert not (loaded_types & status.NON_BAR_EFFECT_TYPES)
    assert "examstaminarecoverfix" not in templates
    assert "examlessonchangespecifymorethan" not in templates
    assert "examreview" in templates and "examantidebuff" in templates
