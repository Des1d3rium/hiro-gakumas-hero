"""主数据行解码：sqlite3.Row 直接迭代得到的是值不是列名，_decode 必须按 row.keys() 取（11-23 ruff SIM118 自动修复改坏过）。"""

import sqlite3

import pytest

pytestmark = pytest.mark.synthetic


def test_by_id_decodes_columns_and_json():
    from hiro.state.catalog import Catalog

    db = sqlite3.connect(":memory:")
    db.execute('CREATE TABLE "IdolCard" (id TEXT, name TEXT, extra TEXT)')
    db.execute('INSERT INTO "IdolCard" VALUES (?, ?, ?)', ("i_card-shro-3-007", "Campus mode!!", '{"a": 1}'))
    rows = Catalog(db).by_id("IdolCard", "i_card-shro-3-007")
    assert rows == [{"id": "i_card-shro-3-007", "name": "Campus mode!!", "extra": {"a": 1}}]


def test_rows_merged_adds_newer_cards_from_sim_master(monkeypatch):
    """KAA game.db 落后（6 月版 140 张偶像卡）：整表读取要补上模拟器主数据里有、game.db 没有的行，同 id 以 game.db 为准。"""
    from hiro.state import catalog as m

    db = sqlite3.connect(":memory:")
    db.execute('CREATE TABLE "IdolCard" (id TEXT, name TEXT)')
    db.execute('INSERT INTO "IdolCard" VALUES (?, ?)', ("i_card-fktn-3-000", "世界一可愛い私"))

    class Sim:
        def rows(self, table):
            return iter(
                [
                    {"id": "i_card-fktn-3-000", "name": "（模拟器版）"},
                    {"id": "i_card-fktn-3-019", "name": "GO MY WAY!!"},
                ]
            )

    monkeypatch.setattr(m, "_sim_catalog", lambda: Sim())
    got = m.Catalog(db).rows_merged("IdolCard")
    assert [(r["id"], r["name"]) for r in got] == [
        ("i_card-fktn-3-000", "世界一可愛い私"),
        ("i_card-fktn-3-019", "GO MY WAY!!"),
    ]


def _sim_rig(monkeypatch, tmp_path):
    """假的模拟器主数据：ready 控制有没有备好，made 记建了几次，now 是时钟。"""
    import sys
    import threading
    import types

    from hiro.state import catalog as m
    from hiro.state import master_dir

    box = {"ready": False, "broken": False, "made": 0, "asked": 0, "now": 100.0}
    path = tmp_path / "catalog.sqlite"

    def ready():
        box["asked"] += 1
        return box["ready"]

    class Sim:
        def __init__(self):
            box["made"] += 1
            if box["broken"]:
                raise OSError("还在写")

        def by_id(self, table, key):
            return [{"id": key}]

    fake = types.ModuleType("hiro.sim")
    fake.master_ready = ready
    engine = types.ModuleType("gakumas_exam.catalog")
    engine.Catalog = Sim
    monkeypatch.setitem(sys.modules, "hiro.sim", fake)
    monkeypatch.setitem(sys.modules, "gakumas_exam", types.ModuleType("gakumas_exam"))
    monkeypatch.setitem(sys.modules, "gakumas_exam.catalog", engine)
    monkeypatch.setattr("hiro.sim", fake, raising=False)
    monkeypatch.setattr(master_dir, "catalog_path", lambda directory=None: path if box["ready"] else None)
    monkeypatch.setattr(m, "_LOCAL", threading.local())
    monkeypatch.setattr(m.time, "monotonic", lambda: box["now"])
    return m, box


def test_sim_catalog_recovers_after_master_is_ready(monkeypatch, tmp_path):
    """进程先起来、主数据后备好（或那一刻还在写）：过一会儿再试，不是这个线程一直查不到新卡。"""
    m, box = _sim_rig(monkeypatch, tmp_path)
    cat = m.Catalog(sqlite3.connect(":memory:"))
    assert cat.by_id("ProduceCard", "new") == []
    box.update(ready=True, broken=True, now=box["now"] + m.SIM_RETRY_S)
    assert cat.by_id("ProduceCard", "new") == []  # 还在写：打不开
    box.update(broken=False, now=box["now"] + m.SIM_RETRY_S)
    assert cat.by_id("ProduceCard", "new") == [{"id": "new"}]
    made = box["made"]
    box["now"] += 10 * m.SIM_RETRY_S
    assert m._sim_catalog() is m._sim_catalog() and box["made"] == made  # 成了就一直用这一份


def test_sim_catalog_does_not_retry_on_every_lookup(monkeypatch, tmp_path, caplog):
    m, box = _sim_rig(monkeypatch, tmp_path)
    caplog.set_level("DEBUG")
    for _ in range(50):
        assert m._sim_catalog() is None
    assert box["asked"] == 1 and box["made"] == 0 and not caplog.records


def test_sim_catalog_points_the_engine_at_data_that_arrived_later(monkeypatch, tmp_path):
    """安装版：导入 hiro.sim 时还没下载，引擎的目录变量指着源码目录；数据下到 HIRO_HOME/master 后要跟着换。
    引擎正在用的目录里有数据时不动它（不能一半用新版一半用旧版）。"""
    from hiro.state import master_dir

    m, box = _sim_rig(monkeypatch, tmp_path)
    old, new = tmp_path / "old", tmp_path / "new"
    has = {new}
    monkeypatch.setattr(
        master_dir, "catalog_path", lambda directory=None: directory if (directory or new) in has else None
    )
    calls = []
    monkeypatch.setattr(master_dir, "apply_env", lambda: calls.append(1))
    monkeypatch.setenv(master_dir.ENV, str(old))
    box["ready"] = True
    assert m._sim_catalog() is not None and calls == [1]
    has.add(old)
    m._LOCAL.__dict__.clear()
    assert m._sim_catalog() is not None and calls == [1]
