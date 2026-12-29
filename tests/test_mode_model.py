"""按模式换出牌模型（hiro.bench_bridge.mode_model）：H.I.F 用薯ki（本战照旧先搜索），N.I.A / 初 用 UINet 2.2，拿不到时用 UINet 2.1。"""

import hashlib
import io
from types import SimpleNamespace

from hiro.bench_bridge import advisor as A
from hiro.bench_bridge import mode_model as M
from hiro.bench_bridge import resident as R
from hiro.brain.state import CAMPUS_HIRO

import pytest

pytestmark = pytest.mark.bench_on
H, N = M.HIF, M.NIA_HAJIME
both = pytest.mark.parametrize("m", [H, N], ids=["hif", "nia_hajime"])


class _Algo:
    sees_seed = privileged = False

    def __init__(self, name, fail=False):
        self.name, self.fail, self.calls = name, fail, 0

    def begin(self, ctx):
        pass

    def decide(self, ctx):
        self.calls += 1
        if self.fail:
            raise RuntimeError("坏了")
        return SimpleNamespace(action=("end",), meta={"by": self.name})


@pytest.fixture()
def degraded(monkeypatch):
    seen = []
    monkeypatch.setattr("hiro.outcome.degraded", lambda what, why, **kw: seen.append((what, why, kw)))
    return seen


@pytest.fixture()
def models(monkeypatch, tmp_path, degraded):
    """模型都换成假的：load_algo 按 spec 里的 model= 分。"""
    for k in ("HIRO_HIF_MODEL", "HIRO_NIA_HAJIME_MODEL", "GKMS_UINET_MODEL", "HIRO_BENCH_ALGO", "HIRO_UINET", "HIRO_UINET_RESIDENT",
              "HIRO_EXAM_SEARCH_HAJIME", "HIRO_EXAM_SEARCH_NIA", "HIRO_EXAM_SEARCH_HIF", "HIRO_EXAM_SEARCH_ALGO",
              "HIRO_TOWER_ALGO"):  # fmt: skip
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HIRO_BENCH_CACHE", str(tmp_path))
    m = SimpleNamespace(old=_Algo("2.1"), new=_Algo("shuki"), n22=_Algo("2.2"), search=_Algo("search"), specs=[])

    def load(spec=None, **_kw):
        m.specs.append(spec)
        if spec and spec.startswith("hiro.search"):
            return m.search
        return m.new if "shuki" in (spec or "") else m.n22 if "uinet22" in (spec or "") else m.old

    monkeypatch.setattr(A, "load_algo", load)
    monkeypatch.setattr(H, "ensure_model", lambda download=True, **_kw: tmp_path / "shuki.onnx")
    monkeypatch.setattr(N, "ensure_model", lambda download=True, **_kw: tmp_path / "uinet22.onnx")
    return m


def _start(adv, label):
    adv.on_round_start(1, {"exam": label, "deck": [("p_card-a", 0)]})
    return adv


def _ask(adv):
    return adv.algo.decide(SimpleNamespace(obs={})).meta["by"]


@pytest.mark.parametrize("label", ["qualify-1", "qualify-2", "qualify-3#x", "r1", "r2", "R1"])
def test_hif_rounds_use_the_hif_model(models, label):
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), label)
    assert _ask(adv) == "shuki"
    assert not adv.algo.sees_seed and not adv.algo.privileged
    assert adv.round_algo is adv.algo and adv.round_name == f"uinet {H.title}"


@pytest.mark.parametrize(
    "label",
    ["nia-mid1", "nia-mid2#audition-3", "nia-final", "NIA-final", "hajime-mid1", "hajime-final", "hajime-lesson",
     "hajime-lesson-vo", "hajime-lesson-da-sp#lesson-2", "hajime-lesson-vi-hard"],
)  # fmt: skip
def test_nia_and_hajime_rounds_use_uinet22(models, monkeypatch, label):
    monkeypatch.setenv("HIRO_EXAM_SEARCH_HAJIME", "0")
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), label)
    assert _ask(adv) == "2.2" and adv.round_algo is adv.algo and adv.round_name == "uinet 2.2"
    assert not any("shuki" in (s or "") for s in models.specs)


@pytest.mark.parametrize("label", ["tower-3", "lesson-1", "", None])
def test_other_rounds_never_touch_it(models, label):
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), label)
    assert adv.algo is models.old and not any("model=" in (s or "") for s in models.specs)


def test_switches_back_after_a_hif_round_and_loads_once(models):
    adv = A.BenchAdvisor(CAMPUS_HIRO)
    adv.prepare_model(H)
    for label, by in (
        ("r1", "shuki"),
        ("nia-mid1", "2.2"),
        ("tower-1", "2.1"),
        ("hajime-final", "2.2"),
        ("r2", "shuki"),
    ):
        assert _ask(_start(adv, label)) == by
    assert sum("model=" in (s or "") for s in models.specs) == 2


def test_main_rounds_still_search_first(models, monkeypatch):
    """SearchAdvisor 看到 round_algo 不是 self.algo 就直接交给它、不搜：换模型不能走那条路。"""
    from hiro.contracts import Action, Decision
    from hiro.search import advisor as S

    monkeypatch.setattr(A.BenchAdvisor, "decide", lambda self, *a, **k: Decision(Action.skip(), "退回", "bench", None))
    monkeypatch.setattr(S, "_rs", lambda: object())
    adv = _start(S.SearchAdvisor(CAMPUS_HIRO), "r1")
    d = adv.decide(SimpleNamespace(sim_game=None), None, None, [])
    assert any("搜索没用上" in w for w in d.warnings)  # 进了搜索那条路（这里没有引擎局面才退回）


def test_qualify_search_falls_back_to_the_hif_model(models, monkeypatch):
    monkeypatch.setenv("HIRO_EXAM_SEARCH_HIF", "all")
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), "qualify-3")
    assert adv.round_algo is models.search and _ask(adv) == "shuki"


@pytest.mark.parametrize(
    "env",
    [{"HIRO_HIF_MODEL": "0"}, {"HIRO_HIF_MODEL": "off"}, {"GKMS_UINET_MODEL": "x.onnx"}, {"HIRO_BENCH_ALGO": "my:Cls"}],
)
def test_opt_out(models, monkeypatch, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert _start(A.BenchAdvisor(CAMPUS_HIRO), "r1").algo is models.old


def test_uinet_switched_off_in_settings(models, monkeypatch):
    monkeypatch.setenv("HIRO_UINET", "0")
    assert _start(A.BenchAdvisor(CAMPUS_HIRO), "r1").algo is None and not models.specs


def test_keeps_other_algo_arguments(models, monkeypatch):
    monkeypatch.setenv("HIRO_BENCH_ALGO", "uinet:threads=2")
    _start(A.BenchAdvisor(CAMPUS_HIRO), "r1")
    assert models.specs[-1].startswith("uinet:threads=2,model=")


def test_unavailable_model_uses_21_and_is_reported(models, monkeypatch, degraded):
    def boom(download=True, **_kw):
        raise OSError("断网")

    monkeypatch.setattr(H, "ensure_model", boom)
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), "qualify-1")
    assert _ask(adv) == "2.1" and "断网" in adv.round_name and adv.round_name.startswith("uinet 2.1")
    _start(adv, "qualify-2")
    assert [(w, kw["fallback"]) for w, _, kw in degraded] == [("H.I.F 出牌模型", "UINet 2.1")]  # 一局只报一次


def test_step_error_uses_21_for_that_step_only(models, degraded):
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), "qualify-1")
    models.new.fail = True
    assert _ask(adv) == "2.1" and adv._algo_name().startswith("uinet 2.1")
    models.new.fail = False
    assert _ask(adv) == "shuki" and adv._algo_name() == f"uinet {H.title}"
    assert len(degraded) == 1 and degraded[0][2]["where"] == "qualify-1"


def test_works_without_21(models, monkeypatch):
    load = A.load_algo

    def only_new(spec=None, **kw):
        if "model=" not in (spec or ""):
            raise OSError("2.1 下不到")
        return load(spec)

    monkeypatch.setattr(A, "load_algo", only_new)
    adv = A.BenchAdvisor(CAMPUS_HIRO)
    assert _ask(_start(adv, "r1")) == "shuki"
    assert _ask(_start(adv, "nia-mid1")) == "2.2"
    assert _start(adv, "tower-1").algo is None


# ---------------------------------------------------------------- 下载和缓存
def _serve(monkeypatch, data):
    calls = []

    def urlopen(url, timeout=None):
        calls.append(url)
        return io.BytesIO(data)

    monkeypatch.setattr(A.urllib.request, "urlopen", urlopen)
    return calls


def test_download_checks_hash_and_caches(monkeypatch, tmp_path):
    monkeypatch.delenv("HIRO_HIF_MODEL")
    monkeypatch.setenv("HIRO_BENCH_CACHE", str(tmp_path))
    with pytest.raises(FileNotFoundError):
        H.ensure_model(download=False)
    calls = _serve(monkeypatch, b"bad")
    with pytest.raises(ValueError, match="校验失败"):
        H.ensure_model()
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(H, "sha256", hashlib.sha256(b"good").hexdigest())
    calls = _serve(monkeypatch, b"good")
    p = H.ensure_model()
    assert H.ensure_model(download=False) == p and calls == [H.url]
    p.write_bytes(b"broken")  # 文件坏了：重下
    assert H.ensure_model().read_bytes() == b"good"


def test_two_models_do_not_delete_each_other(monkeypatch, tmp_path):
    monkeypatch.delenv("HIRO_HIF_MODEL")
    monkeypatch.delenv("GKMS_UINET_MODEL", raising=False)
    monkeypatch.setenv("HIRO_BENCH_CACHE", str(tmp_path))
    monkeypatch.setattr(A, "_ort_reads_ir10", lambda: False)
    monkeypatch.setattr(H, "sha256", hashlib.sha256(b"good").hexdigest())
    old = tmp_path / f"gkms_uinet-{A.UINET_COMMIT[:12]}-opset18.onnx"
    old.write_bytes(b"2.1")
    stale = tmp_path / "shuki_uinet-v0.9.onnx"
    stale.write_bytes(b"old")
    _serve(monkeypatch, b"good")
    new = H.ensure_model()
    assert A.ensure_model(download=False) == old
    assert new.is_file() and old.is_file() and not stale.exists()


def test_custom_file(monkeypatch, tmp_path):
    f = tmp_path / "mine.onnx"
    monkeypatch.setenv("HIRO_HIF_MODEL", str(f))
    with pytest.raises(FileNotFoundError):
        H.ensure_model()
    f.write_bytes(b"x")
    assert H.ensure_model() == f and M.ModeAlgo(H, None, None).title == "uinet mine.onnx"
    monkeypatch.setenv("HIRO_UINET_RESIDENT", "1")
    monkeypatch.setattr(R, "ready", lambda **kw: 1)
    assert R.connect(H) is None and R.connect() is not None  # 后台服务不知道自选文件


# ---------------------------------------------------------------- 常驻进程
@pytest.mark.parametrize("sha,by", [(H.sha256, "resident"), (None, "shuki"), ("别的版本", "shuki")])
def test_resident_answer_must_come_from_the_hif_model(models, monkeypatch, degraded, sha, by):
    pytest.importorskip("gkbench")
    sent = []

    def post(path, body, timeout):
        sent.append(body)
        return {"action": ["end"], "meta": {"by": "resident"}, **({"model": sha} if sha else {})}

    monkeypatch.setattr(R.client, "post_if_running", post)
    assert R.RemoteUINet(3, H).decide(SimpleNamespace(obs={})).meta["by"] == by
    assert sent == [{"generation": 3, "obs": {}, "model": "hif"}] and bool(degraded) == (by != "resident")
    assert R.RemoteUINet(3).decide(SimpleNamespace(obs={})).meta["by"] == "resident" and "model" not in sent[-1]


def test_resident_process_loads_hif_model_on_first_use(models, monkeypatch):
    monkeypatch.setattr(R, "_algo", models.old)
    monkeypatch.setattr(R, "_mode_algos", {})
    assert R._decide({}) == {"action": ("end",), "meta": {"by": "2.1"}} and models.specs == []
    assert R._decide({"v": 2}, "hif") == {"action": ("end",), "meta": {"by": "shuki"}, "model": H.sha256}
    R._decide({"v": 2}, "hif")
    assert len(models.specs) == 1


@pytest.mark.parametrize("reply,by", [({"model": H.sha256}, "remote"), ({"error": "KeyError"}, "shuki"), ({}, "shuki")])
def test_resident_loads_the_model_before_the_exam(models, monkeypatch, reply, by):
    sent = []
    monkeypatch.setenv("HIRO_UINET_RESIDENT", "1")
    monkeypatch.setattr(R, "ready", lambda **kw: 7)
    monkeypatch.setattr(R.client, "post_if_running", lambda path, body, timeout: sent.append(body) or reply)
    main = H.build(models.old).main
    assert sent == [{"generation": 7, "obs": {}, "model": "hif"}]
    assert isinstance(main, R.RemoteUINet) if by == "remote" else main is models.new


def test_resident_process_ignores_its_own_env(monkeypatch, tmp_path):
    """后台服务和任务的环境可能不同：它报的是薯ki 的 sha256，加载的也必须是薯ki。"""
    monkeypatch.setenv("HIRO_BENCH_CACHE", str(tmp_path))
    monkeypatch.setenv("HIRO_HIF_MODEL", str(tmp_path / "other.onnx"))
    monkeypatch.setattr(H, "sha256", hashlib.sha256(b"good").hexdigest())
    monkeypatch.setattr(R, "_algo", object())
    monkeypatch.setattr(R, "_mode_algos", {})
    (tmp_path / f"shuki_uinet-{M.SHUKI_TAG}.onnx").write_bytes(b"good")
    specs = []
    monkeypatch.setattr(A, "load_algo", lambda spec: specs.append(spec) or _Algo("shuki"))
    assert R._decide({}, "hif") == {"model": H.sha256}
    assert specs[0].endswith(f"shuki_uinet-{M.SHUKI_TAG}.onnx")


def test_resident_request_reaches_the_process_with_hif(monkeypatch, tmp_path):
    """HTTP 接口把 hif 传给常驻进程。"""
    import json
    import threading
    import urllib.request

    from hiro.cli.service import make_server

    got = []
    monkeypatch.setattr(R.ResidentUINet, "decide", lambda self, g, obs, model=None: got.append((g, obs, model)) or {})
    srv, token = make_server(tmp_path)
    worker = threading.Thread(target=srv.serve_forever, daemon=True)
    worker.start()
    try:
        for body in ({"generation": 1, "obs": {}, "model": "hif"}, {"generation": 1, "obs": {}}):
            req = urllib.request.Request(  # noqa: S310 仅本机测试服务
                f"http://127.0.0.1:{srv.server_port}/exam/uinet/decide",
                data=json.dumps(body).encode(),
                headers={"X-Hiro-Token": token},
            )
            urllib.request.urlopen(req, timeout=5).close()  # noqa: S310 仅本机测试服务
    finally:
        srv.shutdown()
        worker.join()
        srv.server_close()
    assert got == [(1, {}, "hif"), (1, {}, None)]


def test_slow_download_stops_at_the_limit(monkeypatch, tmp_path):
    clock = iter(range(0, 10_000, 7))
    monkeypatch.setattr(A, "time", SimpleNamespace(monotonic=lambda: next(clock)))

    class Slow(io.BytesIO):
        def read1(self, n=-1):
            return b"x"  # 一直有数据，永远下不完

    monkeypatch.setattr(A.urllib.request, "urlopen", lambda url, timeout=None: Slow())
    with pytest.raises(TimeoutError, match="下载太慢"):
        A.fetch_model("u", "0", tmp_path / "m.onnx", "模型", limit=60)
    assert not list(tmp_path.iterdir())


def test_locked_old_version_does_not_block_the_new_one(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.delenv("HIRO_HIF_MODEL")
    monkeypatch.setenv("HIRO_BENCH_CACHE", str(tmp_path))
    monkeypatch.setattr(H, "sha256", hashlib.sha256(b"good").hexdigest())
    new = tmp_path / f"shuki_uinet-{M.SHUKI_TAG}.onnx"
    new.write_bytes(b"good")
    (tmp_path / "shuki_uinet-v0.9.onnx").write_bytes(b"old")

    def locked(self, missing_ok=False):
        raise PermissionError("占用")

    monkeypatch.setattr(Path, "unlink", locked)
    assert H.ensure_model() == new


@pytest.mark.parametrize("on", ["1", "on", "True"])
def test_env_on_means_the_default_model(monkeypatch, on):
    monkeypatch.setenv("HIRO_HIF_MODEL", on)
    assert not H.custom() and H.model_name() == H.title


def test_custom_model_is_named_when_it_fails(monkeypatch):
    monkeypatch.setenv("HIRO_HIF_MODEL", "C:/x/mine.onnx")
    title = M.ModeAlgo(H, None, _Algo("2.1"), "坏").title
    assert "mine.onnx 没用上" in title.replace("C:/x/", "") and "薯ki" not in title


@both
@pytest.mark.parametrize("ok", [True, False])
def test_setup_and_check_commands(models, monkeypatch, capsys, m, ok):
    from hiro.bench_bridge import __main__ as main

    models.old.describe = lambda: "2.1"
    seen = []

    def ensure(download=True, **_kw):
        seen.append(download)
        if not ok:
            raise OSError("断网")
        return "shuki.onnx"

    monkeypatch.setattr(m, "ensure_model", ensure)
    assert main.main(["setup"]) == 0 and main.main(["check"]) == 0 and seen == [True, False]
    assert (f"{m.modes} 出牌模型可用" if ok else f"{m.modes} 用 UINet 2.1 出牌") in capsys.readouterr().out


# ---------------------------------------------------------------- 开局准备：只有 H.I.F
def test_only_the_hif_run_prepares_the_model(models, monkeypatch, tmp_path):
    """初 / N.I.A 是 HifCore 的子类，偶像之路直接建 HifCore：建 core 本身不能碰 H.I.F 模型，由 H.I.F 的 play.build 准备。"""
    from hiro.contracts import TraceWriter
    from hiro.loop.session import Session
    from hiro.produce import hif
    from hiro.runtime import play

    tried = []
    monkeypatch.setattr(A.BenchAdvisor, "prepare_model", lambda self, m: tried.append(m))
    monkeypatch.setattr(hif.HifCore, "session", Session(TraceWriter(name="t", root=tmp_path)), raising=False)
    monkeypatch.setattr(hif.HifCore, "recorder", SimpleNamespace(dir=tmp_path, log=lambda *a, **k: None))
    monkeypatch.setattr(hif.HifCore, "use_llm", False)
    core = hif.HifCore(scenario="qualify", idol=None)  # 同 tower_play
    assert core.advisor is not None and not tried
    monkeypatch.setattr(hif, "HifCore", lambda **kw: core)
    args = SimpleNamespace(no_llm=True, llm=None, main_attr=None, exams_done=0, mode="qualify", idol=None)
    play.build(args, core.s, SimpleNamespace(name="x", screenshot=lambda: None))
    assert tried == [H]


@pytest.mark.parametrize("family", ["nia", "hajime"])
def test_nia_and_hajime_runs_prepare_uinet22_at_start(models, monkeypatch, tmp_path, family):
    """开局就备好，不拖到考试中途才下载；不碰薯ki。"""
    from hiro.contracts import TraceWriter
    from hiro.loop.session import Session
    from hiro.produce import hif
    from hiro.runtime.hajime import hajime_core
    from hiro.runtime.nia_sample import nia_core

    tried = []
    monkeypatch.setattr(A.BenchAdvisor, "prepare_model", lambda self, m: tried.append(m))
    monkeypatch.setattr(hif.HifCore, "session", Session(TraceWriter(name="t", root=tmp_path)), raising=False)
    monkeypatch.setattr(hif.HifCore, "recorder", SimpleNamespace(dir=tmp_path, log=lambda *a, **k: None))
    monkeypatch.setattr(hif.HifCore, "use_llm", False)
    Core = nia_core("produce-004") if family == "nia" else hajime_core("produce-001")
    core = Core(scenario="qualify", idol=None)
    assert core.advisor is not None and tried == [N]


# ---------------------------------------------------------------- N.I.A / 初：UINet 2.2
def test_hajime_search_steps_fall_back_to_uinet22(models):
    """初缺省先走 GNRPA：搜索是它，搜不了的那一步用 2.2。"""
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), "hajime-final")
    assert adv.round_algo is models.search and _ask(adv) == "2.2" and adv._algo_name() == "uinet 2.2"


@pytest.mark.parametrize(
    "env",
    [{"HIRO_NIA_HAJIME_MODEL": "0"}, {"HIRO_NIA_HAJIME_MODEL": "off"}, {"GKMS_UINET_MODEL": "x.onnx"},
     {"HIRO_BENCH_ALGO": "my:Cls"}, {"HIRO_BENCH_ALGO": "uinet:model=mine.onnx"}],
)  # fmt: skip
def test_nia_and_hajime_opt_out(models, monkeypatch, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    adv = A.BenchAdvisor(CAMPUS_HIRO)
    assert _start(adv, "nia-mid1").algo is models.old and _start(adv, "hajime-lesson-vo").algo is models.old


def test_the_two_switches_are_independent(models, monkeypatch):
    adv = A.BenchAdvisor(CAMPUS_HIRO)
    monkeypatch.setenv("HIRO_NIA_HAJIME_MODEL", "0")
    assert _ask(_start(adv, "r1")) == "shuki" and _ask(_start(adv, "nia-mid1")) == "2.1"
    adv = A.BenchAdvisor(CAMPUS_HIRO)
    monkeypatch.delenv("HIRO_NIA_HAJIME_MODEL")
    monkeypatch.setenv("HIRO_HIF_MODEL", "0")
    assert _ask(_start(adv, "r1")) == "2.1" and _ask(_start(adv, "nia-mid1")) == "2.2"


@pytest.mark.parametrize("where", ["ensure", "load"])
def test_unavailable_uinet22_uses_21_not_rules(models, monkeypatch, degraded, where):
    """下载 / 校验失败，或文件拿到了但加载不了。"""

    def boom(*_a, **_kw):
        raise OSError("断网")

    monkeypatch.setattr(N, "ensure_model" if where == "ensure" else "load", boom)
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), "nia-mid1")
    assert _ask(adv) == "2.1" and adv._algo_name() == "uinet 2.1（UINet 2.2 没用上：OSError: 断网）"
    _start(adv, "nia-mid2")
    assert [(w, kw["fallback"]) for w, _, kw in degraded] == [("N.I.A / 初 出牌模型", "UINet 2.1")]  # 一局只报一次


def test_uinet22_step_error_uses_21_for_that_step_only(models, degraded):
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), "nia-final")
    models.n22.fail = True
    assert _ask(adv) == "2.1"
    models.n22.fail = False
    assert _ask(adv) == "2.2" and adv._algo_name() == "uinet 2.2"
    assert [(w, kw["fallback"], kw["where"]) for w, _, kw in degraded] == [
        ("N.I.A / 初 出牌模型", "UINet 2.1", "nia-final")
    ]


def test_degraded_record_follows_the_corrected_round(models, degraded):
    """开场标签和画面对不上、按画面改了场次后，2.2 出错的记录写改过的场次。"""
    adv = _start(A.BenchAdvisor(CAMPUS_HIRO), "nia-mid1")
    adv._session = SimpleNamespace(
        state=SimpleNamespace(produce={}, exam={"pass_line": {"stage": "最終オーディション突破"}})
    )
    adv._check_round({})
    assert adv.label == "nia-final"
    models.n22.fail = True
    assert _ask(adv) == "2.1" and degraded[-1][2]["where"] == "nia-final"


def test_cleanup_keeps_every_model_in_use(monkeypatch, tmp_path):
    """清 2.1 旧缓存（删不认识的 gkms_uinet-*）碰不到 2.2 / 薯ki；准备 2.2 也不删 2.1（它是退路）和薯ki。"""
    for k in ("HIRO_HIF_MODEL", "HIRO_NIA_HAJIME_MODEL", "GKMS_UINET_MODEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HIRO_BENCH_CACHE", str(tmp_path))
    monkeypatch.setattr(A, "_ort_reads_ir10", lambda: False)
    for m in (H, N):
        monkeypatch.setattr(m, "sha256", hashlib.sha256(b"good").hexdigest())
    old = tmp_path / f"gkms_uinet-{A.UINET_COMMIT[:12]}-opset18.onnx"
    old.write_bytes(b"2.1")
    stale = [tmp_path / n for n in ("gkms_uinet-000000000000.onnx", "uinet22-000000000000.onnx")]
    for p in stale:
        p.write_bytes(b"old")
    _serve(monkeypatch, b"good")
    kept = [H.ensure_model(), N.ensure_model()]
    assert A.ensure_model(download=False) == old
    assert N.ensure_model(download=False) == kept[1] and H.ensure_model(download=False) == kept[0]
    assert all(p.is_file() for p in [old, *kept]) and not any(p.exists() for p in stale)
    assert not any(p.name.startswith("gkms_uinet-") for p in kept)  # 旧版本程序的清理也碰不到


def test_unknown_model_key_is_loaded_in_the_task(monkeypatch):
    """新任务连上不认识这个模型的后台服务：回空，任务自己加载。"""
    monkeypatch.setattr(R, "_algo", _Algo("2.1"))
    assert R._decide({"v": 2}, "以后的模型") == {}


@both
def test_each_model_is_kept_apart_in_the_resident(models, monkeypatch, m):
    monkeypatch.setattr(R, "_algo", models.old)
    monkeypatch.setattr(R, "_mode_algos", {})
    by = {"hif": "shuki", "nia_hajime": "2.2"}
    assert R._decide({}, m.key) == {"model": m.sha256}
    for k, name in by.items():
        out = R._decide({"v": 2}, k)
        assert out["meta"]["by"] == name and out["model"] == M.MODELS[k].sha256
