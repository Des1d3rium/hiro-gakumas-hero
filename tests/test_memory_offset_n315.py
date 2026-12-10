"""N315（12-10 Windows 账号 1）：同一批回忆在不同次扫描里读到的属性带不同的常数偏移，增量补扫一份也认不出。

数据是实机扫描片段（tests/data/n315-memory-offset.json，原始数据在 digital-hiro/.temp/n315-incremental）：
- 2683（H.I.F 17 号空编成）和 4a72（N.I.A 16 号空编成）读的 common:hif，卡的顺序一样，属性差一个常数；
- 4f2a 和 2391（都是 N.I.A 16 号，相隔几分钟）读的 sense:hajime 前 12 份，属性一模一样。
同一个编成上下文隔天也会变（4d2a→2683 都是 H.I.F 17 号，0 份认出），所以不能靠比上下文挡住，要在入库 / 续读时自己防。"""

import json
from pathlib import Path

from hiro.cli.store import Store
from hiro.produce.memory_sig import KnownSet

DATA = json.loads((Path(__file__).parent / "data" / "n315-memory-offset.json").read_text(encoding="utf-8"))
HIF17, NIA16 = DATA["n315_2683_hif17"], DATA["n315_4a72_nia16"]
SAME_A, SAME_B = DATA["n315_4f2a_nia16"], DATA["n315_2391_nia16"]


def _ents(run):
    return [dict(e) for e in run["entries"]]


def _ident(rows):
    return [(e["card"]["card_id"], e["stats"], e.get("cell")) for e in rows]


def test_known_set_misses_every_memory_read_with_another_offset():
    """偏移不同：一份也认不出；偏移相同（同一天、同一编成）：全部认出。"""
    ks = KnownSet(_ents(HIF17))
    assert sum(ks.take(e) for e in _ents(NIA16)) == 0
    ks = KnownSet(_ents(SAME_A))
    assert sum(ks.take(e) for e in _ents(SAME_B)) == len(SAME_B["entries"])


def _store(path, base, ctx):
    st = Store(path)
    st.save_slice("common:hif", base, mode="full", complete=True, context=ctx, scanned_at="2026-12-10 12:49:58")
    return st


def test_unfinished_incremental_that_knows_nothing_leaves_slice_alone(tmp_path):
    """开局前补扫（--incremental --budget-s 180）读到一半预算到了，这次读到的一份也认不出（属性偏移不同）：
    不当新回忆追加（原来会整片重复入库、旧格子整体下移），旧数据不动，只记最近一次没读完（下次全读）。
    上下文一样也会这样（4d2a→2683 同是 H.I.F 17 号），所以按两种上下文都测。"""
    for ctx in ({"mode": "nia", "formation_set": 16, "empty": True}, HIF17["context"]):
        st = _store(tmp_path / f"{ctx['mode']}.db", _ents(HIF17), HIF17["context"])
        before = st.slice_entries("common:hif")
        r = st.save_slice("common:hif", _ents(NIA16)[:6], mode="incremental", complete=False, context=ctx,
                          scanned_at="2026-12-10 20:20:00")  # fmt: skip
        assert r == {"read": 6, "added": 0}
        assert _ident(st.slice_entries("common:hif")) == _ident(before)
        cov = st.slice_coverage()["common:hif"]
        assert cov["complete"] is False and cov["full_at"] == "2026-12-10 12:49:58"
        assert cov["context"] == HIF17["context"]  # 旧数据是在哪读的照旧
        assert st.slice_resume("common:hif") is None  # 增量补扫读到的不当续读点


def test_incremental_only_appends_what_comes_before_the_first_known(tmp_path):
    """入手排序下新回忆都在最上面：第一份认出来的之后再有认不出的，是旧回忆换了读法（OCR 出入），不是新入手的，不追加。"""
    ctx = SAME_A["context"]
    base, again = _ents(SAME_A), _ents(SAME_B)
    fresh = dict(again[0], stats={**again[0]["stats"], "Vo": again[0]["stats"]["Vo"] + 7}, card_text="新入手")
    variant = dict(again[1], stats={**again[1]["stats"], "Da": again[1]["stats"]["Da"] + 1})  # 旧回忆、属性读岔一位
    for complete, tail in ((False, []), (True, again[2:5])):  # 预算停下 / 连续已知停下
        st = Store(tmp_path / f"c{complete}.db")
        st.save_slice("sense:hajime", base, mode="full", complete=True, context=ctx, scanned_at="2026-12-08 16:48:36")
        seen = [fresh, again[0], variant, *tail]
        r = st.save_slice("sense:hajime", seen, mode="incremental", complete=complete, context=ctx)
        assert r["added"] == 1, (complete, r)
        rows = st.slice_entries("sense:hajime")
        assert len(rows) == len(base) + 1 and rows[0]["card_text"] == "新入手"

