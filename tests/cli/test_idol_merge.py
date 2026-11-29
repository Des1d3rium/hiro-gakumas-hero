"""偶像卡入库：只会多不会少（用户 11-28：一次扫描只读了 28 张，整份盖掉 99 张，编成页只剩这 28 张）。"""

from hiro.cli import cmd_info
from hiro.cli.cmd_info import import_inventory
from hiro.cli.store import open_store


def _inv(*cards):
    return {"scanned_at": "2026-11-28 00:00:00", "complete": True,
            "idols": [{"title": t, "character": c, "idol_card_id": i} for t, c, i in cards]}  # fmt: skip


def test_rescan_keeps_cards_it_missed(hiro_home):
    hiro_home.mkdir(parents=True, exist_ok=True)
    import_inventory(
        "idols", _inv(("A", "有村麻央", "i_card-amao-3-000"), ("B", "篠澤広", "i_card-shro-3-007")), "scan:1"
    )
    r = import_inventory("idols", _inv(("標", "有村麻央", "i_card-amao-3-018")), "scan:2")
    assert r["count"] == 3
    _meta, rows = open_store().latest("idols")
    assert [x["id"] for x in rows] == ["i_card-amao-3-018", "i_card-amao-3-000", "i_card-shro-3-007"]
    # 同一张卡再扫到：不重复
    assert import_inventory("idols", _inv(("A", "有村麻央", "i_card-amao-3-000")), "scan:3")["count"] == 3


def test_old_entry_without_id_replaced_by_new_with_id():
    """旧记录没 idol_card_id、这次扫描同名同角色的补上了 id：不留两条（CodeRabbit #211）。"""
    old = [{"title": "【初心】A", "character": "x"}, {"title": "【初心】B", "character": "y"}]
    st = type("S", (), {"latest_raw": lambda self, k: {"idols": old}})()
    out = cmd_info._merge_idols(st, {"idols": [{"idol_card_id": "i1", "title": "【初心】A", "character": "x"}]})
    assert [c.get("title") for c in out["idols"]] == ["【初心】A", "【初心】B"] and out["kept_from_previous"] == 1


def test_garbage_rows_without_id_not_kept_forever():
    """旧记录里没编号、读得像乱码的行（单个字、没有角色）：下次扫描不再照留（#211 review）。"""
    old = [
        {"title": "標", "character": "x"},
        {"title": "【rr】LL", "character": ""},
        {"title": "【新】C", "character": "z"},
    ]
    st = type("S", (), {"latest_raw": lambda self, k: {"idols": old}})()
    out = cmd_info._merge_idols(st, {"idols": [{"idol_card_id": "i1", "title": "【初心】A", "character": "x"}]})
    assert [c.get("title") for c in out["idols"]] == ["【初心】A", "【新】C"]
