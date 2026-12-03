"""CodeRabbit #337：任务结束时把 DMM 窗口挪回中间（center_dmm_window → SetWindowPos）在游戏窗口无响应时会卡住；
原来同步调用，任务就一直停在「运行中」。现在放线程里最多等 CENTER_TIMEOUT_S 秒。"""

import sys
import threading
import time

from hiro.cli import jobs


def test_blocked_window_centering_does_not_keep_job_running(tmp_path, monkeypatch):
    hold = threading.Event()
    monkeypatch.setattr(jobs, "center_dmm_window", lambda: hold.wait(30))
    monkeypatch.setattr(jobs, "CENTER_TIMEOUT_S", 0.2)
    kind = jobs.Kind("t", "测试", lambda p, d: [sys.executable, "-c", "print('hi')"], lambda p: "测试任务")
    home = tmp_path / "home"
    home.mkdir()
    j = jobs.Job(home, kind, {})
    j.start()
    deadline = time.time() + 10
    while j.state == "running" and time.time() < deadline:
        time.sleep(0.05)
    hold.set()
    assert j.state == "done"
