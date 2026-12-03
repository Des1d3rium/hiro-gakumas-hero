"""N188（12-03 Mac 第 41 张【学園生活】秦谷美鈴 H.I.F 选拔）：这张偶像卡在 H.I.F 里是锁着的（卡上有锁图标，「次へ」灰），
第 1 步一直点灰的「次へ」20 秒后报「第 1 步点次へ：20s 没完成」。改成「次へ」持续灰着就停下、写明是偶像卡锁着。"""

from pathlib import Path

from hiro.loop.errors import ResumeBlocked
from hiro.runtime import opening
from tests.test_opening import frame, rig

import pytest

FIX = Path(__file__).parent / "fixtures" / "opening"


def _img(name):
    import cv2

    p = FIX / name
    if not p.exists():
        pytest.skip(f"需要实机截图 tests/fixtures/opening/{name}")
    return cv2.imread(str(p))


def test_step1_next_disabled_on_real_frames():
    assert opening.step1_next_disabled(_img("step1-locked-hif-hmsz-mac-20261203.jpg")) is True
    assert opening.step1_next_disabled(_img("step1-skin-label-amao-mac-20261201.png")) is False


def test_step1_stops_when_next_stays_disabled(monkeypatch):
    monkeypatch.setattr(opening, "idol_selected", lambda f, skin: True)
    monkeypatch.setattr(opening, "step1_next_disabled", lambda img: True)
    s1 = frame({"Produce.TextStepIndicator1": (1, 1), "Produce.Step1.ButtonNext": (500, 1160)})
    rt, _ = rig(monkeypatch, [s1])
    with pytest.raises(ResumeBlocked, match="锁"):
        opening.step1(rt, "i_card-skin-hmsz-1-000")
    assert rt.raw_device.taps == []  # 灰的「次へ」不点


def test_step1_brief_dim_then_enabled_goes_on(monkeypatch):
    """过渡中「次へ」短暂发灰（不到 STEP1_LOCKED_S）不算锁着，亮了照常点。"""
    monkeypatch.setattr(opening, "idol_selected", lambda f, skin: True)
    state = {"n": 0}

    def disabled(img):
        state["n"] += 1
        return state["n"] <= 2

    monkeypatch.setattr(opening, "step1_next_disabled", disabled)
    s1 = frame({"Produce.TextStepIndicator1": (1, 1), "Produce.Step1.ButtonNext": (500, 1160)})
    rt, _ = rig(monkeypatch, [s1], on_tap=lambda taps: [frame({"Produce.TextStepIndicator2": (1, 1)})])
    opening.step1(rt, "i_card-skin-hski-3-007")
    assert rt.raw_device.taps == [(500, 1160)]
