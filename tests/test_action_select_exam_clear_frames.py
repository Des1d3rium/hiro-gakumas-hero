"""N201（12-03 Windows 第 23 张，褪色 篠澤広 初 PRO）：中间考试第 1 后的「試験クリア · 1位」演出 / 支援效果弹出被判成选行动页。
实机帧在私有 fixtures（tests/fixtures/action_select/n201-*）：画面上一个行动按钮都认不出、关键读数有缺，
满足 hif.on_action_select「回主循环重判」的条件；真的选行动页（class-no-cost-win6-011）有按钮，不满足。"""

from pathlib import Path

import hiro  # noqa: F401
from hiro.produce.hif import _missing_key_fields

import cv2
import pytest

pytestmark = pytest.mark.fixtures

FIX = Path(__file__).with_name("fixtures") / "action_select"


def _read(name: str):
    from hiro.vision.action_buttons import available_actions
    from hiro.vision.extract import extract
    from hiro.vision.observe import observation

    img = cv2.imread(str(FIX / name))
    assert img is not None, name
    raw, _ = extract("ACTION_SELECT", img)
    return available_actions(img), observation(1, 0.0, "ACTION_SELECT", raw, screenshot=name)


@pytest.mark.parametrize("name", ["n201-exam-clear-effects-win-c23.jpg", "n201-exam-clear-rank1-win-c23.jpg"])
def test_exam_clear_frames_have_no_buttons_and_miss_key_fields(name):
    buttons, obs = _read(name)
    assert buttons == []
    assert _missing_key_fields(obs)


def test_real_action_select_has_buttons():
    buttons, _obs = _read("class-no-cost-win6-011.jpg")
    assert buttons  # 有按钮：不走「回主循环重判」，决策 Wait 照旧停
