"""N191：DMM 截图的 WGC 后端（HIRO_DMM_CAPTURE=wgc，缺省关）。WGC 本身只能在 Windows 实机上测；这里测客户区裁剪和开关。"""

from hiro.devices.wgc_capture import client_crop

import numpy as np
import pytest

pytestmark = pytest.mark.synthetic


def test_client_crop_cuts_title_bar_and_borders():
    # 可见边框 (100, 50)–(657, 1050)：557x1000；客户区左上角 (108, 81)，541x961（标题栏 31、左右边 8）
    frame = np.zeros((1000, 557, 4), np.uint8)
    sl = client_crop(frame.shape, (100, 50, 657, 1050), (108, 81), (541, 961))
    assert sl == (slice(31, 992), slice(8, 549))
    assert frame[sl].shape[:2] == (961, 541)


def test_client_crop_rejects_size_mismatch_and_out_of_bounds():
    frame = np.zeros((1000, 557, 4), np.uint8)
    assert client_crop(frame.shape, (100, 50, 700, 1050), (108, 81), (541, 961)) is None  # 窗口正在变大小
    assert client_crop(frame.shape, (100, 50, 657, 1050), (90, 81), (541, 961)) is None  # 客户区在边框外
    assert client_crop(frame.shape, (100, 50, 657, 1050), (108, 81), (600, 961)) is None


def test_wgc_is_an_accepted_capture_method(monkeypatch):
    from hiro.devices.dmm_win32 import DmmWin32Device

    monkeypatch.setenv("HIRO_DMM_CAPTURE", "wgc")
    assert DmmWin32Device(api=object()).capture == "wgc"
    monkeypatch.delenv("HIRO_DMM_CAPTURE")
    assert DmmWin32Device(api=object()).capture == "printwindow"  # 缺省仍是 PrintWindow


def test_session_without_package_explains_how_to_install(monkeypatch):
    import builtins

    from hiro.devices import wgc_capture

    real = builtins.__import__

    def no_wgc(name, *a, **k):
        if name == "windows_capture":
            raise ImportError("no module")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_wgc)
    with pytest.raises(RuntimeError, match="wgc 可选组"):
        wgc_capture.WgcSession(1)
