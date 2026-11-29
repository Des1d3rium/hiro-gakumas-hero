"""hiro plan slots：编成登记（用户 11-28）。"""

import json

from hiro.brain import formation_names as fn


def test_plan_slots_cli(run_cli, hiro_home):
    from hiro.cli import paths

    root = paths.plan_path(hiro_home).parent
    root.mkdir(parents=True, exist_ok=True)
    fn.record_written(root, "hif", "support", 18, {"idol": {"idol_card_id": "i_card-shro-3-007"}, "support": {"own": []}},
                      name="Hiro HIF Da", game_name=None)  # fmt: skip
    (root / "formation-slots.json").write_text(json.dumps({"hif": {"memory": [4]}}), encoding="utf-8")
    code, env = run_cli("plan", "slots", "--mode", "hif")
    assert code == 0, env
    d = env["data"]
    assert d["support"][0]["name"] == "Hiro HIF Da" and d["support"][0]["idol_name"]
    assert d["memory"] == [{"set": 4, "state": "program", "source": "program"}]


def test_write_formation_passes_name_and_rejects_bad(run_cli, hiro_home):
    from pathlib import Path

    from hiro.cli.jobs import KINDS

    k = KINDS["write-formation"]
    argv = k.argv({"scenario": "hif", "name": "Hiro HIF Da"}, Path("."))
    assert argv[-1] == "--name=Hiro HIF Da"
    assert (
        k.argv({"scenario": "hif", "name": "-x"}, Path("."))[-1] == "--name=-x"
    )  # 以 - 开头也是一个参数（CodeRabbit #213）
    assert "编成名改为「Hiro HIF Da」" in k.summary({"scenario": "hif", "name": "Hiro HIF Da"})
    assert "自动命名" in k.summary({"scenario": "hif"})
    import json

    hiro_home.mkdir(
        parents=True, exist_ok=True
    )  # 有方案、编成号齐全：拦下来只能是因为名字（11-28 review：原来没方案时 no_plan 也算过）
    plan = {"created": "2026-11-28 10:00:00", "idol": {"idol_card_id": "i_card-shro-3-007"},
            "support": {"set": 3}, "memory": {"set": 4}}  # fmt: skip
    (hiro_home / "formation-plan.json").write_text(json.dumps(plan), encoding="utf-8")
    _code, env = run_cli("run", "start", "write-formation", "--scenario", "hif", "--name", "広 HIF")
    assert env["ok"] is False and env["error"]["code"] == "bad_args" and "中文" in env["error"]["message"], env
    code, env = run_cli("run", "start", "write-formation", "--scenario", "hif", "--name", "Hiro HIF Da")
    assert code == 3 and env["data"]["pending"], env
