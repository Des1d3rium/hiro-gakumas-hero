"""读首页数值时顺手读开放情况并入库（低等级账号设计 4.1）。"""

from hiro.state import unlocks


def test_import_account_saves_unlocks_under_that_account(hiro_home):
    from hiro.cli.cmd_info import import_inventory
    from hiro.cli.store import open_store

    hif = {"state": "locked", "hint": "いずれかのアイドルの親愛度Lv27で解放"}
    inv = {"plv": 38, "producer_id": "ZXCV9012", "name": "P", "unlocks": {"modes": {"hif": hif}}}
    import_inventory("account", inv, source="t")
    st = open_store()
    assert st.current_account() == "ZXCV9012"
    assert unlocks.state_of(st.unlocks(), "modes.hif") == "locked"
    import_inventory("account", {"plv": 65, "producer_id": "QWER5678"}, source="t")  # 换号：另一份档案
    assert unlocks.state_of(open_store().unlocks(), "modes.hif") == "unknown"


def test_read_unlocks_safe_never_raises(monkeypatch):
    from hiro.daily import account_scan
    from hiro.produce import formation_menu as fm

    class Boom:
        def __init__(self, dev):
            raise fm.FormationWriteError("游戏不在首页")

    monkeypatch.setattr(fm, "Menu", Boom)
    homes = []
    got = account_scan.read_unlocks_safe(object(), go_home=lambda: homes.append(1))
    assert got == {} and homes == [1]  # 出错也回首页


def test_read_unlocks_safe_returns_modes(monkeypatch):
    from hiro.daily import account_scan
    from hiro.produce import formation_menu as fm

    class FakeMenu:
        def __init__(self, dev):
            pass

        def open(self):
            return {}

        def read_unlocks(self):
            return {"hif": {"state": "locked", "hint": "x"}, "hajime": {"state": "open", "hint": None}}

    monkeypatch.setattr(fm, "Menu", FakeMenu)
    got = account_scan.read_unlocks_safe(object(), go_home=lambda: None)
    assert got == {"modes": {"hif": {"state": "locked", "hint": "x"}, "hajime": {"state": "open", "hint": None}}}


def test_main_reads_unlocks_through_guarded_device(tmp_path, monkeypatch):
    """终审 Important 4：读开放情况要走 rt.device（带危险点击拦截），不能用裸设备。"""
    import hiro.daily as daily
    import hiro.devices as devices
    from hiro.daily import account_scan

    raw, guarded, seen = object(), object(), []

    class RT:
        device = guarded

    class Raw:
        def connect(self):
            pass

    monkeypatch.setattr(devices, "open_device", lambda: Raw())
    monkeypatch.setattr(daily, "make_runtime", lambda dev, popup=None: RT())
    monkeypatch.setattr(account_scan, "run", lambda rt: {"plv": 1})
    monkeypatch.setattr(account_scan, "read_unlocks_safe", lambda dev, go_home: seen.append(dev) or {})
    assert account_scan.main(["--out", str(tmp_path / "o.json")]) == 0
    assert seen == [guarded] and raw is not guarded


def test_read_unlocks_safe_reraises_stop_signal_without_going_home(monkeypatch):
    """#371 CodeRabbit：危险弹窗等停机信号（ResumeBlocked）不能吞掉，也不回首页，画面留给人看。"""
    from hiro.daily import account_scan
    from hiro.loop.errors import ResumeBlocked
    from hiro.produce import formation_menu as fm

    import pytest

    class Stop:
        def __init__(self, dev):
            raise ResumeBlocked("危险弹窗")

    monkeypatch.setattr(fm, "Menu", Stop)
    homes = []
    with pytest.raises(ResumeBlocked):
        account_scan.read_unlocks_safe(object(), go_home=lambda: homes.append(1))
    assert homes == []


def test_import_account_without_producer_id_does_not_write_unlocks(hiro_home):
    """#371 CodeRabbit：没有 producer_id（没切账号）时，开放档案不写进当前账号。"""
    from hiro.cli.cmd_info import import_inventory
    from hiro.cli.store import open_store

    import_inventory("account", {"plv": 65, "producer_id": "QWER5678"}, source="t")
    import_inventory(
        "account", {"plv": 38, "unlocks": {"modes": {"hif": {"state": "locked", "hint": "x"}}}}, source="t"
    )
    assert unlocks.state_of(open_store().unlocks(), "modes.hif") == "unknown"
