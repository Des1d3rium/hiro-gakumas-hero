"""H.I.F カスタムPアイテム（P 道具背包）三选一（SELECT_PITEM）。

流程（seesaawiki H.I.F「カスタムPアイテム」，master ProduceCustomizeItem / ProduceCustomizeItemRelationship 核对）：
- 选拔①通过后取得背包：ポーチ（赤 / 緑 / 黄）；
- 选拔②后第一段定制（ぬいぐるみ）：黄 = ロボ / もじゃ / インコ / うさぎ（4 种随机出 3 个）；
- 选拔③后第二段定制（デコレーション）：花 / リボン / メダル / 羽（ロボ固定 3 选：花 / リボン / 羽）。

ID 规则：customize_pitem-<计划>-04-3-00<颜色>[_00-04-2-00<ぬいぐるみ>_<计划>-<计划>-1-001[_00-04-4-00<装饰>]]（master ProduceCustomizeItem 核对，11-14）。

社区建议（strategy/evidence/hif-guides-20261030.json）：
- 背包选黄（饮料）[seesaa][もなみ][もりし「ポーチ（黄）一択」]；赤（回体力）最差：「赤を選ぶくらいなら授業で眠気取得…おでかけで体力をキープ」[seesaa]；
- 第一段：ロボ（每次课程多拿饮料）> もじゃ（相談的饮料 / 强化折扣）[もなみ][もりし]；インコ、うさぎ 社区没有排序，只作兜底；
- 第二段：花（ロボ：选饮料获得；もじゃ：相談饮料 5 折）> リボン（もじゃ：强化 5 折）> メダル > 羽（「完全に邪魔」）[もなみ]。
"""

import re

COLOR = {"001": "赤", "002": "緑", "003": "黄"}
PLUSH = {"001": "くま", "002": "人形", "003": "ロボ", "004": "もじゃ", "005": "インコ", "006": "うさぎ"}
DECO = {"001": "花", "002": "リボン", "003": "メダル", "004": "羽"}
COLOR_KEY = {"red": "赤", "green": "緑", "yellow": "黄", "赤": "赤", "緑": "緑", "黄": "黄"}  # 识别层的 color 字段

POUCH_RANK = {"黄": 3, "緑": 2, "赤": 1}
PLUSH_RANK = {"ロボ": 4, "もじゃ": 3, "インコ": 2, "うさぎ": 1, "くま": 1, "人形": 1}
DECO_RANK = {"花": 4, "リボン": 3, "メダル": 2, "羽": 1}
WHY = {
    "黄": "背包选黄（饮料）：社区一致推荐 [seesaa][もなみ][もりし]",
    "緑": "没有黄时选緑（P 点）",
    "赤": "赤（回体力）社区评价最低 [seesaa]",
    "ロボ": "ロボ：每次课程后多拿一瓶饮料，第二段必能选花 [もなみ][もりし]",
    "もじゃ": "もじゃ：相談时拿饮料与折扣，ロボ不在时的首选；选了要记得最后一天去相談 [もなみ][もりし]",
    "花": "花：ロボ = 选饮料获得，もじゃ = 相談饮料 5 折 [もなみ]",
    "リボン": "リボン：没有花时的次选（もじゃ = 相談强化 5 折）[もなみ]",
    "メダル": "メダル：社区未推荐",
    "羽": "羽：社区认为不需要（追加卡会让牌组变大）[もなみ]",
}

_ID = re.compile(r"customize_pitem-\d+-04-3-(\d{3})(?:_00-04-2-(\d{3})_0[1-3]-0[1-3]-1-001(?:_00-04-4-(\d{3}))?)?$")
_NAME = re.compile(r"^(花|リボン|メダル|羽)?(ポーチ|くま|人形|ロボ|もじゃ|インコ|うさぎ)（(赤|緑|黄)）$")


def parse(item: dict) -> dict | None:
    """识别结果的一项（{item_id?, name?, color?}）→ {stage, color, plush, deco}；stage ∈ pouch / plush / deco。认不出返回 None。
    优先级 item_id > name > color；只有 color（red / yellow / green）时视为取得背包阶段。"""
    if m := _ID.match(item.get("item_id") or item.get("id") or ""):
        color, plush, deco = COLOR.get(m.group(1)), PLUSH.get(m.group(2) or ""), DECO.get(m.group(3) or "")
    elif m := _NAME.match((item.get("name") or "").strip()):
        deco, base, color = m.group(1), m.group(2), m.group(3)
        plush = None if base == "ポーチ" else base
    elif (color := COLOR_KEY.get(str(item.get("color") or "").strip().lower())) is not None:
        plush, deco = None, None  # 识别只给颜色：取得背包阶段（ポーチ）
    else:
        return None
    stage = "deco" if deco else "plush" if plush else "pouch"
    return {"stage": stage, "color": color, "plush": plush, "deco": deco}


def custom_id(p: dict, plan: str = "02") -> str | None:
    """parse 的结果 → 定制 P 道具的 master ID（任务 ② 记账：搜索起点要带这一局的 P 道具）。主数据里没有这个 ID 时返回 None。
    plan：01 センス、02 ロジック、03 アノマリー。记账时不知道偶像，先按缺省记；用的时候（hiro.search.loadout.run_loadout）按偶像改正。"""
    code = lambda table, v: next((k for k, x in table.items() if x == v), None)  # noqa: E731
    color = code(COLOR, p.get("color"))
    if color is None:
        return None
    out = f"customize_pitem-{plan}-04-3-{color}"
    if p.get("plush"):
        plush = code(PLUSH, p["plush"])
        if plush is None:
            return None
        out += f"_00-04-2-{plush}_{plan}-{plan}-1-001"
        if p.get("deco"):
            deco = code(DECO, p["deco"])
            if deco is None:
                return None
            out += f"_00-04-4-{deco}"
    try:
        from hiro.state.context import catalog

        return out if catalog().by_id("ProduceCustomizeItem", out) else None
    except Exception:  # noqa: BLE001  主数据不可用：不确认，照拼的给
        return out


def score(p: dict) -> int:
    if p["stage"] == "pouch":
        return POUCH_RANK.get(p["color"], 0)
    if p["stage"] == "plush":
        return PLUSH_RANK.get(p["plush"], 0)
    return DECO_RANK.get(p["deco"], 0)


def reason(p: dict) -> str:
    key = {"pouch": p["color"], "plush": p["plush"], "deco": p["deco"]}[p["stage"]]
    return WHY.get(key, "社区未提及")


def for_plan(item_id: str, plan: str) -> str:
    """定制 P 道具 ID 换成这个计划的写法（同颜色、同一段）；不是定制道具、或主数据里没有时原样返回。"""
    p = parse({"item_id": item_id}) if str(item_id).startswith("customize_pitem-") else None
    return (custom_id(p, plan) if p else None) or item_id


# 育成中的触发条件（ProduceCustomizeItem.produceTriggerId）→ 日程行动
_TRIGGERS = {
    "p_trigger-end_lesson-lesson": "lesson",
    "p_trigger-start_shop": "shop",
    "p_trigger-end_step_event_activity": "outing",
    "p_trigger-end_present-for_nia_master": "present",
}


def day_trigger(step_type: str | None) -> str | None:
    """日程页选的行动（ProduceNext 的 step_type）会触发哪一类定制 P 道具；授業 / 休息等不触发，返回 None。"""
    t = str(step_type or "")
    if t.startswith("OpenLesson"):
        return "lesson"
    return {"Shop": "shop", "EventActivity": "outing", "Present": "present"}.get(t)


def next_exam_enchants(item_id: str, triggers: list[str] | None = None) -> list[str]:
    """「次の試験開始時」的加成 → 下一场的开考附魔 ID，触发几次就几份（不超过「プロデュース中N回」）。
    triggers：拿到这一段之后的触发记录，每项「类别@第几天」（produce.pitem_triggers）；不给 = 触发满。
    最后一段是「以降の試験開始時」（ExamPermanentAuditionStatusEnchant），引擎按道具自己算，这里不返回。"""
    from hiro.state.context import catalog

    row = next(iter(catalog().by_id("ProduceCustomizeItem", item_id)), None)
    if not row:
        return []
    want = _TRIGGERS.get(row.get("produceTriggerId") or "")
    cap = int(row.get("produceEffectTriggerCount") or 1)
    n = cap if triggers is None else min(cap, sum(t.split("@")[0] == want for t in triggers))
    effects = [e for i in row.get("produceEffectIds") or [] for e in catalog().by_id("ProduceEffect", i)]
    once = [
        e["produceExamStatusEnchantId"]
        for e in effects
        if e.get("produceEffectType") == "ProduceEffectType_ExamStatusEnchant" and e.get("produceExamStatusEnchantId")
    ]
    return once * n
