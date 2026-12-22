from types import SimpleNamespace as NS

from hiro.cli import cmd_run, jobs
from hiro.loop.errors import ResumeBlocked
from hiro.runtime import tops_play

import pytest


@pytest.mark.parametrize("retry", [False, True])
def test_tops_confirmation_and_launch(run_cli, tmp_path, monkeypatch, retry):
    calls = []
    monkeypatch.setattr(cmd_run, "exam_algo_problem", lambda: None)
    monkeypatch.setattr(cmd_run.client, "data", lambda op, data: calls.append((op, data)) or {})
    flags = ["--max-runs", "3", "--tops-retry"] if retry else []
    code, env = run_cli("run", "start", "tops", *flags)
    assert code == 3 and not calls
    pending = env["data"]["pending"]
    assert pending["access"] == "all" and ("再挑战券" in pending["summary"]) == retry
    assert run_cli("confirm", pending["id"])[0] == 0
    ((op, data),) = calls
    assert op == "start" and data["kind"] == "tops"
    job_dir = tmp_path / "jobs" / "job-1"
    argv = jobs.KINDS["tops"].argv(data["params"], job_dir)
    captured = []
    monkeypatch.setattr(tops_play, "run", lambda args: captured.append(args) or 0)
    tops_play.main(argv[argv.index("hiro.runtime.tops_play") + 1 :])
    (args,) = captured
    assert args.desktop and args.trace == job_dir.name and args.scratch_dir == str(job_dir / "tops")
    assert args.max_runs == (3 if retry else 1) and args.tops_retry == retry


@pytest.mark.parametrize(
    "flags",
    [
        ["tops", "--max-runs", "0"],
        ["tops", "--max-runs", "11"],
        ["tops", "--command", "resume"],
        ["daily", "--tops-retry"],
    ],
)
def test_tops_invalid_settings(run_cli, flags):
    code, env = run_cli("run", "start", *flags)
    assert code == 2 and env["error"]["code"] == "bad_args"


def test_tops_desktop_guard_and_limit(tmp_path):
    game = tops_play.TopsPlay(None, scratch_dir=tmp_path, desktop=True, allow_retry=False, max_runs=1)
    taps = []
    rt = NS(device=NS(tap=lambda *xy: taps.append(xy)))
    hit = NS(fields={})
    assert game.state.section == 1
    for action in [game.on_resume, game.on_prep_2, game.on_prep_3]:
        with pytest.raises(ResumeBlocked):
            action(rt, None, hit)
    with pytest.raises(ResumeBlocked):
        game.handlers()["TOPS_EXAM"](rt, None, hit)
    assert not taps
    game.on_prep_2(rt, None, NS(fields={"formation_no": 2}))
    with pytest.raises(ResumeBlocked):
        game.on_prep_3(rt, None, NS(fields={"has_garakuta": True}))
    game.on_prep_3(rt, None, NS(fields={"has_garakuta": True, "has_20388": True}))
    assert game.state.run_no == 1
    game.on_retry_ticket_confirm(rt, None, NS(fields={"has_free_retry": True, "cancel": (3, 5)}))
    assert taps[-1] == (3, 5)
    assert game.on_final_result(rt, None, NS(fields={"grade": 10})) == tops_play.END
    assert game.finished and game.runs_done == 1 and len(taps) == 3


def test_tops_multiple_runs_and_progress(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(tops_play.progress, "report", lambda text, page: events.append((text, page)))
    game = tops_play.TopsPlay(None, scratch_dir=tmp_path, desktop=True, max_runs=2)
    handlers = game.handlers()
    rt = NS(device=NS(tap=lambda *xy: None))
    for n in (1, 2):
        handlers["TOPS_PREP_2"](rt, None, NS(fields={"formation_no": 2}))
        handlers["TOPS_PREP_3"](rt, None, NS(fields={"has_garakuta": True, "has_20388": True}))
        assert game.state.run_no == n
        game.state.section = 6
        handlers["TOPS_EXAM_BRIEFING"](rt, None, NS(fields={}))
        assert events[-1] == (f"第 {n}/2 局 · 第 6 关", "TOPS_EXAM_BRIEFING")
        handlers["TOPS_FINAL_RESULT"](rt, None, NS(fields={"grade": 6, "total_score": 115157}))
        assert events[-1] == (f"第 {n}/2 局 · 6 级 · 115,157 分", "TOPS_FINAL_RESULT")
        assert game.finished == (n == 2)
