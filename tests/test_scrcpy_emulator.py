"""N294（12-09 Windows MuMu 12 实例 2）：scrcpy 虚拟屏在 MuMu 上整屏白图、扫描全失败，开头 force-stop 游戏拉到虚拟屏、
结束又 force-stop，主屏只剩安卓桌面。认出模拟器就在唤醒 / 推 server / 关游戏之前停下，提示改用 HIRO_DEVICE=mumu。"""

from pathlib import Path

from hiro.devices import scrcpy
from hiro.devices.scrcpy import EmulatorUnsupported, ScrcpyDevice, emulator_reason, parse_getprop

import pytest

MUMU_GETPROP = Path(__file__).with_name("fixtures") / "devices" / "mumu12-getprop.txt"


@pytest.mark.parametrize(
    "serial",
    ["emulator-5554", "127.0.0.1:16448", "127.0.0.1:16384", "localhost:5555", "127.0.0.1:7555", "[::1]:5555"],
)
def test_emulator_serials(serial):
    assert emulator_reason(serial) is not None


@pytest.mark.parametrize(
    "serial", ["R52W300TEST", "10ADBP29A300198", "192.168.5.30:5555", "adb-XYZ._adb-tls-connect._tcp"]
)
def test_real_phone_serials(serial):
    assert emulator_reason(serial) is None
    assert (
        emulator_reason(serial, {"ro.product.brand": "vivo", "ro.hardware": "qcom", "ro.product.model": "V2408A"})
        is None
    )


@pytest.mark.parametrize(
    "props",
    [
        {"ro.kernel.qemu": "1"},
        {"ro.boot.qemu": "1"},
        {"nemud.player_product_version": "4.1"},
        {"ro.hardware": "ranchu"},
        {"ro.hardware": "nox"},
        {"ro.product.manufacturer": "Netease"},
        {"ro.product.model": "MuMu"},
        {"ro.build.flavor": "sdk_gphone64_arm64-userdebug"},
        {"bst.version": "5.21"},
    ],
)
def test_emulator_props(props):
    assert emulator_reason("192.168.1.9:5555", props) is not None


def test_emulator_words_need_word_boundary():
    """品牌 / 型号里只是含有这几个字母（不是独立的词）不算。"""
    assert emulator_reason("R1", {"ro.product.model": "Phenomenox Pro", "ro.product.name": "camemu"}) is None


def test_parse_getprop():
    text = "[ro.product.brand]: [vivo]\n[ro.kernel.qemu]: [1]\n\n[empty]: []\ngarbage\n"
    assert parse_getprop(text) == {"ro.product.brand": "vivo", "ro.kernel.qemu": "1", "empty": ""}


def _fake_device(serial, props_text=b"", **kw):
    calls = []

    def run(argv, timeout):
        calls.append(argv[1:])
        if argv[1:] == ["devices"]:
            return 0, f"List of devices attached\n{serial}\tdevice\n".encode(), b""
        if "connect" in argv:
            return 0, f"already connected to {serial}\n".encode(), b""
        if "get-state" in argv:
            return 0, b"device\n", b""
        if argv[-2:] == ["shell", "getprop"]:
            return 0, props_text, b""
        return 0, b"", b""

    def popen(cmd, **_kw):
        pytest.fail(f"模拟器上不该起 scrcpy-server：{cmd}")

    dev = ScrcpyDevice(serial or None, adb="adb", run=run, popen=popen, **kw)
    return dev, calls


@pytest.mark.parametrize(
    ("serial", "props"),
    [("127.0.0.1:16448", b""), ("", b"[ro.kernel.qemu]: [1]\n"), ("ZY22ABC", b"[nemud.player_engine]: [MACRO]\n")],
)
def test_virtual_connect_refuses_emulator_before_touching_game(tmp_path, monkeypatch, serial, props):
    """虚拟屏模式连到模拟器：在唤醒、推 server、force-stop 游戏、起 server 之前就停，什么都不动。"""
    monkeypatch.delenv(scrcpy.EMULATOR_OK_ENV, raising=False)
    monkeypatch.delenv("HIRO_ADB", raising=False)
    monkeypatch.setattr(scrcpy, "_import_av", lambda: pytest.fail("不该走到解码器"))
    srv = tmp_path / "scrcpy-server-v5.0.1"
    srv.write_bytes(b"x")
    dev, calls = _fake_device(serial or "ZZEMU01", props, server_path=srv, display="virtual", start_app=True)
    if not serial:
        dev.serial = ""  # 不设 HIRO_ADB：走 adb devices 自动选
    with pytest.raises(EmulatorUnsupported, match="HIRO_DEVICE=mumu"):
        dev.connect()
    flat = [" ".join(c) for c in calls]
    assert not any(k in f for f in flat for k in ("push", "force-stop", "keyevent", "forward", "am start"))


def test_main_display_mode_not_refused(monkeypatch):
    """主屏模式不建虚拟屏、不挪游戏，不拦。"""
    monkeypatch.delenv(scrcpy.EMULATOR_OK_ENV, raising=False)
    dev, _ = _fake_device("127.0.0.1:16448", display="main")
    dev.check_emulator()


def test_emulator_ok_env_overrides(monkeypatch):
    monkeypatch.setenv(scrcpy.EMULATOR_OK_ENV, "1")
    dev, calls = _fake_device("127.0.0.1:16448", display="virtual")
    dev.check_emulator()
    assert calls == []


def test_real_phone_passes_and_getprop_failure_is_not_refused(monkeypatch):
    monkeypatch.delenv(scrcpy.EMULATOR_OK_ENV, raising=False)
    dev, calls = _fake_device("R52W300TEST", b"[ro.product.brand]: [samsung]\n", display="virtual")
    dev.check_emulator()
    assert calls == [["-s", "R52W300TEST", "shell", "getprop"]]

    def broken(argv, timeout):
        raise scrcpy.DeviceGone("adb 超时")

    dev._run = broken
    dev.check_emulator()  # 读不到属性当真机，不拦


def test_session_path_refuses_before_spawning_hub(monkeypatch):
    """桌面 / 任务走的会话路径：在起会话进程之前就拦，报错类型保留（doctor / 界面能给出专门提示）。"""
    from hiro.devices import scrcpy_session

    monkeypatch.delenv(scrcpy.EMULATOR_OK_ENV, raising=False)
    monkeypatch.setenv("HIRO_ADB", "127.0.0.1:16448")
    monkeypatch.setattr(scrcpy_session, "connect_client", lambda **kw: pytest.fail("不该起会话"))
    monkeypatch.setattr(ScrcpyDevice, "_subprocess", staticmethod(lambda argv, t: pytest.fail(f"不该调 adb：{argv}")))
    dev = ScrcpyDevice(display="virtual")
    with pytest.raises(EmulatorUnsupported):
        dev.connect()


def test_doctor_hint_for_emulator(monkeypatch):
    from hiro.cli import cmd_doctor

    monkeypatch.setenv("HIRO_DEVICE", "scrcpy")

    def probe():
        raise EmulatorUnsupported(scrcpy.emulator_message("adb 地址是本机 127.0.0.1:16448"))

    monkeypatch.setattr(cmd_doctor, "_scrcpy_probe", probe)
    it = cmd_doctor._platform(True)
    assert it["ok"] is False and "模拟器" in it["detail"] and "mumu" in it["next"]


def test_real_mumu_getprop_is_emulator():
    """实机：MuMu 12 实例 2 的 getprop 全量输出（12-09 抓）——只看属性（序列号当成局域网地址）也认得出是模拟器。"""
    if not MUMU_GETPROP.exists():
        pytest.skip("需要实机 getprop 输出 devices/mumu12-getprop.txt")
    props = parse_getprop(MUMU_GETPROP.read_text(encoding="utf-8", errors="replace"))
    assert len(props) > 100
    assert emulator_reason("192.168.5.99:5555", props) is not None
