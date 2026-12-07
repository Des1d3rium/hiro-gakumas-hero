"""外部策略插件的三种代理（考试出牌 / 育成 / 数据来源），把 hiro.plugins 的接口翻成 JSON-RPC（设计稿 8.2）。

代理创建时只记配置，第一次调用才起进程（hiro.plugins_external.ExternalProcess）。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from hiro.plugins_external import ExternalProcess


def _major() -> str:
    from hiro.contracts import VERSION

    return VERSION.split(".")[0]


class _ExternalProxy:
    """三种代理共用：id、版本、来源、声明；进程懒启动。"""

    origin = "external"

    def __init__(self, entry: dict[str, Any], decl: dict[str, Any]) -> None:
        self.id: str = entry["id"]
        self.version: str = str(entry.get("version") or "?")
        self.contracts: str = _major()
        self.source_kind: str = str(entry.get("source") or "local")
        self.uses_hidden: bool = bool(entry.get("uses_hidden"))
        self.decl = decl
        pages = decl.get("pages")
        self.pages: frozenset[str] | None = frozenset(pages) if pages else None
        self.modes: frozenset[str] | None = frozenset(decl["modes"]) if decl.get("modes") else None
        home = Path(os.environ.get("HIRO_HOME") or entry.get("dir") or ".")
        self.process = ExternalProcess(
            self.id,
            dir=entry.get("dir") or ".",
            command=list(entry["command"]),
            home=home,
            role="advisor",
            log=home / "plugins" / "logs" / f"plugin-{self.id}.log",
        )

    def set_log_dir(self, trace_dir: Path | str) -> None:
        """这段对局的 stderr 写到 trace 目录 plugin-<id>.log（下次起进程时生效）。"""
        self.process.log = Path(trace_dir) / f"plugin-{self.id}.log"

    def close(self) -> None:
        self.process.close()


class ExamProxy(_ExternalProxy):
    """考试出牌（细节见 Task 11：legal 下标、执行通知、hidden 申报）。"""

    def on_round_start(self, round_no: int, context: dict[str, Any]) -> None:
        self.process.call("exam.round_start", {"round_no": round_no, "context": context})

    def decide(self, state: Any, memory: Any, previews: Any, legal: list[Any]) -> Any:
        return self.process.call(
            "exam.decide", {"state": state, "memory": memory, "previews": previews, "legal": legal}
        )

    def on_round_end(self, result: dict[str, Any] | None) -> None:
        self.process.call("exam.round_end", {"result": result})


class ProduceProxy(_ExternalProxy):
    """育成决策点。"""

    def __init__(self, entry: dict[str, Any], decl: dict[str, Any]) -> None:
        super().__init__(entry, decl)
        self.pages = self.pages or frozenset()

    def begin(self, context: dict[str, Any]) -> None:
        self.process.call("produce.begin", {"context": context})

    def decide(self, page: str, state: Any, *, n_options: int | None, kw: dict[str, Any]) -> Any:
        return self.process.call(
            "produce.decide", {"page": page, "state": state, "n_options": n_options, "kw": kw}, timeout=60
        )

    def end(self, result: dict[str, Any] | None) -> None:
        self.process.call("produce.end", {"result": result})


class SourceProxy(_ExternalProxy):
    """数据来源。"""

    def __init__(self, entry: dict[str, Any], decl: dict[str, Any]) -> None:
        super().__init__(entry, decl)
        self.trust: str = str(decl.get("trust") or "screen")

    def start(self, context: dict[str, Any]) -> None:
        self.process.call("source.start", {"context": context})

    def read(self, page: str, frame_t: float, state: Any) -> Any:
        return self.process.call("source.read", {"page": page, "frame_t": frame_t, "state": state}, timeout=1)

    def stop(self) -> None:
        self.process.call("source.stop", None)
