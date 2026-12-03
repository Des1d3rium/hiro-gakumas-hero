"""N218（用户 12-04 00:5x：「我们不是要做账号隔离机制吗，每个账号扫描到的信息自动储存」）：信息库本来按プロデューサーID 分账号，
但「当前账号」只在扫首页数值时更新；游戏里换了账号没重扫，任务 / 续打 / 锁卡 / 方案都按旧账号算。
每个对局任务开局前先读一次游戏里的プロデューサーID：和信息库一样就照常开；还没记过就记上再开；换了就切到新账号的库存、停下说明。"""

from hiro import account_guard as ag
from hiro.cli.store import Store


def _run(monkeypatch, tmp_path, current, seen):
    monkeypatch.setenv("HIRO_HOME", str(tmp_path))
    st = Store(tmp_path / "hiro.db")
    if current:
        st.switch_account(current)
    calls = []
    monkeypatch.setattr(ag, "_read_account", lambda: {"producer_id": seen, "name": "P", "plv": 38, "ap": 100})
    monkeypatch.setattr(ag, "_exec", lambda argv: calls.append(argv) or 0)
    rc = ag.main(["--", "python", "-m", "hiro.runtime.nia_sample", "new"])
    return rc, calls, Store(tmp_path / "hiro.db").current_account()


def test_same_account_starts(monkeypatch, tmp_path):
    rc, calls, acc = _run(monkeypatch, tmp_path, "ZXCV9012", "ZXCV9012")
    assert rc == 0 and calls and acc == "ZXCV9012"


def test_first_seen_account_recorded_and_starts(monkeypatch, tmp_path):
    rc, calls, acc = _run(monkeypatch, tmp_path, None, "ZXCV9012")
    assert rc == 0 and calls and acc == "ZXCV9012"


def test_switched_account_switches_store_and_stops(monkeypatch, tmp_path, capsys):
    rc, calls, acc = _run(monkeypatch, tmp_path, "QWER5678", "ZXCV9012")
    assert rc == ag.EXIT_SWITCHED and not calls and acc == "ZXCV9012"
    err = capsys.readouterr().err
    assert "ZXCV9012" in err and "QWER5678" in err and "重新开局" in err


def test_unreadable_id_starts_with_warning(monkeypatch, tmp_path, capsys):
    """读不出 ID（弹窗挡住等）不拦：照常开，留一句警告。"""
    rc, calls, acc = _run(monkeypatch, tmp_path, "ZXCV9012", None)
    assert rc == 0 and calls and acc == "ZXCV9012"


def test_jobs_wrap_game_kinds(monkeypatch, tmp_path):
    from hiro.cli import jobs

    monkeypatch.delenv("HIRO_ACCOUNT_CHECK", raising=False)
    argv = jobs.KINDS["nia"].argv({"command": "new", "idol": "i_card-amao-3-023", "difficulty": "pro"}, tmp_path)
    assert argv[1:3] == ["-m", "hiro.account_guard"] and "--" in argv
    monkeypatch.setenv("HIRO_ACCOUNT_CHECK", "0")
    argv = jobs.KINDS["nia"].argv({"command": "new", "idol": "i_card-amao-3-023", "difficulty": "pro"}, tmp_path)
    assert "hiro.account_guard" not in argv


def test_scan_continues_after_switch(monkeypatch, tmp_path):
    """扫描任务：换了账号就切过去接着扫（结果记在新账号名下），不停。"""
    monkeypatch.setenv("HIRO_HOME", str(tmp_path))
    Store(tmp_path / "hiro.db").switch_account("QWER5678")
    calls = []
    monkeypatch.setattr(ag, "_read_account", lambda: {"producer_id": "ZXCV9012"})
    monkeypatch.setattr(ag, "_exec", lambda argv: calls.append(argv) or 0)
    assert ag.main(["--continue", "--", "python", "-m", "hiro.produce.idol_scan"]) == 0
    assert calls and Store(tmp_path / "hiro.db").current_account() == "ZXCV9012"


def test_jobs_wrap_scans_with_continue(monkeypatch, tmp_path):
    from hiro.cli import jobs

    monkeypatch.delenv("HIRO_ACCOUNT_CHECK", raising=False)
    argv = jobs.KINDS["scan-idols"].argv({}, tmp_path)
    assert argv[1:4] == ["-m", "hiro.account_guard", "--continue"]
