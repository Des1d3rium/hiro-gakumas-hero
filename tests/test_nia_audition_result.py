"""N176 / N175（12-03 Mac 探索第 36 张 N.I.A PRO 倉本千奈）：最终试镜不合格页（「不合格」+ 1st 篠澤広 61,324 / 2nd 倉本千奈 43,424
+「本日あと1回無料 再挑戦」/「次へ」）。N.I.A 用 HifCore 的 _retry_if_failed，只认 H.I.F 版式的结算页（is_hif_result），这页认不出、
等 10 s 直接走：结算分没进 trace（报告写成考试最后一步的 19,058），再挑戦那一步也没走到。
认不出 H.I.F 版式时按初的名次页（hajime.exam_rank）读：记 HIF_EXAM_RESULT（my_score / rank / passed）。
免费再挑戦：用户 12-03 定为有就用（HIRO_NIA_RETRY=0 关）。实机帧真跑 OCR。"""

from pathlib import Path
from types import SimpleNamespace as NS

import hiro.produce.hif as hifmod
from hiro.runtime import nia_sample

import cv2
import pytest

FIX = Path(__file__).parent / "fixtures" / "nia" / "audition-fail-mac-20261203.jpg"


def _core(monkeypatch):
    if not FIX.exists():
        pytest.skip(f"需要实机截图 {FIX.name}")
    img = cv2.imread(str(FIX))
    monkeypatch.setattr(hifmod, "device", NS(screenshot=lambda: img))
    monkeypatch.setattr(hifmod, "sleep", lambda s: None)
    cls = nia_sample.nia_core("produce-004")
    core = cls.__new__(cls)
    obs, logs, notes = [], [], []
    core.s = NS(observe=lambda **kw: obs.append(kw), note=lambda t: notes.append(t))
    core.rec = NS(log=lambda *a, **kw: logs.append((a, kw)))
    core.exam_count = 3
    return core, obs, logs, notes


def test_records_settled_score_and_no_retry_when_switched_off(monkeypatch):
    monkeypatch.setenv("HIRO_NIA_RETRY", "0")
    core, obs, logs, notes = _core(monkeypatch)
    clicked = []
    core._click_retry = lambda *a, **k: clicked.append(a) or "free"
    assert core._retry_if_failed("nia-final#audition-4", timeout=1) is False
    assert obs and obs[0]["scene"] == "HIF_EXAM_RESULT"
    f = obs[0]["fields"]
    assert (f["my_score"], f["rank"], f["passed"]) == (43424, 2, False)
    assert logs and logs[0][0][0] == "exam_result" and clicked == []
    assert any("免费再挑戦" in n for n in notes)  # 记一句有免费再挑戦但没用


def test_retry_by_default(monkeypatch):
    """用户 12-03：N.I.A 不合格有免费再挑戦就用（缺省开）。"""
    monkeypatch.delenv("HIRO_NIA_RETRY", raising=False)
    core, _obs, _logs, _notes = _core(monkeypatch)
    core._click_retry = lambda label, btn, texts: "free"
    core._retry_took_effect = lambda label: True
    assert core._retry_if_failed("nia-final#audition-4", timeout=1) is True
    assert core.exam_restarted and core.exam_count == 2
