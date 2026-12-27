"""12-22 月村手毬 N.I.A PRO（job 20261222-224840-8712）：再挑戦交给人，人点了再挑戦在亲手打，程序 25 秒后判「画面已经离开结算页
（你没再挑戦）」接着自己操作，打牌期间点了 3 下（两次把饮料框点成キャンセル、一次点左上角），每次都挪游戏窗口。
原因：看画面用的是 H.I.F 的 is_hif_exam，N.I.A 试镜顶部是 6 人名次条，一帧都认不出。N.I.A 用自己的判据。"""

from types import SimpleNamespace as NS

import hiro.produce.hif as hifmod
import hiro.runtime.retry_handoff as rh
from hiro.runtime import nia_sample
from hiro.vision import hif as vh
from hiro.vision import tower

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.synthetic

CYAN, PINK = (200, 160, 40), (180, 80, 200)


def _exam(me=1, color=PINK, cut=3):
    """N.I.A 试镜画面：左上「残りターン」（贴真模板）+ 6 人名次条，自己那列白框、底色随偶像变。"""
    img = np.full((1280, 720, 3), (60, 90, 120), np.uint8)
    for rank, left, right in tower.layout(me, cut):
        inset = tower.ME_FRAME_INSET if rank == me else 0
        img[10:165, left + inset : right] = color if rank == me else (90, 200, 120)
        if rank == me:
            cv2.rectangle(img, (left + inset, 8), (right, 166), (255, 255, 255), 3)
    t = vh._tpl("hif_exam_remaining_turns")
    img[5 : 5 + t.shape[0], 5 : 5 + t.shape[1]] = t
    return img


# 没有名次条的画面，用左上角像素值区分；文字和名次读数由替身给
BLANK, FAILED, PASSED = (np.full((1280, 720, 3), v, np.uint8) for v in (0, 7, 9))


BLOCKED = np.full((1280, 720, 3), 11, np.uint8)  # 名次页被通知盖着：读不到合格没有、也读不到按钮
AWAY = np.full((1280, 720, 3), 13, np.uint8)  # 已经离开名次页


def _box(text, x, y):
    return NS(text=text, rect=NS(center=NS(x=x, y=y), x1=x - 40, y1=y - 15, x2=x + 40, y2=y + 15))


def _texts(img, *a, **k):
    kind = int(img[0, 0, 0])
    if kind == 7:
        return [_box("不合格", 102, 160), _box("再挑戦", 130, 1134), _box("次へ", 382, 1134)]
    if kind == 9:  # 合格页也有「再挑戦」（实机 6 场都有）
        return [_box("合格", 102, 160), _box("再挑戦", 130, 1134), _box("次へ", 382, 1134)]
    if kind == 11:
        return [_box("1st", 60, 330), _box("2nd", 60, 430), _box("次へ", 382, 1134)]
    if kind == 13:
        return [_box(t, 300, 500) for t in ("レッスン", "おでかけ", "相談")]
    return []


def _rank(img):
    kind = int(img[0, 0, 0])
    if kind == 7:
        return {"rank": 2, "score": 13874, "retry": {"left": 1, "free": False}, "failed": True}
    return {"rank": 1, "score": 40000, "retry": {"left": 1, "free": True}} if kind == 9 else None


@pytest.fixture
def core(monkeypatch):
    monkeypatch.setattr(hifmod, "screen_texts", _texts)
    monkeypatch.setattr("hiro.vision.ocr.screen_texts", _texts)
    monkeypatch.setattr("hiro.vision.hajime.exam_rank", _rank)
    cls = nia_sample.nia_core("produce-004")
    monkeypatch.setattr(cls, "exams_done", 2)
    c = cls.__new__(cls)
    c.s = NS(note=lambda t: None)
    c.exam_count = 2
    return c


def _handoff(core, monkeypatch, tmp_path, shots):
    """真跑 _handoff_retry + retry_handoff.wait（假时钟），shots 依次是每拍的画面，用完重复最后一张。返回 (结果, 走了多少秒)。"""
    q, t = list(shots), [0.0]
    monkeypatch.setattr(hifmod, "device", NS(screenshot=lambda: q.pop(0) if len(q) > 1 else q[0]))
    env = {"HIRO_RETRY_HANDOFF_TIMEOUT_S": "60", "HIRO_WAIT_FILE": str(tmp_path / "w.txt"), "HIRO_NOTIFY": "0"}
    monkeypatch.setenv("HIRO_RETRY_HANDOFF", "1")
    real = rh.wait

    def wait(label, *, look, info):
        def sleep(s):
            t[0] += s

        return real(label, look=look, info=info, sleep=sleep, clock=lambda: t[0], notifier=lambda *a: None, env=env)

    monkeypatch.setattr(rh, "wait", wait)
    return core._handoff_retry("nia-mid2#audition-3"), t[0]


@pytest.mark.parametrize(("me", "color", "cut"), [(1, CYAN, 3), (6, PINK, 3), (1, PINK, 1), (4, PINK, 2)])
def test_nia_exam_is_recognized_while_user_plays(core, monkeypatch, tmp_path, caplog, me, color, cut):
    """点再挑戦 → 读取画面 → 亲手打 10 分钟 → 合格页：一直等到打完，不会 15 秒就当你走开了。"""
    shots = [FAILED] * 3 + [BLANK] * 3 + [_exam(me, color, cut)] * 300 + [PASSED]
    with caplog.at_level("WARNING", logger="hiro.runtime.retry_handoff"):
        done, t = _handoff(core, monkeypatch, tmp_path, shots)
    assert "你在亲手打这一场" in caplog.text and "你没再挑戦" not in caplog.text
    assert done is True and core._handoff_in_exam is False
    assert 306 * rh.POLL_S < t <= (306 + rh.PASS_POLLS) * rh.POLL_S  # 合格页连着读到两拍就接着走，不再等 90 秒


def test_nia_failed_again_waits_then_goes_back_to_program(core, monkeypatch, tmp_path, caplog):
    """亲手打的又不合格：读得出「也没过」，再给一轮时间，没人动才交回程序。"""
    with caplog.at_level("WARNING", logger="hiro.runtime.retry_handoff"):
        done, t = _handoff(core, monkeypatch, tmp_path, [FAILED] * 2 + [_exam()] * 20 + [FAILED])
    assert "也没过" in caplog.text
    assert done is False and core._handoff_outcome == "failed" and t >= 22 * rh.POLL_S + 60


def test_nia_nobody_touches_result_page(core, monkeypatch, tmp_path):
    """没人动：照旧到时间交回程序。"""
    done, t = _handoff(core, monkeypatch, tmp_path, [FAILED])
    assert done is False and 60 <= t < 60 + 2 * rh.POLL_S


def test_hif_core_keeps_its_own_exam_check(monkeypatch):
    """H.I.F 只认自己的考试画面：6 人名次条不算。"""
    monkeypatch.setattr(hifmod, "screen_texts", _texts)
    c = hifmod.HifCore.__new__(hifmod.HifCore)
    assert c._handoff_look(_exam()) == "other"
    monkeypatch.setattr(vh, "is_hif_exam", lambda img: True)
    assert c._handoff_look(_exam()) == "exam"


def test_nia_exam_recognized_when_turns_label_is_faint():
    """亮背景 / DMM 小窗口：「残りターン」模板只有 0.3–0.45，白框认得出自己那列就算考试；没有这行字、只有白框不算。"""
    img = _exam()
    rng = np.random.default_rng(0)
    label = img[:45, :160].astype(np.float32)
    faint = None
    for k in np.linspace(0, 6, 61):  # 加噪声把模板分压到 0.3–0.45
        noisy = img.copy()
        noisy[:45, :160] = np.clip(label * 0.3 + rng.normal(0, 30 * k, label.shape), 0, 255).astype(np.uint8)
        if 0.32 < vh._match(noisy, "hif_exam_remaining_turns", (0, 0, 160, 45))[0] < 0.43:
            faint = noisy
            break
    assert faint is not None
    assert not tower.is_tower_exam_in_run(faint) and tower.is_nia_strip_exam(faint)
    bare = _exam()
    bare[:45, :160] = 60
    assert not tower.is_nia_strip_exam(bare)


def _after_handoff(core, monkeypatch, shots, *, got=False, outcome=None):
    """_retry_if_failed 走到交回程序之后：第一帧是不合格名次页，之后依次是 shots。返回 (结果, 点过的再挑戦, 记过的成绩)。"""
    q = [FAILED, *shots]
    monkeypatch.setattr(hifmod, "device", NS(screenshot=lambda: q.pop(0) if len(q) > 1 else q[0]))
    monkeypatch.setattr(hifmod, "sleep", lambda s: None)
    monkeypatch.setattr(hifmod, "retry_button_greyed", lambda img, rect: False)
    monkeypatch.setattr(vh, "is_hif_result", lambda img: False)
    monkeypatch.delenv("HIRO_NIA_RETRY", raising=False)
    monkeypatch.setenv("HIRO_RETRY_HANDOFF", "1")
    clicked, recorded = [], []

    def handoff(label):
        core._handoff_in_exam, core._handoff_outcome = False, outcome
        core._handoff_tried = outcome is not None
        return got

    def stop(page, why, **k):
        raise RuntimeError(why)

    core._handoff_retry, core._stop = handoff, stop
    core._record_rank_result = lambda label, img, res: (
        recorded.append(res["score"]) or (not res.get("failed") and res["rank"] == 1)
    )
    core.rec = NS(log=lambda *a, **k: None)
    core._click_retry = lambda label, btn, texts, **k: clicked.append(btn.text) or "free"
    core._retry_took_effect = lambda label: True
    return core._retry_if_failed("nia-mid2#audition-3", timeout=1), clicked, recorded


def test_failed_after_play_unreadable_stops_instead_of_next(core, monkeypatch):
    """打完又没过、交回时名次页一直读不准：停下交人。返回 False 的话收尾会点「次へ」= 结束培育。"""
    with pytest.raises(RuntimeError, match="不点次へ"):
        _after_handoff(core, monkeypatch, [BLOCKED], outcome="failed")


def test_one_blocked_frame_then_retry(core, monkeypatch):
    done, clicked, _ = _after_handoff(core, monkeypatch, [BLOCKED, FAILED], outcome="failed")
    assert done is True and clicked == ["再挑戦"]


def test_header_missed_after_reading_failed_is_not_a_pass(core, monkeypatch):
    """等人时读到不合格，交回后「不合格」漏读、看着像合格：不当过线。"""
    with pytest.raises(RuntimeError):
        _after_handoff(core, monkeypatch, [PASSED], outcome="failed")


def test_back_in_exam_when_handed_back_rejoins_same_exam(core, monkeypatch):
    """交回那一刻你刚点了再挑戦：同一场重进、场次只减一次，标签沿用，不点再挑戦。"""
    done, clicked, _ = _after_handoff(core, monkeypatch, [_exam()])
    assert done is True and clicked == [] and core.exam_restarted is True
    assert core.exam_count == 1 and core._retry_label == "nia-mid2#audition-3"


def test_passed_or_left_or_used_up_does_not_retry(core, monkeypatch):
    assert _after_handoff(core, monkeypatch, [PASSED])[:2] == (False, [])
    assert _after_handoff(core, monkeypatch, [AWAY])[:2] == (False, [])
    monkeypatch.setattr(
        "hiro.vision.hajime.exam_rank",
        lambda img: {**_rank(img), "retry": {"left": 1 if img is FAILED and not core.__dict__.get("used") else 0}},
    )
    core._handoff_outcome = None
    real = core._recheck_after_handoff
    core._recheck_after_handoff = lambda label: core.__dict__.update(used=True) or real(label)
    assert _after_handoff(core, monkeypatch, [FAILED], outcome="failed")[:2] == (False, [])


def test_played_pass_is_recorded(core, monkeypatch):
    """亲手打过线：这次的分补记进成绩（原来报告里只有之前的不合格）。"""
    done, clicked, recorded = _after_handoff(core, monkeypatch, [PASSED], got=True, outcome="passed")
    assert done is False and clicked == [] and recorded == [13874, 40000]


@pytest.mark.parametrize("between", [[BLANK] * 10, [BLOCKED] * 10, [AWAY] * 4])
def test_retry_clicked_just_before_timeout(core, monkeypatch, between):
    """快到时间才点再挑戦：确认框 / 黑屏 / 带字的读取画面过去、进了考试，同一场重进，不停机也不当成离开。"""
    done, clicked, _ = _after_handoff(core, monkeypatch, [*between, _exam()])
    assert done is True and clicked == [] and core._retry_label == "nia-mid2#audition-3"


def test_failed_result_recorded_again_only_when_played(core, monkeypatch):
    """没人打过：交回后同一张不合格页不重复记；打过又没过：记这一次。"""
    assert _after_handoff(core, monkeypatch, [FAILED])[2] == [13874]
    assert _after_handoff(core, monkeypatch, [FAILED], outcome="failed")[2] == [13874, 13874]


def test_greyed_button_means_used_up(core, monkeypatch):
    real = core._recheck_after_handoff

    def recheck(label):
        monkeypatch.setattr(hifmod, "retry_button_greyed", lambda img, rect: True)
        return real(label)

    core._recheck_after_handoff = recheck
    assert _after_handoff(core, monkeypatch, [FAILED], outcome="failed")[:2] == (False, [])
