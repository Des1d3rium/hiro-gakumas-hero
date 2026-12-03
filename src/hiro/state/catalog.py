"""主数据目录：对 AssetSource.master_db()（KAA game.db 同结构的公开主数据）的薄适配。

只实现决策层用到的四个读法：one / by_id / rows / card。列里是 JSON 文本的（列表 / 对象）解成 Python 对象。
每个线程一份连接（sqlite 连接不能跨线程用）。拿不到主数据时抛 CatalogUnavailable，调用方按「未知」处理。

KAA 的公开 game.db 跟版本有滞后：新卡查不到（2026-11-10：租借列表里的 s_card-3-0099 不在 game.db，
支援卡打分判成「master 查不到、无法确认方案」排除掉）。模拟器主数据（vendor/gakumas-player，gakumasu-diff 固定提交，
记录字段与 game.db 一致）已构建时，by_id 查不到 / 表不存在就退回查它。
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import threading


class CatalogUnavailable(RuntimeError):
    pass


logger = logging.getLogger(__name__)


def _decode(row: sqlite3.Row) -> dict:
    out = {}
    for k in row.keys():  # noqa: SIM118  sqlite3.Row 直接迭代得到的是值，不是列名
        v = row[k]
        if isinstance(v, str) and v[:1] in "[{":
            try:  # noqa: SIM105
                v = json.loads(v)
            except ValueError:
                pass
        out[k] = v
    return out


class Catalog:
    def __init__(self, db: sqlite3.Connection | None = None):
        if db is None:
            from hiro import plugins

            src = plugins.get("asset_source")
            db = src.master_db() if src is not None else None
        if db is None:
            raise CatalogUnavailable("没有主数据（AssetSource.master_db() 返回 None）")
        db.row_factory = sqlite3.Row
        self.db = db

    def rows(self, table: str) -> list[dict]:
        return [_decode(r) for r in self.db.execute(f'SELECT * FROM "{table}"')]

    def rows_merged(self, table: str) -> list[dict]:
        """整表：game.db 的行，再补上模拟器主数据里有、game.db 没有的 id（game.db 落后时的新卡 / 新角色）。同 id 以 game.db 为准。
        只用于按 id 唯一的表（IdolCard、Character、SupportCard）；ProduceCard 这类一个 id 多行（强化档）的别用。"""
        try:
            rows = self.rows(table)
        except sqlite3.OperationalError:  # 旧 game.db 没有这张表
            rows = []
        if (sim := _sim_catalog()) is not None:
            seen = {r.get("id") for r in rows}
            with contextlib.suppress(Exception):  # 模拟器主数据没有这张表
                rows += [dict(r) for r in sim.rows(table) if r.get("id") not in seen]
        return rows

    def by_id(self, table: str, key: str) -> list[dict]:
        try:
            rows = [_decode(r) for r in self.db.execute(f'SELECT * FROM "{table}" WHERE id = ?', (key,))]
        except sqlite3.OperationalError:  # 旧 game.db 没有这张表
            rows = []
        if not rows and (sim := _sim_catalog()) is not None:
            try:
                rows = [dict(r) for r in sim.by_id(table, key)]
            except Exception:  # noqa: BLE001  模拟器主数据也没有
                rows = []
        return rows

    def one(self, table: str, key: str, variant: int | None = None) -> dict:
        rows = self.by_id(table, key)
        if variant is not None and rows and "upgradeCount" in rows[0]:
            exact = [r for r in rows if r.get("upgradeCount") == variant]
            if not exact:
                # 要的强化档主数据里没有（N187：Legend 卡只有 +0，牌组一览把它读成 +1）：退回不超过它的最高档，
                # 都比它高就取最低档；查不到不再让整个决策器走兜底
                below = [r for r in rows if (r.get("upgradeCount") or 0) <= variant]
                pick = (
                    max(below, key=lambda r: r.get("upgradeCount") or 0)
                    if below
                    else min(rows, key=lambda r: r.get("upgradeCount") or 0)
                )
                logger.debug("%s:%s 没有强化档 %s，退回 %s", table, key, variant, pick.get("upgradeCount"))
                exact = [pick]
            rows = exact
        if len(rows) != 1:
            raise KeyError(f"{table}:{key} 找到 {len(rows)} 行")
        return rows[0]

    def card(self, card_id: str, upgrade: int = 0) -> dict:
        return self.one("ProduceCard", card_id, upgrade)


_LOCAL = threading.local()


def _sim_catalog():
    """模拟器主数据目录（每个线程一份）；没构建 / 引擎导入不了时 None。"""
    if getattr(_LOCAL, "sim_tried", False):
        return getattr(_LOCAL, "sim", None)
    _LOCAL.sim_tried = True
    try:
        import hiro.sim

        if hiro.sim.master_ready():
            from gakumas_exam.catalog import Catalog as SimCatalog

            _LOCAL.sim = SimCatalog()
    except Exception:  # noqa: BLE001
        _LOCAL.sim = None
    return getattr(_LOCAL, "sim", None)


def catalog() -> Catalog:
    c = getattr(_LOCAL, "catalog", None)
    if c is None:
        c = _LOCAL.catalog = Catalog()
    return c
