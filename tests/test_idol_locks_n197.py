"""N197：第 1 步认出偶像卡锁着就记下；下次同卡同模式在写编成前停下（3 天内）。"""

from hiro.state import idol_locks


def test_record_and_lookup(tmp_path):
    idol_locks.record("i_card-skin-atbm-2-000", "nia:pro", home=tmp_path, now=1000.0)
    assert idol_locks.locked("i_card-atbm-2-000", "nia:pro", home=tmp_path, now=1000.0 + 3600) == 1000.0
    assert idol_locks.locked("i_card-atbm-2-000", "nia:master", home=tmp_path, now=1000.0) is None
    assert idol_locks.locked("i_card-atbm-1-000", "nia:pro", home=tmp_path, now=1000.0) is None


def test_expires(tmp_path):
    idol_locks.record("i_card-atbm-2-000", "hif", home=tmp_path, now=0.0)
    assert idol_locks.locked("i_card-atbm-2-000", "hif", home=tmp_path, now=idol_locks.TTL_DAYS * 86400 + 1) is None


def test_scope_for():
    assert idol_locks.scope_for("hif", None) == "hif"
    assert idol_locks.scope_for("nia", "pro") == "nia:pro"
    assert idol_locks.scope_for("hajime", None) is None


def test_step1_records_lock(monkeypatch, tmp_path):
    from hiro.loop.errors import ResumeBlocked
    from hiro.runtime import opening
    from tests.test_opening import frame, rig

    import pytest

    monkeypatch.setenv("HIRO_HOME", str(tmp_path))
    monkeypatch.setattr(opening, "idol_selected", lambda f, skin: True)
    monkeypatch.setattr(opening, "step1_next_disabled", lambda img: True)
    rt, _ = rig(monkeypatch, [frame({"Produce.TextStepIndicator1": (1, 1), "Produce.Step1.ButtonNext": (500, 1160)})])
    with pytest.raises(ResumeBlocked, match="锁"):
        opening.step1(rt, "i_card-skin-atbm-2-000", scope="nia:pro")
    assert idol_locks.locked("i_card-atbm-2-000", "nia:pro", home=tmp_path) is not None


def test_prepare_start_stops_before_writing(tmp_path):
    from hiro.runtime import prepare_start

    inner = ["python", "-m", "hiro.runtime.nia_sample", "new", "--idol", "i_card-atbm-2-000", "--difficulty", "pro"]
    assert prepare_start.locked_reason("nia", inner, home=tmp_path) is None
    idol_locks.record("i_card-skin-atbm-2-000", "nia:pro", home=tmp_path)
    why = prepare_start.locked_reason("nia", inner, home=tmp_path)
    assert why and "锁着" in why and "换一张" in why
    assert prepare_start.locked_reason("nia", [*inner[:-1], "master"], home=tmp_path) is None


def test_prepare_start_main_exits_early(monkeypatch, tmp_path):
    from hiro.runtime import prepare_start

    monkeypatch.setenv("HIRO_HOME", str(tmp_path))
    idol_locks.record("i_card-atbm-2-000", "nia:pro", home=tmp_path)
    monkeypatch.setattr(prepare_start, "plan_path", lambda: (_ for _ in ()).throw(AssertionError("不该读方案")))
    rc = prepare_start.main(["--mode", "nia", "--", "x", "--idol", "i_card-atbm-2-000", "--difficulty", "pro"])
    assert rc == 7


# ---------------------------------------------------------------- PR #347 review 补的
import contextlib  # noqa: E402
import json  # noqa: E402

import pytest  # noqa: E402

INNER = ["python", "-m", "hiro.runtime.nia_sample", "new", "--idol", "i_card-atbm-2-000", "--difficulty", "pro"]


def test_clear_removes_only_that_entry(tmp_path):
    idol_locks.record("i_card-atbm-2-000", "nia:pro", home=tmp_path, now=1000.0)
    idol_locks.record("i_card-atbm-2-000", "hif", home=tmp_path, now=1000.0)
    idol_locks.clear("i_card-skin-atbm-2-000", "nia:pro", home=tmp_path)
    assert idol_locks.locked("i_card-atbm-2-000", "nia:pro", home=tmp_path, now=1001.0) is None
    assert idol_locks.locked("i_card-atbm-2-000", "hif", home=tmp_path, now=1001.0) == 1000.0
    idol_locks.clear("i_card-atbm-9-999", "hif", home=tmp_path)  # 没有这条、没有文件都不抛
    idol_locks.clear("i_card-atbm-2-000", "hif", home=tmp_path / "nope")


def _step1_to_step2(monkeypatch, scope):
    from tests.test_opening import frame, rig

    monkeypatch.setattr(opening_mod(), "idol_selected", lambda f, skin: True)
    monkeypatch.setattr(opening_mod(), "step1_next_disabled", lambda img: False)
    s1 = frame({"Produce.TextStepIndicator1": (1, 1), "Produce.Step1.ButtonNext": (500, 1160)})
    rt, _ = rig(monkeypatch, [s1], on_tap=lambda taps: [frame({"Produce.TextStepIndicator2": (1, 1)})])
    opening_mod().step1(rt, "i_card-skin-atbm-2-000", scope=scope)


def opening_mod():
    from hiro.runtime import opening

    return opening


def test_step1_reaching_step2_clears_record(monkeypatch, tmp_path):
    """玩家解锁后同一张卡能进第 2 步：把记录删掉，不用等 3 天。"""
    monkeypatch.setenv("HIRO_HOME", str(tmp_path))
    idol_locks.record("i_card-atbm-2-000", "nia:pro", home=tmp_path)
    idol_locks.record("i_card-atbm-2-000", "hif", home=tmp_path)
    _step1_to_step2(monkeypatch, "nia:pro")
    assert idol_locks.locked("i_card-atbm-2-000", "nia:pro", home=tmp_path) is None
    assert idol_locks.locked("i_card-atbm-2-000", "hif", home=tmp_path) is not None


def test_step1_without_scope_does_not_touch_records(monkeypatch, tmp_path):
    monkeypatch.setenv("HIRO_HOME", str(tmp_path))
    idol_locks.record("i_card-atbm-2-000", "nia:pro", home=tmp_path)
    monkeypatch.setattr(idol_locks, "clear", lambda *a, **k: pytest.fail("scope 为 None 不该调 clear"))
    _step1_to_step2(monkeypatch, None)
    assert idol_locks.locked("i_card-atbm-2-000", "nia:pro", home=tmp_path) is not None


def test_ignore_env_skips_check_only(monkeypatch, tmp_path):
    from hiro.runtime import prepare_start

    idol_locks.record("i_card-atbm-2-000", "nia:pro", home=tmp_path)
    monkeypatch.delenv("HIRO_IGNORE_IDOL_LOCKS", raising=False)
    assert prepare_start.locked_reason("nia", INNER, home=tmp_path)
    monkeypatch.setenv("HIRO_IGNORE_IDOL_LOCKS", "1")
    assert prepare_start.locked_reason("nia", INNER, home=tmp_path) is None
    assert idol_locks.locked("i_card-atbm-2-000", "nia:pro", home=tmp_path) is not None  # 记录还在
    monkeypatch.setenv("HIRO_IGNORE_IDOL_LOCKS", "0")
    assert prepare_start.locked_reason("nia", INNER, home=tmp_path)


def test_step1_still_records_when_ignored(monkeypatch, tmp_path):
    """HIRO_IGNORE_IDOL_LOCKS 只跳过 prepare_start 的检查；真锁时 step1 照样停并重新记。"""
    from hiro.loop.errors import ResumeBlocked
    from tests.test_opening import frame, rig

    monkeypatch.setenv("HIRO_HOME", str(tmp_path))
    monkeypatch.setenv("HIRO_IGNORE_IDOL_LOCKS", "1")
    monkeypatch.setattr(opening_mod(), "idol_selected", lambda f, skin: True)
    monkeypatch.setattr(opening_mod(), "step1_next_disabled", lambda img: True)
    rt, _ = rig(monkeypatch, [frame({"Produce.TextStepIndicator1": (1, 1), "Produce.Step1.ButtonNext": (500, 1160)})])
    with pytest.raises(ResumeBlocked, match="锁"):
        opening_mod().step1(rt, "i_card-skin-atbm-2-000", scope="nia:pro")
    assert idol_locks.locked("i_card-atbm-2-000", "nia:pro", home=tmp_path) is not None


def test_locked_reason_names_key_and_both_ways_out(tmp_path):
    from hiro.runtime import prepare_start

    idol_locks.record("i_card-skin-atbm-2-000", "nia:pro", home=tmp_path)
    why = prepare_start.locked_reason("nia", INNER, home=tmp_path)
    assert why
    assert "i_card-atbm-2-000|nia:pro" in why  # 实际键名
    assert "HIRO_IGNORE_IDOL_LOCKS=1" in why and "idol-locks.json" in why and str(tmp_path) in why
    assert "删掉" in why


def test_locked_reason_equals_form(tmp_path):
    from hiro.runtime import prepare_start

    idol_locks.record("i_card-atbm-2-000", "nia:pro", home=tmp_path)
    inner = ["python", "-m", "x", "new", "--idol=i_card-atbm-2-000", "--difficulty=pro"]
    assert prepare_start.locked_reason("nia", inner, home=tmp_path)
    assert (
        prepare_start.locked_reason("nia", ["x", "--idol=i_card-atbm-1-000", "--difficulty=pro"], home=tmp_path) is None
    )
    assert (
        prepare_start.locked_reason("nia", ["x", "--idol=i_card-atbm-2-000", "--difficulty=master"], home=tmp_path)
        is None
    )


def test_record_is_atomic(monkeypatch, tmp_path):
    import os

    calls = []
    real = os.replace
    monkeypatch.setattr(idol_locks.os, "replace", lambda a, b: (calls.append((str(a), str(b))), real(a, b))[1])
    idol_locks.record("i_card-atbm-2-000", "hif", home=tmp_path, now=5.0)
    idol_locks.clear("i_card-atbm-9-000", "hif", home=tmp_path)  # 没这条：不写
    idol_locks.record("i_card-atbm-3-000", "hif", home=tmp_path, now=6.0)
    idol_locks.clear("i_card-atbm-3-000", "hif", home=tmp_path)
    assert len(calls) == 3 and all(b == str(tmp_path / "idol-locks.json") and a != b for a, b in calls)
    assert [p.name for p in tmp_path.iterdir()] == ["idol-locks.json"]  # 没留临时文件


def test_failed_replace_keeps_old_file_and_no_tmp(monkeypatch, tmp_path):
    idol_locks.record("i_card-atbm-2-000", "hif", home=tmp_path, now=5.0)
    before = (tmp_path / "idol-locks.json").read_text(encoding="utf-8")

    def boom(a, b):
        raise OSError("disk")

    monkeypatch.setattr(idol_locks.os, "replace", boom)
    idol_locks.record("i_card-atbm-3-000", "hif", home=tmp_path, now=6.0)  # 不抛
    assert (tmp_path / "idol-locks.json").read_text(encoding="utf-8") == before
    assert [p.name for p in tmp_path.iterdir()] == ["idol-locks.json"]


@pytest.mark.parametrize("at", [1000.0 + 61, 1e18, float("inf"), float("nan"), "x", None, True, [1], 1e400])
def test_future_or_invalid_timestamp_is_no_record(tmp_path, at):
    (tmp_path / "idol-locks.json").write_text(
        '{"i_card-atbm-2-000|hif": {"at": %s}}' % (json.dumps(at) if at != 1e400 else "1e400"), encoding="utf-8"
    )
    assert idol_locks.locked("i_card-atbm-2-000", "hif", home=tmp_path, now=1000.0) is None


def test_slightly_future_timestamp_is_ok(tmp_path):
    """两次写之间时钟有一点偏差（60 秒内）不算未来。"""
    idol_locks.record("i_card-atbm-2-000", "hif", home=tmp_path, now=1030.0)
    assert idol_locks.locked("i_card-atbm-2-000", "hif", home=tmp_path, now=1000.0) == 1030.0


def test_locked_reason_survives_unconvertible_time(monkeypatch, tmp_path):
    from hiro.runtime import prepare_start

    monkeypatch.setattr(idol_locks, "locked", lambda *a, **k: 1e30)
    why = prepare_start.locked_reason("nia", INNER, home=tmp_path)
    assert why and "i_card-atbm-2-000|nia:pro" in why


def test_bad_json_file(tmp_path):
    p = tmp_path / "idol-locks.json"
    for bad in ("{not json", "", "[1, 2]", "null"):
        p.write_text(bad, encoding="utf-8")
        assert idol_locks.locked("i_card-atbm-2-000", "hif", home=tmp_path) is None
    p.write_text("{not json", encoding="utf-8")
    idol_locks.record("i_card-atbm-2-000", "hif", home=tmp_path, now=7.0)
    assert idol_locks.locked("i_card-atbm-2-000", "hif", home=tmp_path, now=8.0) == 7.0
    assert json.loads(p.read_text(encoding="utf-8")) == {"i_card-atbm-2-000|hif": {"at": 7.0}}


def test_scope_wiring_hajime_nia_hif(monkeypatch):
    from hiro.runtime import hajime, nia_sample, opening
    from tests.test_opening import frame, rig

    got = []
    monkeypatch.setattr(opening, "enter_produce", lambda rt, new: "new")
    monkeypatch.setattr(opening, "select_scenario", lambda rt, logo: None)
    monkeypatch.setattr(opening, "select_hif", lambda rt: None)
    monkeypatch.setattr(opening, "choose_mode", lambda rt, mode: "qualify")
    monkeypatch.setattr(nia_sample, "choose_difficulty", lambda rt, d, **k: None)
    monkeypatch.setattr(
        opening, "prepare", lambda rt, mode, **k: got.append((mode, k.get("scope"), k.get("idol"))) or False
    )
    monkeypatch.setattr(opening, "start", lambda rt: None)
    hajime.new_produce(None, "pro", idol="i")
    nia_sample.new_produce(None, "master", idol="i")
    rt, _ = rig(monkeypatch, [frame({})])
    opening._new_produce(rt, "qualify", idol="i")
    assert got == [("qualify", "hajime:pro", "i"), ("qualify", "nia:master", "i"), ("qualify", "hif", "i")]


def test_prepare_passes_scope_to_step1(monkeypatch):
    from hiro.runtime import opening

    got = []
    monkeypatch.setattr(opening, "step1", lambda rt, idol, **k: got.append((idol, k.get("scope"))))
    for n in ("step2", "step3", "step4"):
        monkeypatch.setattr(opening, n, lambda *a, **k: None)
    with contextlib.suppress(Exception):  # 后面的步骤不关心
        opening.prepare(None, "qualify", idol="i", scope="nia:pro")
    assert got == [("i", "nia:pro")]
