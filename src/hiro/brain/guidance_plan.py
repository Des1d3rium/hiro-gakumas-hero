"""特別指導（技能卡定制）的整份方案：列出能选的卡和定制项、检查 LLM 给的方案。

游戏规则（主数据 + 12-24 实机帧）：一次特別指導能定制几张卡看「あと N枚」；每张卡一共能做几级 = ProduceCard.maxCustomizeCount
（菜单「合計あと N回」），可以分给不同的定制项；每一项自己也有级数上限和逐级价格（ProduceCardCustomize）。
一张卡退回一览后不一定还能再进，所以一张卡要做的几项在一个动作里做完。
"""

from __future__ import annotations

import json

DEFAULT_ROOM = 3  # 主数据查不到这张卡时的总级数上限（游戏里最大是 3）
DEFAULT_SLOTS = 2  # 没读到「あと N枚」、也查不到模式上限时按几张算（游戏里最多 2 张）


def _rows(sql: str, *args) -> list[dict]:
    from hiro import master

    try:
        return [dict(r) for r in master.rows(sql, *args)]
    except Exception:  # noqa: BLE001  没有主数据：说明 / 上限退回缺省
        return []


def card_room(card_id: str | None, upgrade: int | None) -> int | None:
    """这张卡一共能定制几级（菜单「合計あと N回」没做过时的数）；查不到 None。"""
    rows = _rows("SELECT maxCustomizeCount AS n FROM ProduceCard WHERE id = ? AND upgradeCount = ?", card_id, upgrade or 0)  # fmt: skip
    return int(rows[0]["n"]) if rows and rows[0]["n"] else None


def _plain(value) -> str:
    """produceDescriptions（JSON 文本）→ 纯文字。"""
    try:
        parts = json.loads(value or "[]")
    except (TypeError, ValueError):
        return ""
    text = "".join(str(d.get("text") or "") for d in parts if isinstance(d, dict))
    return text.replace("<nobr>", "").replace("</nobr>", "").replace("\\n", "").replace("\n", "").strip()


def card_effect(card_id: str | None, upgrade: int | None) -> str:
    """卡面效果的文字；查不到给空串。"""
    from hiro import master
    from hiro.brain.cards import description_text

    try:
        card = master.card(card_id or "", upgrade or 0)
    except Exception:  # noqa: BLE001
        return ""
    if card is None:
        return ""
    return (description_text(card.produce_descriptions) or card.effect_display_text or "").replace("\n", "；")


def _grow_text(grow_id: str) -> str:
    """一个成长效果 → 「コスト値-2」「効果追加：強気に変更」。"""
    g = next(iter(_rows("SELECT * FROM ProduceCardGrowEffect WHERE id = ?", grow_id)), None)
    if g is None:
        return ""
    name = next(iter(_rows("SELECT produceCardCustomizeDescription AS t FROM ProduceDescriptionProduceCardGrowEffect "
                           "WHERE type = ?", g["effectType"])), {"t": ""})["t"] or ""  # fmt: skip
    text = name.replace("\\n", "").replace("\n", "") + (str(g["value"]) if g.get("value") else "")
    if g.get("playProduceExamEffectId"):
        e = next(iter(_rows("SELECT produceDescriptions AS t FROM ProduceExamEffect WHERE id = ?", g["playProduceExamEffectId"])), None)  # fmt: skip
        if e is not None and (detail := _plain(e["t"])):
            text += f"：{detail}"
    for key in ("playProduceExamTriggerId", "playEffectProduceExamTriggerId"):
        if g.get(key):
            t = next(iter(_rows("SELECT produceDescriptions AS t FROM ProduceExamTrigger WHERE id = ?", g[key])), None)
            if t is not None and (detail := _plain(t["t"])):
                text += f"（条件：{detail.rstrip('、')}）"
    return text


def level_texts(customize_id: str) -> list[str]:
    """定制项每一级的说明（主数据的说明 + 成长效果的名字和数值）；查不到给空表。"""
    out = []
    for r in _rows("SELECT * FROM ProduceCardCustomize WHERE id = ? ORDER BY customizeCount", customize_id):
        head = (r["description"] or "").replace("\\n", "").replace("\n", "")
        parts = [t for g in json.loads(r["produceCardGrowEffectIds"] or "[]") if (t := _grow_text(g))]
        body = "，".join(parts)
        out.append(f"{head}（{body}）" if head and body else head or body)
    return out


def reached_text(o: dict, levels: int) -> str:
    """offers 里的一项再做 levels 级之后的效果说明。"""
    texts = level_texts(o["opt"]["id"])
    k = len(texts) - len(o["costs"]) + levels - 1
    return texts[k] if 0 <= k < len(texts) else str(o["opt"]["id"])


def _level_costs(opt: dict, done: int) -> list[int]:
    """这一项还没做的各级价格。画面价（折扣 / 做过几级以画面为准）和主数据对不上时用画面价。"""
    levels = [int(x) for x in opt.get("levels") or [] if x is not None]
    if not levels:
        levels = [int(r["p"]) for r in _rows("SELECT producePoint AS p FROM ProduceCardCustomize WHERE id = ? ORDER BY customizeCount", opt.get("id"))]  # fmt: skip
    price, left = opt.get("price"), levels[done:]
    if price is None or (left and left[0] == price):
        return left
    if opt.get("source") == "master":  # 主数据推出来的价总是第 1 级的，做过几级按记账
        return left
    return levels[levels.index(price) :] if price in levels else [int(price), *left[1:]]


def offers(cards: list[dict], deck: list | None = None) -> list[dict]:
    """选卡页的卡 → [{card, room（还能做几级）, room_known, opts: [{opt, costs, done}]}]，只列还有定制项可做的卡。
    deck：ProduceState.deck（记着特別指導做过哪几项几级）；回忆带来的定制只知道「做过」，按至少做过 1 级算。"""
    out = []
    for card in cards:
        known: dict = {}
        # 画面上明确没定制过的卡不套用记账（两张同名卡只定制过一张）；徽章没读到的按做过算
        if card.get("customized") is not False and (same := _booked({**card, "customized": True}, deck)):
            known = (deck or [])[same[0]].customize or {}
        opts = []
        for opt in card.get("customizations") or []:
            done = int(known.get(opt.get("id")) or 0)
            if opt.get("available") is False:
                continue
            if costs := _level_costs(opt, done):
                opts.append({"opt": opt, "costs": costs, "done": done})
        if not opts:
            continue
        cap = card_room(card.get("card_id"), card.get("upgrade"))
        used = sum(int(n) for n in known.values()) or (1 if card.get("customized") else 0)
        # 画面上还能选，说明至少还能做 1 级（记账多记了）
        room = max(1, (cap or DEFAULT_ROOM) - used)
        out.append({"card": card, "room": room, "room_known": bool(cap) and (bool(known) or not card.get("customized")), "opts": opts})  # fmt: skip
    return out


def _booked(card: dict, deck: list | None) -> list[int]:
    """牌组里和选卡页这张卡同名的几张的下标，最像的在前（deck：ProduceState.deck 或账本里的 dict）。
    级数已经做满的不会出现在能定制的卡里，排最后；没有定制徽章的对到还没定制过的，带徽章的对到定制过的；再认强化一样的。"""
    get = lambda c, k: c.get(k) if isinstance(c, dict) else getattr(c, k, None)  # noqa: E731
    done, up = bool(card.get("customized")), int(card.get("upgrade") or 0)

    def rank(i: int) -> tuple:
        c = (deck or [])[i]
        cz, cup = get(c, "customize") or {}, int(get(c, "upgrade") or 0)
        cap = card_room(card.get("card_id"), cup)
        full = bool(cap) and sum(int(n) for n in cz.values()) >= cap
        return full, bool(cz or get(c, "customized")) != done, cup != up, i

    return sorted((i for i, c in enumerate(deck or []) if get(c, "card_id") == card.get("card_id")), key=rank)


def deck_index(card: dict, deck: list | None, taken=()) -> int | None:
    """选卡页的一张卡是牌组里的第几张，只在牌组里有同名卡时给（不然记账按卡 ID 找就行）。taken：这次已经对给别的同名卡的。"""
    same = _booked(card, deck)
    return next((i for i in same if i not in taken), same[0]) if len(same) > 1 else None


def max_cost(o: dict) -> int:
    """这张卡的总级数全用上最多花多少 P：级数可以分给几项，每项只能从下一级起按顺序做。o 是 offers() 的一条。"""
    best = [0] * (o["room"] + 1)  # best[n] = 最多做 n 级的最大花费
    for x in o["opts"]:
        costs = x["costs"]
        best = [max(best[n - k] + sum(costs[:k]) for k in range(min(n, len(costs)) + 1)) for n in range(len(best))]
    return best[-1]


def item(o: dict, levels: int, args: dict) -> dict:
    """offers 里的一项 + 要做几级 → 方案里的一项。args：CustomizeCard 的参数（取定制 ID 和画面序号）。"""
    return {"customize_id": args["customize_id"], "item_index": args["item_index"], "levels": levels, "costs": o["costs"][:levels]}  # fmt: skip


def _index(value, n: int) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        i = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return i if 0 <= i < n else None


def check(raw, offer_list: list[dict], p: int | None, slots: int, full=None) -> tuple[list[tuple[dict, list[tuple[dict, int]]]] | None, list[str]]:  # fmt: skip
    """LLM 的 plan → ([(offer, [(offer 里的定制项, 级数)])], 改动说明)。按顺序收，超出张数 / 这张卡的次数 / 这一项的级数 / P 的部分去掉。
    full(offer, 定制项) → 这一项至少要做几级才值得做（没有要求给 0）：做不到就整项去掉。
    格式不对、或者写了东西却没有一项能用时返回 None（调用方用默认方案）；空表是「一张都不做」。"""
    if not isinstance(raw, list):
        return None, ["plan 不是列表"]
    picked: dict[int, dict[int, int]] = {}
    notes: list[str] = []
    for e in raw:
        ci = _index(e.get("card"), len(offer_list)) if isinstance(e, dict) else None
        if ci is None:
            notes.append(f"没有这张卡：{e}")
            continue
        items = e.get("items")
        for it in items if isinstance(items, list) else []:
            oi = _index(it.get("item"), len(offer_list[ci]["opts"])) if isinstance(it, dict) else None
            n = _index(it.get("levels", 1), 100) if isinstance(it, dict) else None
            if oi is None or not n:
                notes.append(f"没有这一项：{it}")
                continue
            got = picked.setdefault(ci, {})
            got[oi] = got.get(oi, 0) + n
    out = []
    for ci, wants in picked.items():
        off = offer_list[ci]
        name = off["card"].get("name") or off["card"].get("card_id")
        if len(out) >= slots:
            notes.append(f"超过能定制的 {slots} 张，去掉 {name}")
            continue
        items, room = [], off["room"]
        for oi, want in wants.items():
            o, n, left = off["opts"][oi], 0, p
            for cost in o["costs"][: min(want, room)]:
                if left is not None and cost > left:
                    break
                left = None if left is None else left - cost
                n += 1
            if full is not None and n < full(off, o):
                notes.append(f"{name} 第 {oi} 项要做满才值，做不满就不做")
                continue
            p = left
            if n < want:
                notes.append(f"{name} 第 {oi} 项只能做 {n} 级（要 {want} 级）")
            if n:
                items.append((o, n))
                room -= n
        if items:
            out.append((off, items))
    return (None if raw and not out else out), notes
