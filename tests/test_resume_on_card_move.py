"""12-24 H.I.F 选拔：停在考试的「保留へ移動」选卡框上续跑（job 20261224-153633-3b98），「续跑进培育：40s 没完成」。

- 续跑入口用 classify_scene 判页，它不认这个框（认框的那层在 classify 里），一直当成认不出的画面；
- 进了主循环还有一关：框盖着考试画面，场次判断看不到 HIF_EXAM，会把这场选拔标成 lesson-N（场次错、本场记忆读不回来）。"""

import json
import time
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("cv2")
pytest.importorskip("hiro.brain.battle")

import hiro.exec.exam as ex  # noqa: E402
import hiro.produce.hif as hif  # noqa: E402
from hiro.loop.errors import ResumeBlocked  # noqa: E402
from hiro.runtime import finish  # noqa: E402
from hiro.vision import card_move as cm  # noqa: E402
from hiro.vision.classify import UNKNOWN  # noqa: E402

from test_opening import frame, rig  # noqa: E402  同目录


def test_resume_entry_knows_card_move_page(monkeypatch):
    monkeypatch.setattr("hiro.vision.quick.quick_page", lambda img: None)
    monkeypatch.setattr("hiro.vision.classify.classify_scene", lambda img: UNKNOWN)
    monkeypatch.setattr(cm, "is_card_move", lambda img: True)
    rt, _ = rig(monkeypatch, [frame({})])
    assert finish.resume_produce(rt, timeout=20) == "already"
    assert rt.raw_device.taps == []


def _memory(root, name, label, *, finished=False, age=0.0):
    d = root / name
    d.mkdir(exist_ok=True)
    data = {"label": label, "saved_at": time.time() - age, "finished": finished, "memory": {}}
    (d / ex.MEMORY_FILE).write_text(json.dumps(data), encoding="utf-8")


def _core(monkeypatch, root, name, *, card_move=True):
    import hiro.vision.scene as scene

    (root / name).mkdir(exist_ok=True)
    h = hif.HifCore.__new__(hif.HifCore)
    h.s = NS(trace=NS(dir=str(root / name)), state=NS(exam_session=NS(brief_exam_no=None)))
    h.scenario, h.exam_count, h.lesson_count = "qualify", 0, 0
    h.EXAM_SCENE_SETTLE_S = 0
    # 计数也写在类上：测完还原
    monkeypatch.setattr(hif.HifCore, "exams_done", 0, raising=False)
    monkeypatch.setattr(hif.HifCore, "lessons_done", 0, raising=False)
    monkeypatch.setattr(scene, "classify_current", lambda *a, **k: NS(scene="unknown"))
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: None))
    monkeypatch.setattr(cm, "is_card_move", lambda img: card_move)
    monkeypatch.setattr(h, "_r1_done_in_trace", lambda: False, raising=False)
    return h


@pytest.mark.parametrize(
    ("label", "scenario", "exams", "lessons"),
    [
        ("qualify-1", "qualify", 1, 0),
        ("qualify-3", "qualify", 3, 0),
        ("r1", "main", 1, 0),
        ("lesson-2", "qualify", 0, 2),
    ],
)
def test_label_comes_from_unfinished_exam(monkeypatch, tmp_path, label, scenario, exams, lessons):
    """框盖着、看不到考试画面：场次取这一局没打完的那场考试的记忆（上一段目录里）。"""
    _memory(tmp_path, "run-1", label)
    h = _core(monkeypatch, tmp_path, "run-1-r1")
    assert h._battle_label(NS()) == label
    assert (h.scenario, h.exam_count, h.lesson_count) == (scenario, exams, lessons)


def test_latest_unfinished_wins(monkeypatch, tmp_path):
    _memory(tmp_path, "run-1", "qualify-1", finished=True, age=600)
    _memory(tmp_path, "run-1-r1", "qualify-2")
    _memory(tmp_path, "run-9", "r2")  # 别的局
    assert _core(monkeypatch, tmp_path, "run-1-r2")._battle_label(NS()) == "qualify-2"


def test_older_unfinished_is_not_current_after_a_finished_one(monkeypatch, tmp_path):
    """第一段停在第 1 场中途（文件一直是没打完），续跑段把它打完了：第 1 场已经过去，不能当成现在这场。"""
    _memory(tmp_path, "run-1", "qualify-1", age=600)
    _memory(tmp_path, "run-1-r1", "qualify-1", finished=True)
    with pytest.raises(ResumeBlocked, match="第几场"):
        _core(monkeypatch, tmp_path, "run-1-r2")._battle_label(NS())


def test_retry_does_not_read_back_memory_of_the_finished_try(tmp_path):
    """第一段停在第 1 回合 → 续跑段打完、没过线 → 再挑戦同名重开：不读回第一段那份（剩余回合一样，原来不会被丢，带着旧的「已用过」）。"""
    _memory(tmp_path, "run-1", "qualify-1", age=600)
    _memory(tmp_path, "run-1-r1", "qualify-1", finished=True)
    assert ex.load_exam_memory(tmp_path / "run-1-r1", "qualify-1") is None


def test_unfinished_memory_is_still_read_back(monkeypatch, tmp_path):
    monkeypatch.setattr(ex, "ExamMemory", NS(from_dict=lambda d: d))
    _memory(tmp_path, "run-1", "qualify-1", age=600)
    (tmp_path / "run-1-r1").mkdir()
    assert ex.load_exam_memory(tmp_path / "run-1-r1", "qualify-1") == ({}, tmp_path / "run-1")
    _memory(tmp_path, "run-1-r1", "lesson-1")  # 中途改正过场次（lesson-1 → qualify-1）：没打完的别的标签不影响往回找
    assert ex.load_exam_memory(tmp_path / "run-1-r1", "qualify-1") == ({}, tmp_path / "run-1")


def test_same_lesson_label_later_does_not_read_back_old_one(tmp_path):
    """初：停在 Vo 课 → 续跑段打完它、又打完 Da 课（同一个文件，盖掉了 Vo 课那份）→ 再上 Vo 课，标签一样：不读回最早那节的。"""
    _memory(tmp_path, "run-1", "hajime-lesson-vo", age=600)
    _memory(tmp_path, "run-1-r1", "hajime-lesson-da", finished=True)
    assert ex.load_exam_memory(tmp_path / "run-1-r1", "hajime-lesson-vo") is None


def test_no_record_stops_instead_of_guessing(monkeypatch, tmp_path):
    """找不到没打完的考试（记录过期 / 没有）：停下交给人，不猜成课程。"""
    _memory(tmp_path, "run-1", "qualify-1", age=ex.MEMORY_MAX_AGE_S + 60)
    with pytest.raises(ResumeBlocked, match="第几场"):
        _core(monkeypatch, tmp_path, "run-1-r1")._battle_label(NS())


def test_lesson_still_labelled_without_dialog(monkeypatch, tmp_path):
    """没有这个框：照旧，不是 HIF_EXAM 就算课程，不看记忆。"""
    _memory(tmp_path, "run-1", "qualify-1")
    assert _core(monkeypatch, tmp_path, "run-1-r1", card_move=False)._battle_label(NS()) == "lesson-1"


def _hajime(monkeypatch, root, name, *, card_move=True):
    from hiro.devices import active
    from hiro.runtime import hajime

    (root / name).mkdir(exist_ok=True)
    cls = hajime.hajime_core("produce-001")
    core = cls.__new__(cls)
    core.s = NS(trace=NS(dir=str(root / name)), state=NS(exam_session=NS(lesson=None)))
    core.exam_count, core.last_exam_next = 0, "mid1"
    monkeypatch.setattr(active, "device", NS(screenshot=lambda: None))
    monkeypatch.setattr(cm, "is_card_move", lambda img: card_move)
    return core


def test_hajime_lesson_under_dialog_stops(monkeypatch, tmp_path):
    """初的练习课停在这个框上续跑：框盖着看不出是课程，不能按考试接着打、多记一场。"""
    _memory(tmp_path, "run-1", "hajime-lesson-vo-sp")
    core = _hajime(monkeypatch, tmp_path, "run-1-r1")
    with pytest.raises(ResumeBlocked, match="练习课"):
        core._battle_label(None)
    assert core.exam_count == 0


def test_hajime_without_record_under_dialog_stops(monkeypatch, tmp_path):
    """记录过期（超过 3 小时）：分不清是练习课还是考试，同 H.I.F 停下，不猜。"""
    _memory(tmp_path, "run-1", "hajime-lesson-vo", age=ex.MEMORY_MAX_AGE_S + 60)
    core = _hajime(monkeypatch, tmp_path, "run-1-r1")
    with pytest.raises(ResumeBlocked, match="练习课"):
        core._battle_label(None)
    assert core.exam_count == 0


@pytest.mark.parametrize(("label", "card_move"), [("hajime-mid1", True), ("hajime-lesson-vo", False)])
def test_hajime_exam_label_unchanged(monkeypatch, tmp_path, label, card_move):
    """停在考试里的框上、或没有框（上一节课的记忆还在）：照旧按页头定场次。"""
    _memory(tmp_path, "run-1", label)
    assert _hajime(monkeypatch, tmp_path, "run-1-r1", card_move=card_move)._battle_label(None) == "hajime-mid1"
