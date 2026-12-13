"""N315（12-10 Windows 账号 1）：同一批回忆在不同次扫描里读到的属性带不同的常数偏移，增量补扫一份也认不出。

数据是实机扫描片段（tests/data/n315-memory-offset.json，原始数据在 digital-hiro/.temp/n315-incremental）：
- 2683（H.I.F 17 号空编成）和 4a72（N.I.A 16 号空编成）读的 common:hif，卡的顺序一样，属性差一个常数；
- 4f2a 和 2391（都是 N.I.A 16 号，相隔几分钟）读的 sense:hajime 前 12 份，属性一模一样。
同一个编成上下文隔天也会变（4d2a→2683 都是 H.I.F 17 号，0 份认出），所以不能靠比上下文挡住。
同一对扫描之间，所有片的偏移是同一个常数向量（12-07～12-10 六次扫描、12 片逐对回放，见 digital-hiro/.temp/n315-incremental/replay），
所以 KnownSet 从读到的回忆里估出这个向量、扣掉再认。"""

import json
from pathlib import Path

from hiro.cli.store import Store, _at_slot
from hiro.produce import memory_picker as mp
from hiro.produce.memory_sig import KnownSet

DATA = json.loads((Path(__file__).parent / "data" / "n315-memory-offset.json").read_text(encoding="utf-8"))
HIF17, NIA16 = DATA["n315_2683_hif17"], DATA["n315_4a72_nia16"]
SAME_A, SAME_B = DATA["n315_4f2a_nia16"], DATA["n315_2391_nia16"]


def _ents(run):
    return [dict(e) for e in run["entries"]]


def _ident(rows):
    return [(e["card"]["card_id"], e["stats"], e.get("cell")) for e in rows]


OFFSET = {"Vo": -114, "Da": -13, "Vi": 111, "hp": 0}  # 4a72（N.I.A 16 号）读数 − 2683（H.I.F 17 号）读数


def _shift(e, d):
    return dict(e, stats={k: v + d.get(k, 0) for k, v in e["stats"].items()})


def test_known_set_recognizes_memories_read_with_another_offset():
    """偏移不同：精确比一份也认不出；先按这批读数估出常数偏移（fit）再认，除了 OCR 读岔的那格都认出。
    读岔的是第 [2, 2] 格：能力数字两次差 2 个，不是偏移的问题。"""
    exact = KnownSet(_ents(HIF17), offset=False)
    assert sum(exact.take(e) for e in _ents(NIA16)) == 0
    ks = KnownSet(_ents(HIF17)).fit(_ents(NIA16))
    assert ks.offset == OFFSET
    assert [e["cell"] for e in _ents(NIA16) if not ks.take(e)] == [[2, 2]]


def test_take_locks_the_offset_once_two_memories_agree():
    """补扫时一格一格认（memory_picker 连续 3 格已知就停）：第一格只投票，第二格同一个偏移再出现就锁定，之后按它认。"""
    ks = KnownSet(_ents(HIF17))
    got = [ks.take(e) for e in _ents(NIA16)]
    assert got[0] is False and got[1] is True and ks.offset == OFFSET
    assert sum(got) == 9


def test_same_offset_is_recognized_from_the_first_memory():
    """偏移一样（同一天、同一编成）：第一格就认出，偏移是 0。"""
    ks = KnownSet(_ents(SAME_A))
    assert [ks.take(e) for e in _ents(SAME_B)] == [True] * len(SAME_B["entries"])
    assert ks.offset == {"Vo": 0, "Da": 0, "Vi": 0, "hp": 0}


def test_no_common_offset_recognizes_nothing():
    """每格差的不一样（不是同一个常数）：估不出偏移，一份也不认。"""
    noisy = [_shift(e, {"Vo": 7 * (i + 1)}) for i, e in enumerate(_ents(NIA16))]
    ks = KnownSet(_ents(HIF17)).fit(noisy)
    assert ks.offset is None and sum(ks.take(e) for e in noisy) == 0
    ks = KnownSet(_ents(HIF17))
    assert sum(ks.take(e) for e in noisy) == 0


def _store(path, base, ctx):
    st = Store(path)
    st.save_slice("common:hif", base, mode="full", complete=True, context=ctx, scanned_at="2026-12-10 12:49:58")
    return st


def test_unfinished_incremental_that_knows_nothing_leaves_slice_alone(tmp_path):
    """开局前补扫（--incremental --budget-s 180）读到一半预算到了，这次读到的一份也认不出（每格差的不一样，估不出偏移）：
    不当新回忆追加（原来会整片重复入库、旧格子整体下移），旧数据不动，只记最近一次没读完（下次全读）。
    上下文一样也可能这样，所以按两种上下文都测。"""
    for ctx in ({"mode": "nia", "formation_set": 16, "empty": True}, HIF17["context"]):
        st = _store(tmp_path / f"{ctx['mode']}.db", _ents(HIF17), HIF17["context"])
        before = st.slice_entries("common:hif")
        noisy = [_shift(e, {"Vo": 7 * (i + 1)}) for i, e in enumerate(_ents(NIA16)[:6])]
        r = st.save_slice("common:hif", noisy, mode="incremental", complete=False, context=ctx,
                          scanned_at="2026-12-10 20:20:00")  # fmt: skip
        assert r == {"read": 6, "added": 0}
        assert _ident(st.slice_entries("common:hif")) == _ident(before)
        cov = st.slice_coverage()["common:hif"]
        assert cov["complete"] is False and cov["full_at"] == "2026-12-10 12:49:58"
        assert cov["context"] == HIF17["context"]  # 旧数据是在哪读的照旧
        assert st.slice_resume("common:hif") is None  # 增量补扫读到的不当续读点


def test_incremental_with_another_offset_adds_only_new_memories_in_baseline_terms(tmp_path):
    """N315 实机场景：基线是 H.I.F 17 号读的，这次在 N.I.A 16 号补扫（属性整体差 OFFSET）。新入手的一份在最上面，
    下面是旧回忆：认出旧的、只追加新的那份；追加的属性换算回基线的读法（扣掉偏移），片里不混两种偏移（N316）。
    读完（连续已知停下）和预算停下（没读完）都一样。"""
    fresh = dict(_ents(NIA16)[0], card={"card_id": "p_card-new", "name": "新", "upgrade": 0}, card_text="新入手")
    for complete in (True, False):
        st = _store(tmp_path / f"o{complete}.db", _ents(HIF17), HIF17["context"])
        seen = [fresh, *_ents(NIA16)[:5]]
        r = st.save_slice("common:hif", seen, mode="incremental", complete=complete, context=NIA16["context"])
        assert r == {"read": 6, "added": 1}, (complete, r)
        rows = st.slice_entries("common:hif")
        assert len(rows) == len(HIF17["entries"]) + 1
        assert rows[0]["card_text"] == "新入手"
        assert rows[0]["stats"] == {k: v - OFFSET[k] for k, v in fresh["stats"].items()}
        assert _ident(rows[1:]) == _ident([_at_slot(e, i + 1) for i, e in enumerate(_ents(HIF17))])
        assert st.slice_coverage()["common:hif"]["context"] == HIF17["context"]  # 片里还是基线的读法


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


def test_resume_overlap_check_rejects_rows_read_with_another_offset():
    """#454 续读：上次读到第 R 行停了，隔天接着读，这次属性偏移不同。卡、强化、时机都一样，原来照样核对通过，
    拼出来的一片里有两种偏移。现在属性也要一样才接着读，不一样就从头读。"""
    prior = {tuple(e["cell"]): e for e in _ents(HIF17)}
    now = _ents(NIA16)
    assert all(mp._resume_key(a) == mp._resume_key(prior[tuple(a["cell"])]) for a in now if a["cell"][0] == 0)
    assert not mp._same_as_before(now, prior, 0)
    assert not mp._same_as_before(now, prior, 3)
    prior = {tuple(e["cell"]): e for e in _ents(SAME_A)}
    assert mp._same_as_before(_ents(SAME_B), prior, 0) and mp._same_as_before(_ents(SAME_B), prior, 3)
