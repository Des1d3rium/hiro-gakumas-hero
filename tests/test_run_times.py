"""连跑 N 局（--times，12-23 用户）：每局正常打完服务接着开下一局；H.I.F 选拔接本战的一局到本战打完才算完。
连跑要用游戏里现成的编成（每局不写编成），H.I.F 本战不用编成。"""

from pathlib import Path
from types import SimpleNamespace as NS

from hiro.cli import cmd_run, jobs
from hiro.cli.registry import CliError

import pytest

IDOL = "i_card-skin-hski-3-0001"
HAJIME = {"command": "new", "idol": IDOL, "support_set": 18, "memory_set": 19, "times": 3, "trace": "t1"}
QUAL = {"command": "new", "mode": "qualify", "idol": IDOL, "then_main": True, "support_set": 3, "memory_set": 4,
        "times": 2, "trace": "q1"}  # fmt: skip


def test_repeat_params_counts_rounds_and_stops_at_times():
    nxt = jobs.repeat_params("hajime", HAJIME, 0, "running")
    assert nxt == {**{k: v for k, v in HAJIME.items() if k != "trace"}, "round": 2}
    third = jobs.repeat_params("hajime", {**nxt, "trace": "t2"}, 0, "running")
    assert third is not None and third["round"] == 3
    assert jobs.repeat_params("hajime", {**third, "trace": "t3"}, 0, "running") is None  # 打满 3 局


def test_repeat_params_stops_on_failure_or_user_stop():
    assert jobs.repeat_params("hajime", HAJIME, 3, "running") is None  # 停机了
    assert jobs.repeat_params("hajime", HAJIME, 0, "stopping") is None  # 用户停的
    assert jobs.repeat_params("hajime", {**HAJIME, "times": None}, 0, "running") is None  # 没连跑
    assert jobs.repeat_params("tower", HAJIME, 0, "running") is None


def test_qualify_then_main_round_ends_after_main():
    assert jobs.repeat_params("hif", QUAL, 0, "running") is None  # 选拔打完先接本战
    main = jobs.chain_main_params("hif", QUAL, 0, "running")
    assert main is not None and main["again"] == QUAL and "times" not in main
    nxt = jobs.repeat_params("hif", main, 0, "running")
    assert nxt == {**{k: v for k, v in QUAL.items() if k != "trace"}, "round": 2}  # 本战打完开下一局选拔
    assert (
        jobs.repeat_params("hif", jobs.chain_main_params("hif", {**nxt, "trace": "q2"}, 0, "running"), 0, "running")
        is None
    )
    assert "again" not in jobs.chain_main_params("hif", {**QUAL, "times": None}, 0, "running")


def test_main_only_repeats_without_formation_sets():
    p = {"command": "new", "mode": "main", "idol": IDOL, "times": 2, "trace": "m1"}
    assert jobs.repeat_params("hif", p, 0, "running")["round"] == 2


@pytest.mark.parametrize(
    "a",
    [
        {"kind": "hajime", "command": "new", "idol": IDOL, "times": 2, "support_set": 18},  # 缺回忆编成号：要写编成
        {"kind": "hif", "command": "new", "mode": "qualify", "idol": IDOL, "times": 2},
        {"kind": "hajime", "command": "resume", "idol": IDOL, "times": 2, "support_set": 1, "memory_set": 2},
        {"kind": "daily", "times": 2},
        {"kind": "nia", "command": "new", "idol": IDOL, "times": 0, "support_set": 1, "memory_set": 2},
    ],
)
def test_check_times_rejects(monkeypatch, a):
    monkeypatch.delenv("HIRO_SUPPORT_SET", raising=False)
    monkeypatch.delenv("HIRO_MEMORY_SET", raising=False)
    monkeypatch.delenv("HIRO_FORMATION_PLAN", raising=False)
    monkeypatch.setenv("HIRO_HOME", "/nonexistent-hiro-home")
    with pytest.raises(CliError):
        cmd_run._check_times(a)


@pytest.mark.parametrize(
    "a",
    [
        {"kind": "hajime", "command": "new", "idol": IDOL, "times": 5, "support_set": 18, "memory_set": 19},
        {"kind": "hif", "command": "new", "mode": "main", "idol": IDOL, "times": 500},  # 不设上限
        {"kind": "hif", "command": "new", "mode": "qualify", "idol": IDOL, "times": 1},  # 1 局 = 不连跑
    ],
)
def test_check_times_accepts(monkeypatch, a):
    monkeypatch.delenv("HIRO_FORMATION_PLAN", raising=False)
    monkeypatch.setenv("HIRO_HOME", "/nonexistent-hiro-home")
    cmd_run._check_times(a)


def test_summary_shows_times_and_round():
    s = jobs.KINDS["hajime"].summary
    assert "连跑 3 局" in s(HAJIME)
    assert "第 2/3 局" in s({**HAJIME, "round": 2})
    assert "局" not in s({**HAJIME, "times": None})
    assert "连跑 2 局" in jobs.KINDS["hif"].summary(QUAL)
    main = jobs.chain_main_params("hif", {**QUAL, "round": 2}, 0, "running")
    assert "第 2/2 局" in jobs.KINDS["hif"].summary(main)  # 接着开的本战：局数看带着的选拔参数


def test_service_starts_next_round_after_job_has_ended(monkeypatch):
    from hiro.cli import service

    started, threads = [], []
    monkeypatch.setattr(
        service.threading,
        "Thread",
        lambda target, args=(), daemon=None: NS(start=lambda: threads.append((target, args))),
    )
    svc = object.__new__(service.Manager)
    svc._exited_report = lambda job: None
    svc.home = Path("nowhere")
    svc.start = lambda kind, params, llm_env=None: started.append((kind, params, llm_env)) or {"ok": True}
    job = NS(kind=NS(name="hajime"), params=HAJIME, exit_code=0, state="running", _llm_env={}, id="j1",
             stop_requested=False, emit=lambda *a, **k: None)  # fmt: skip
    svc._exited(job)
    chain = [t for t in threads if t[0] == svc._chain_next]
    assert len(chain) == 1 and started == []
    job.state = "done"
    chain[0][0](*chain[0][1])
    assert started == [("hajime", jobs.repeat_params("hajime", HAJIME, 0, "running"), {})]

    started.clear()
    job.state = "stopped"  # 收尾那几秒里点了停止：不开
    chain[0][0](*chain[0][1])
    assert started == []

    job.state, job.stop_requested = "done", True  # 进程已退出、还在收尾时点了停止：任务照样记 done，也不开
    chain[0][0](*chain[0][1])
    assert started == []


def test_stop_after_process_exit_is_remembered(tmp_path):
    """进程已退出、还没写结束状态时点停止：接口照旧返回 False（没有进程可停），但记下停止请求；结束后再点不记。"""
    from hiro.cli.jobs import KINDS, Job

    job = Job(tmp_path, KINDS["selftest"], {})
    job.proc = NS(poll=lambda: 0)
    assert job.request_stop() is False and job.stop_requested and job.state != "stopping"
    job.stop_requested = False
    with job._end_lock:
        job._finish(0, [], [])
    assert job.request_stop() is False and not job.stop_requested
