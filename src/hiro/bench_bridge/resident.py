"""后台服务托管的常驻 UINet 推理进程。"""

from __future__ import annotations

import logging
import multiprocessing
import os
import threading
from collections.abc import Iterator
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace

from hiro.bench_bridge import algo_spec, hif_model, preflight
from hiro.cli import client, play_prefs

logger = logging.getLogger(__name__)
_algo = None
_hif_algo = None  # H.I.F 专用模型：第一次用到时才加载


def _warm() -> dict | None:
    global _algo
    from hiro.bench_bridge.advisor import load_algo

    _algo = load_algo(download=False)
    return preflight.runtime_key()


def _decide(obs: dict, hif: bool = False) -> dict:
    global _hif_algo
    assert _algo is not None
    if not hif:
        result = _algo.decide(SimpleNamespace(obs=obs))
        return {"action": result.action, "meta": result.meta}
    if _hif_algo is None:
        _hif_algo = hif_model.load(download=False, pinned=True)  # 不看后台服务自己的 HIRO_HIF_MODEL
    if not obs:
        return {"model": hif_model.MODEL_SHA256}  # 预热：只加载
    result = _hif_algo.decide(SimpleNamespace(obs=obs))
    return {"action": result.action, "meta": result.meta, "model": hif_model.MODEL_SHA256}


class ResidentUINet:
    def __init__(self, home: Path):
        self.home = home
        self.lock = threading.Lock()
        self.pool: ProcessPoolExecutor | None = None
        self.loading: Future | None = None
        self.generation = 0

    def _stop(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(wait=False, cancel_futures=True)
        self.pool = self.loading = None

    def close(self) -> None:
        with self.lock:
            self._stop()

    def sync(self) -> None:
        with self.lock:
            if not play_prefs.uinet_settings(self.home)[1] or not preflight.builtin_uinet():
                self._stop()
                return
            if self.loading is not None:
                if not self.loading.done():
                    return
                try:
                    key = self.loading.result()
                except Exception:  # noqa: BLE001
                    key = None
                if key is not None and key == preflight.runtime_key():
                    return
                self._stop()
            self.pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
            self.loading = self.pool.submit(_warm)
            self.generation += 1

    def ready(self, *, wait: bool) -> dict:
        if wait:
            self.sync()
        with self.lock:
            future, generation = self.loading, self.generation
        if future is None or (not wait and not future.done()):
            return {}
        try:
            key = future.result(timeout=60)
        except Exception:  # noqa: BLE001
            return {}
        with self.lock:
            if future == self.loading and key is not None and key == preflight.runtime_key():
                return {"generation": generation, "spec": key["spec"]}
        return {}

    def decide(self, generation: int, obs: dict, hif: bool = False) -> dict:
        with self.lock:
            if self.pool is None or generation != self.generation:
                return {}
            try:
                call = self.pool.submit(_decide, obs, hif)
            except BrokenProcessPool:
                self._stop()
                return {}
        try:
            return call.result(timeout=30)
        except (BrokenProcessPool, FutureTimeout):
            return {}
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{type(exc).__name__}: {exc}"}


_local: ContextVar[ResidentUINet | None] = ContextVar("local_uinet", default=None)


@contextmanager
def use_local(uinet: ResidentUINet) -> Iterator[None]:
    token = _local.set(uinet)
    try:
        yield
    finally:
        _local.reset(token)


def ready(*, wait: bool = False) -> int | None:
    if not preflight.builtin_uinet() or os.environ.get("GKMS_UINET_MODEL"):
        return None
    local = _local.get()
    status = (
        local.ready(wait=wait)
        if local is not None
        else client.post_if_running("exam/uinet/ready", {"wait": wait}, timeout=65 if wait else 0.15)
    )
    return status.get("generation") if status.get("spec") == algo_spec() else None


class RemoteUINet:
    name = "uinet"
    needs_gkms = True

    def __init__(self, generation: int, hif: bool = False):
        self.generation = generation
        self.hif = hif
        self.local = None

    def begin(self, ctx) -> None:
        pass

    def warm(self) -> bool:
        """让常驻进程先加载 H.I.F 模型，不拖到考试第一步。旧版服务、加载失败、超时都回 False。"""
        result = client.post_if_running(
            "exam/uinet/decide", {"generation": self.generation, "obs": {}, "hif": True}, timeout=32
        )
        return result.get("model") == hif_model.MODEL_SHA256

    def decide(self, ctx):
        if self.local is None:
            result = client.post_if_running(
                "exam/uinet/decide",
                {"generation": self.generation, "obs": ctx.obs, **({"hif": True} if self.hif else {})},
                timeout=32,
            )
            if "error" in result:
                raise RuntimeError(result["error"])
            # 更新前就开着的后台服务不认识 hif，会用 2.1 回答；版本不同也不算数：改在当前任务里加载
            if result and (not self.hif or result.get("model") == hif_model.MODEL_SHA256):
                from gkbench.algos.base import Decision  # type: ignore[import-not-found]

                return Decision(tuple(result["action"]), result["meta"])
            from hiro import outcome
            from hiro.bench_bridge.advisor import load_algo

            why = "后台服务是别的版本，没有这个 H.I.F 模型" if result else "已不可用"
            logger.info("常驻 UINet %s，回退到当前任务加载", why)
            outcome.degraded("常驻 UINet", why, fallback="当前任务加载")
            self.local = hif_model.load() if self.hif else load_algo()
        return self.local.decide(ctx)


def connect(hif: bool = False) -> RemoteUINet | None:
    if hif and hif_model.custom():
        return None  # 自己指定的模型文件：后台服务不知道，在当前任务里加载
    if os.environ.get("HIRO_UINET_RESIDENT") == "1" and (generation := ready(wait=True)) is not None:
        return RemoteUINet(generation, hif)
    return None
