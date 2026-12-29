"""按模式换出牌模型：H.I.F 用「薯ki」，N.I.A / 初（考试和课程）用 UINet 2.2，其余（偶像之路的兜底等）照旧用 UINet 2.1。

- 薯ki：UINet 2.2 用 H.I.F 考试题后训练得到，公开仓库 bjan1234/shuki-gakumas-model，按 tag 下载。
- UINet 2.2：UINet 2.1（yuzeis/GKMSUINet）微调得到，公开仓库 yzhouwang/gkbench-baselines（MIT，附 yuzeis 的 MIT 声明），按提交号下载。
  2026-12-27 离线同题同牌序对 2.1：N.I.A 考试 +7.6%、初考试 +10.8%，初课程没有明确差别。
- 都核对 sha256，存在 bench 缓存目录。onnxruntime 1.14 能直接读，不用转换。
  文件名不能用 gkms_uinet- 开头：清理 2.1 旧缓存时会删掉所有不认识的 gkms_uinet-*（旧版本程序也一样）。
- 拿不到、加载不了或某一步出错：用 UINet 2.1 出牌，记 outcome.degraded，不掉到规则。
- 开关 HIRO_HIF_MODEL / HIRO_NIA_HAJIME_MODEL：0 / off = 这些模式也用 UINet 2.1；写文件路径 = 用那个模型文件；没设 / 1 / on = 专用模型。
- 自己指定了模型（GKMS_UINET_MODEL、HIRO_BENCH_ALGO 里的 model=）或换了别的算法时不接管。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hiro import outcome
from hiro.bench_bridge import DEFAULT_ALGO, algo_spec, cache_dir, enabled, permits_uinet

logger = logging.getLogger(__name__)

FETCH_TIMEOUT_S = 30  # 这么久收不到数据算断网
START_LIMIT_S = 180  # 开局时下载最多等这么久，还没下完这一局用 UINet 2.1；setup 命令不限时


def _is_hif(base: str) -> bool:
    """H.I.F：选拔 qualify-N、本战 r1 / r2。"""
    return base in ("r1", "r2") or base.startswith("qualify-")


def _is_nia_hajime(base: str) -> bool:
    """N.I.A 的试镜、初的考试和课程（nia-*、hajime-*）。"""
    return base.startswith(("nia", "hajime"))


@dataclass(eq=False)
class ModeModel:
    key: str  # 常驻进程按它找模型
    modes: str  # 给人看的模式名
    title: str  # 给人看的模型名
    url: str
    sha256: str
    file: str  # 缓存文件名，「<模型>-<版本>.onnx」；换版本时清掉同一模型的旧文件
    env: str
    matches: Callable[[str], bool]  # 场次标签（小写、去掉 # 后面）归不归它

    @property
    def what(self) -> str:
        return f"{self.modes} 出牌模型"

    def wanted(self) -> bool:
        """这些模式要不要换成专用模型。"""
        spec = algo_spec()
        return (
            enabled()
            and permits_uinet(spec)
            and spec.partition(":")[0] == DEFAULT_ALGO
            and "model=" not in spec
            and not os.environ.get("GKMS_UINET_MODEL")
            and self._env().lower() not in ("0", "off", "false", "no")
        )

    def _env(self) -> str:
        v = (os.environ.get(self.env) or "").strip()
        return "" if v.lower() in ("1", "on", "true", "yes") else v

    def custom(self) -> bool:
        """用的是自己指定的文件（不是固定版本的专用模型）。"""
        return bool(self._env())

    def model_name(self) -> str:
        return os.path.basename(self._env()) if self.custom() else self.title

    def ensure_model(self, download: bool = True, *, pinned: bool = False, limit: float | None = None) -> Path:
        """模型文件（没有就下载，最多 limit 秒）。pinned：不看环境变量，一定是固定版本。"""
        from hiro.bench_bridge.advisor import _sha256, fetch_model

        if self.custom() and not pinned:
            p = Path(self._env()).expanduser()
            if not p.is_file():
                raise FileNotFoundError(f"{self.env} 指向的文件不存在：{p}")
            return p
        p = cache_dir() / self.file
        if not (p.is_file() and _sha256(p) == self.sha256):
            if not download:
                raise FileNotFoundError(f"没有 {self.what}（{p}）；运行 python -m hiro.bench_bridge setup 下载")
            fetch_model(self.url, self.sha256, p, f"{self.what} {self.title}", timeout=FETCH_TIMEOUT_S, limit=limit)
        for old in cache_dir().glob(f"{self.file.partition('-')[0]}-*.onnx"):
            if old != p:
                try:
                    old.unlink(missing_ok=True)
                except OSError as e:  # 别的进程还开着旧版本：下次再清，不影响用新的
                    logger.info("旧模型 %s 清不掉：%s", old.name, e)
        return p

    def load(self, *, download: bool = True, pinned: bool = False):
        """加载专用模型（保留 HIRO_BENCH_ALGO 里写的别的参数，如 threads=2）。"""
        from hiro.bench_bridge.advisor import load_algo

        name, _, rest = algo_spec().partition(":")
        model = f"model={self.ensure_model(download, pinned=pinned)}"
        return load_algo(f"{name}:{rest},{model}" if rest else f"{name}:{model}")

    def build(self, backup: Any) -> Any:
        """专用模型 + 退路 → 这一局这些模式用的算法；两个都没有时返回 None。"""
        from hiro.bench_bridge.resident import connect

        try:
            self.ensure_model(limit=START_LIMIT_S)  # 常驻进程不联网，文件要先备好
            main = connect(self)
            if main is not None and not main.warm():
                # 不算降级：在当前任务里加载同一个模型，只是开局慢几秒
                logger.info(
                    "后台服务没准备好 %s（可能还是更新前的版本，重启后生效），在当前任务里加载", self.model_name()
                )
                main = None
            main = main or self.load()
            logger.info("%s 考试出牌：%s", self.modes, self.ensure_model(download=False).name)
            return ModeAlgo(self, main, backup)
        except Exception as e:  # noqa: BLE001  下载 / 校验 / 加载失败
            why = f"{type(e).__name__}: {e}"
            logger.warning("%s加载失败：%s", self.what, why)
            if backup is None:
                return None  # 2.1 也没有：BenchAdvisor.__init__ 已经记过用规则
            outcome.degraded(self.what, f"加载失败：{why}", fallback="UINet 2.1")
            return ModeAlgo(self, None, backup, why)


SHUKI_TAG = "v1.0"
HIF = ModeModel(
    key="hif",
    modes="H.I.F",
    title=f"薯ki {SHUKI_TAG}",
    url=f"https://raw.githubusercontent.com/bjan1234/shuki-gakumas-model/{SHUKI_TAG}/model/shuki_uinet.onnx",
    sha256="3e6d6e97e8a249da23862521f8d7965b0e48396151f515f27319601674220a58",
    file=f"shuki_uinet-{SHUKI_TAG}.onnx",
    env="HIRO_HIF_MODEL",
    matches=_is_hif,
)
UINET22_COMMIT = "a3ee1cfc689621743f955d8171ef6697ff733663"
NIA_HAJIME = ModeModel(
    key="nia_hajime",
    modes="N.I.A / 初",
    title="UINet 2.2",
    url=f"https://raw.githubusercontent.com/yzhouwang/gkbench-baselines/{UINET22_COMMIT}/runtime/s2_model/uinet22.onnx",
    sha256="935c7bae5593f9af5dea1cf9c54daaecdadae9930015ff3e3d45889d5bc47651",
    file=f"uinet22-{UINET22_COMMIT[:12]}.onnx",
    env="HIRO_NIA_HAJIME_MODEL",
    matches=_is_nia_hajime,
)
MODELS = {m.key: m for m in (HIF, NIA_HAJIME)}


def for_label(label: str | None) -> ModeModel | None:
    """这一场归哪个专用模型；都不归（偶像之路、认不出的标签）返回 None，用 UINet 2.1。"""
    base = str(label or "").split("#", 1)[0].lower()
    return next((m for m in MODELS.values() if m.matches(base)), None)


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


class ModeAlgo:
    """专用模型的算法：先用专用模型，加载不了或这一步出错就用 UINet 2.1（写明原因）。"""

    name = DEFAULT_ALGO
    needs_gkms = True
    sees_seed = privileged = False  # bench 裁判要这两项声明：只看画面

    def __init__(self, model: ModeModel, main: Any, backup: Any, why: str = ""):
        self.model, self.main, self.backup, self.load_error = model, main, backup, why
        self.label = ""  # 哪一场（降级记录用）
        self.why = why  # 最近一步没用上专用模型的原因；空 = 用上了

    @property
    def title(self) -> str:
        """最近一步用的是哪个模型（写进出牌理由）：「uinet 2.2」「uinet 薯ki v1.0」「uinet 2.1（UINet 2.2 没用上：…）」。"""
        used = self.model.model_name()
        if self.why:
            return f"{self.name} 2.1（{used} 没用上：{self.why}）"
        return f"{self.name} {used.removeprefix('UINet ')}"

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
                outcome.degraded(self.model.what, self.why, fallback="UINet 2.1", where=self.label or None)
        return self.backup.decide(ctx)
