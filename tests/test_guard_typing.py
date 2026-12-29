"""写编成的设备是 ToolDevice（GuardedDevice）：type_text / backspace 要转发，改名才会真的打字（11-28 review）。"""

import pytest

pytestmark = pytest.mark.synthetic


def test_tool_device_forwards_typing_to_formation_writer():
    from hiro.produce.formation_menu import tool_device
    from hiro.runtime.guard import GuardedDevice

    class Dev:
        name = "dmm"

        def __init__(self):
            self.typed = []

        def screenshot(self):
            return None

        def tap(self, x, y):
            pass

        def swipe(self, *a, **k):
            pass

        def type_text(self, s):
            self.typed.append(s)

        def backspace(self, n=1):
            self.typed.append(f"<bs{n}>")

        def finish_text_input(self):
            self.typed.append("<enter>")

    raw = Dev()
    w = tool_device(GuardedDevice(raw, screen=None))
    assert w.type_text is not None and w.backspace is not None and w.finish_text_input is not None
    w.backspace(3)
    w.type_text("Mao Hajime Vo")
    w.finish_text_input()
    assert raw.typed == ["<bs3>", "Mao Hajime Vo", "<enter>"]

    class Bare:
        name = "x"

    assert getattr(GuardedDevice(Bare(), screen=None), "type_text", None) is None  # 不会打字的设备：照旧跳过改名
