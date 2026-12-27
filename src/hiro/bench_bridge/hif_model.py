"""H.I.F 专用的 UINet 权重「薯ki」：UINet 2.2 用 H.I.F 考试题后训练得到，只在 H.I.F 选拔 / 本战用，别的模式照旧用 UINet 2.1。

- 文件：公开模型仓库 bjan1234/shuki-gakumas-model，按 tag 下载、核对 sha256，存在 bench 缓存目录。onnxruntime 1.14 能直接读，不用转换。
  文件名不用 gkms_uinet- 开头：旧版本程序清理缓存时会删掉所有它不认识的 gkms_uinet-*。
- 拿不到、加载不了或某一步出错：用 UINet 2.1 出牌，记 outcome.degraded，不掉到规则。
- HIRO_HIF_MODEL：0 / off = H.I.F 也用 UINet 2.1；写文件路径 = 用那个模型文件；没设 / 1 / on = 薯ki。
- 自己指定了模型（GKMS_UINET_MODEL、HIRO_BENCH_ALGO 里的 model=）或换了别的算法时不接管。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from hiro import outcome
from hiro.bench_bridge import DEFAULT_ALGO, algo_spec, cache_dir, enabled, permits_uinet

logger = logging.getLogger(__name__)

TAG = "v1.0"
MODEL_URL = f"https://raw.githubusercontent.com/bjan1234/shuki-gakumas-model/{TAG}/model/shuki_uinet.onnx"
MODEL_SHA256 = "3e6d6e97e8a249da23862521f8d7965b0e48396151f515f27319601674220a58"
TITLE = f"薯ki {TAG}"
ENV = "HIRO_HIF_MODEL"
FETCH_TIMEOUT_S = 30  # 这么久收不到数据算断网
START_LIMIT_S = 180  # 开局时下载最多等这么久，还没下完这一局用 UINet 2.1；setup 命令不限时


def is_hif(label: str | None) -> bool:
    """考试标签是不是 H.I.F 的（选拔 qualify-N、本战 r1 / r2）。"""
    base = str(label or "").split("#", 1)[0].lower()
    return base in ("r1", "r2") or base.startswith("qualify-")


def wanted() -> bool:
    """H.I.F 场次要不要换成专用模型。"""
    spec = algo_spec()
    return (
        enabled()
        and permits_uinet(spec)
        and spec.partition(":")[0] == DEFAULT_ALGO
        and "model=" not in spec
        and not os.environ.get("GKMS_UINET_MODEL")
        and _env().lower() not in ("0", "off", "false", "no")
    )


def _env() -> str:
    v = (os.environ.get(ENV) or "").strip()
    return "" if v.lower() in ("1", "on", "true", "yes") else v


def custom() -> bool:
    """用的是自己指定的文件（不是固定版本的薯ki）。"""
    return bool(_env())


def model_name() -> str:
    return os.path.basename(_env()) if custom() else TITLE


def ensure_model(download: bool = True, *, pinned: bool = False, limit: float | None = None) -> Path:
    """模型文件（没有就下载，最多 limit 秒）。pinned：不看 HIRO_HIF_MODEL，一定是薯ki。"""
    from hiro.bench_bridge.advisor import _sha256, fetch_model

    if custom() and not pinned:
        p = Path(_env()).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"{ENV} 指向的文件不存在：{p}")
        return p
    p = cache_dir() / f"shuki_uinet-{TAG}.onnx"
    if not (p.is_file() and _sha256(p) == MODEL_SHA256):
        if not download:
            raise FileNotFoundError(f"没有 H.I.F 出牌模型（{p}）；运行 python -m hiro.bench_bridge setup 下载")
        fetch_model(MODEL_URL, MODEL_SHA256, p, f"H.I.F 出牌模型 {TITLE}", timeout=FETCH_TIMEOUT_S, limit=limit)
    for old in cache_dir().glob("shuki_uinet-*.onnx"):
        if old != p:
            try:
                old.unlink(missing_ok=True)
            except OSError as e:  # 别的进程还开着旧版本：下次再清，不影响用新的
                logger.info("旧模型 %s 清不掉：%s", old.name, e)
    return p


def batch_logits(policy: Any, obs: list[dict]) -> list[list[float]]:
    """gkms_uinet 的 Policy 一次算一批 UIObs，返回每个局面各合法动作的 logit。"""
    import numpy as np  # type: ignore[import-not-found]

    xs = [policy.encode(o, policy.f) for o in obs]
    feed = {}
    for k in policy.inputs:
        arr = [x[k] for x in xs]
        shape = [max(a.shape[d] for a in arr) for d in range(1, arr[0].ndim)]
        # 补齐：a_tok 的 −2 是「没有对应的牌」，其余补 0（掩码也是 0）
        y = np.full([len(arr), *shape], -2 if k == "a_tok" else 0, arr[0].dtype)
        for i, a in enumerate(arr):
            y[(i, *(slice(0, n) for n in a.shape[1:]))] = a[0]
        feed[k] = y
    out = policy.sess.run(["logit"], feed)[0]
    return [[float(v) for v in row[: len(o["legal"])]] for row, o in zip(out, obs)]


def load(*, download: bool = True, pinned: bool = False):
    """加载专用模型（保留 HIRO_BENCH_ALGO 里写的别的参数，如 threads=2）。"""
    from hiro.bench_bridge.advisor import load_algo

    name, _, rest = algo_spec().partition(":")
    model = f"model={ensure_model(download, pinned=pinned)}"
    return load_algo(f"{name}:{rest},{model}" if rest else f"{name}:{model}")


class HifAlgo:
    """H.I.F 场次的算法：先用专用模型，加载不了或这一步出错就用 UINet 2.1（写明原因）。"""

    name = DEFAULT_ALGO
    needs_gkms = True
    sees_seed = privileged = False  # bench 裁判要这两项声明：只看画面

    def __init__(self, main: Any, backup: Any, why: str = ""):
        self.main, self.backup, self.load_error = main, backup, why
        self.label = ""  # 哪一场（降级记录用）
        self.why = why  # 最近一步没用上专用模型的原因；空 = 用上了

    @property
    def title(self) -> str:
        """最近一步用的是哪个模型（写进出牌理由）。"""
        if self.why:
            return f"{self.name} 2.1（{model_name()} 没用上：{self.why}）"
        return f"{self.name} {model_name()}"

    def begin(self, ctx) -> None:
        for algo in (self.main, self.backup):
            if algo is not None:
                algo.begin(ctx)

    def decide(self, ctx):
        if self.main is not None:
            try:
                out = self.main.decide(ctx)
                self.why = ""
                return out
            except Exception as e:  # noqa: BLE001  专用模型这一步不行：用 2.1；2.1 也没有就交给规则
                if self.backup is None:
                    raise
                self.why = f"{type(e).__name__}: {e}"
                outcome.degraded("H.I.F 出牌模型", self.why, fallback="UINet 2.1", where=self.label or None)
        return self.backup.decide(ctx)


def build(backup: Any) -> Any:
    """专用模型 + 退路 → 这一局 H.I.F 用的算法；两个都没有时返回 None。"""
    from hiro.bench_bridge.resident import connect

    try:
        ensure_model(limit=START_LIMIT_S)  # 常驻进程不联网，文件要先备好
        main = connect(hif=True)
        if main is not None and not main.warm():
            # 不算降级：在当前任务里加载同一个模型，只是开局慢几秒
            logger.info("后台服务没准备好 H.I.F 模型（可能还是更新前的版本，重启后生效），在当前任务里加载")
            main = None
        main = main or load()
        logger.info("H.I.F 考试出牌：%s", ensure_model(download=False).name)
        return HifAlgo(main, backup)
    except Exception as e:  # noqa: BLE001  下载 / 校验 / 加载失败
        why = f"{type(e).__name__}: {e}"
        logger.warning("H.I.F 出牌模型加载失败：%s", why)
        if backup is None:
            return None  # 2.1 也没有：__init__ 已经记过用规则
        outcome.degraded("H.I.F 出牌模型", f"加载失败：{why}", fallback="UINet 2.1")
        return HifAlgo(None, backup, why)
