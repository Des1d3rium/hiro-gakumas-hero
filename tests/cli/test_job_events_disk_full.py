"""N147（12-01 Mac 探索第 14 张）：数据盘写满（ENOSPC），服务写 events.jsonl 抛 OSError，读子进程输出的 _pump 线程跟着退出，
再没人读管道：子进程日志写满 64 KB 管道后堵在 write，任务一直「运行中」，解开磁盘也回不来（22:39:38 起卡到 02:2x）。
写不进事件文件时丢这一条、照常往下读；恢复后补一条说明丢了几条。"""

import errno
import sys
import time

from hiro.cli import jobs

# 子进程打 ~600 KB 日志（远超管道缓冲），正常退出
CHATTY = "import sys\nfor i in range(6000):\n    print('x' * 90, i, flush=True)\nprint('结果：打完了', flush=True)\n"


def _start(tmp_path, monkeypatch, fail_first: int):
    kind = jobs.Kind("t", "测试", lambda p, d: [sys.executable, "-c", CHATTY], lambda p: "测试任务")
    home = tmp_path / "home"
    home.mkdir()
    j = jobs.Job(home, kind, {})
    real = jobs.Job._append_event
    n = {"i": 0}

    def flaky(self, line):
        n["i"] += 1
        if 3 <= n["i"] < 3 + fail_first:  # 开局几条之后磁盘满一阵
            raise OSError(errno.ENOSPC, "No space left on device")
        real(self, line)

    monkeypatch.setattr(jobs.Job, "_append_event", flaky)
    j.start()
    deadline = time.time() + 30
    while j.state == "running" and time.time() < deadline:
        time.sleep(0.05)
    return j


def test_disk_full_while_pumping_does_not_hang_the_job(tmp_path, monkeypatch):
    j = _start(tmp_path, monkeypatch, fail_first=200)
    assert j.state == "done", j.state  # 原来：_pump 线程退出，子进程堵死，一直 running
    texts = [e["text"] for e in j.events()]
    assert any("没写进去" in t and "200" in t for t in texts), texts[:5]  # 恢复后补一条说明
    assert texts[-1] == "打完了"  # 后面的事件照常写


def test_disk_full_to_the_end_still_finishes(tmp_path, monkeypatch):
    j = _start(tmp_path, monkeypatch, fail_first=10**9)  # 一直写不进
    assert j.state == "done", j.state
