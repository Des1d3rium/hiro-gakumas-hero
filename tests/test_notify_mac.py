"""macOS 系统通知：标题和正文当参数传给 osascript。原来用 Python 的 repr 拼进脚本，普通中文得到单引号字符串，AppleScript 不认，
通知一条都发不出去（CodeRabbit #661）。"""

from hiro.runtime import unread_story

import pytest


@pytest.mark.parametrize("body", ["每日任务没领满：点数 80/100", 'it\'s "80/100" \\ 100'])
def test_mac_notification_text_is_not_spliced_into_the_script(monkeypatch, body):
    ran = []
    monkeypatch.delenv("HIRO_NOTIFY", raising=False)
    monkeypatch.setattr(unread_story.sys, "platform", "darwin")
    monkeypatch.setattr(unread_story.subprocess, "Popen", lambda argv, **kw: ran.append(argv))
    unread_story.notify("数字小广：日常", body)
    [argv] = ran
    assert argv[0] == "osascript" and argv[-2:] == ["数字小广：日常", body]
    scripts = [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]
    assert scripts[0] == "on run argv" and scripts[-1] == "end run"
    assert "display notification (item 2 of argv) with title (item 1 of argv)" in scripts
    assert "'" not in "".join(scripts) and body not in "".join(scripts)
