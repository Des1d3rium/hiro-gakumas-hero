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
