"""续打接上一段：调用方给的偶像卡和上一个没打完的任务不是同一张时，不接（12-10 审查）。

助手「接着打」12-10 起必带 --idol。游戏里手动开了别的偶像（12-09：上一段是广，游戏里是千奈），
要是还把 trace 接到广那局的基名后面，hif.Core 会从广的 trace 读回考完的场数、本战上下文，偶像对了局面却是别人的。"""

import json
import time

from hiro.cli import jobs

HIRO = "i_card-skin-shro-3-007"
CHINA = "i_card-skin-kcna-3-019"


def _prev_job(tmp_path, idol):
    jd = jobs.jobs_dir(tmp_path) / "20261208-120000-ab12"
    jd.mkdir(parents=True)
    prev = {"id": jd.name, "kind": "hif", "params": {"idol": idol, "mode": "qualify"}, "state": "stopped",
            "ended_at": time.time()}  # fmt: skip
    (jd / "job.json").write_text(json.dumps(prev), encoding="utf-8")
    traces = tmp_path / "work" / "traces"
    (traces / jd.name).mkdir(parents=True)
    return jd.name, traces


def test_resume_chain_skips_other_idol(tmp_path):
    _, traces = _prev_job(tmp_path, HIRO)
    out = jobs.resume_chain(jobs.jobs_dir(tmp_path), traces, "hif", {"command": "resume", "idol": CHINA})
    assert out == {}


def test_resume_chain_same_idol_still_chains(tmp_path):
    base, traces = _prev_job(tmp_path, HIRO)
    out = jobs.resume_chain(jobs.jobs_dir(tmp_path), traces, "hif", {"command": "resume", "idol": HIRO})
    assert out == {"trace": f"{base}-r1"}


def test_resume_titles_name_the_idol(tmp_path, monkeypatch):
    """接着打的任务标题带偶像名（12-10：原来只写「继续 H.I.F 培育」，看不出这局打的是谁）。
    偶像名来自资料库：在临时 HIRO_HOME 里写一份最小的，不读开发机缓存、不下载。"""
    monkeypatch.setenv("HIRO_HOME", str(tmp_path))
    cat = tmp_path / "catalog"
    cat.mkdir()
    zh = {"idols": {CHINA.replace("i_card-skin-", "i_card-"): {"name": "测试千奈"}}}
    (cat / "catalog.zh.json").write_text(json.dumps(zh, ensure_ascii=False), encoding="utf-8")
    name = jobs.idol_name(CHINA)
    assert name == "测试千奈"
    hif = jobs._hif_summary({"command": "resume", "idol": CHINA, "mode": "main"})
    assert hif.startswith("继续 H.I.F 培育") and name in hif
    assert "活动模式" not in hif
    assert jobs._hif_summary({"command": "resume"}) == "继续 H.I.F 培育"
    hajime = jobs.KINDS["hajime"].summary({"command": "resume", "idol": CHINA})
    assert hajime.startswith("继续 ") and name in hajime
