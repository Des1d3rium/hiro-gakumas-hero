"""这一局的编成 → 合成开局要的 P 道具 / 支援卡 / 回忆附魔（任务 ② 第 1 部分；设计稿 2026-11-12-rust-exam-search-design.md）。

来源（不读存档、不读种子）：
- P 道具：状态机记账 produce.items（PITEM_ACQUIRE / PITEM_CUSTOMIZE）；
- 支援卡：开局编成方案（conf/formation-plan.json）的 support.own + rental，等级 → 考试内强化概率（gakumas_exam.loadout.support_entry）；
- 回忆附魔：开局编成方案 memory.chosen 每份回忆的能力文字，对主数据 H.I.F 回忆技能的说明（「〇〇使用後、…眠気を除外…」按卡名对），
  开考第一帧的状态图标再核对一遍（start_skills：手动换过回忆、方案过期时以画面为准）。
拿不到的项给 None 以外的空值并写进 notes——不退回模板那一局的（任务 ① 查到的污染）。
"""

from __future__ import annotations

import difflib
import logging
import os
import re
from functools import lru_cache

logger = logging.getLogger("hiro.search.loadout")

HIF_TRIGGER = "p_trigger-start_audition-for_hif_memory"


@lru_cache(maxsize=1)
def hif_memory_skills() -> dict[str, str]:
    """H.I.F 回忆技能（考试附魔）→ 说明文字。"""
    from hiro.brain.cards import description_text
    from hiro.state.context import catalog

    rows = catalog().db.execute(
        "SELECT DISTINCT s.id, s.produceDescriptions FROM MemoryAbility a JOIN ProduceSkill s ON s.id = a.skillId AND s.level = a.level "
        "WHERE s.produceTriggerId1 = ?", (HIF_TRIGGER,)).fetchall()  # fmt: skip
    return {sid: description_text(d) for sid, d in rows}


_KEY = re.compile(r"以降\d+回まで、(.+?)使用後")
# H.I.F 考试附魔的能力文字（长的在画面上被截成「…もっとみる」，「使用後」常常读不到，只剩开头这截）
_EXAM_ABILITY = re.compile(r"使用後|除外|試験ごと|以降.{0,2}回まで")


def _norm(t: str) -> str:
    return re.sub(r"\s+", "", t or "").replace("＋", "+")


@lru_cache(maxsize=1)
def _skill_by_card() -> dict[str, str]:
    """卡名 → H.I.F 回忆技能 ID（主数据里每条技能认一张卡，卡名不重复）。"""
    return {_norm(m.group(1)): sid for sid, desc in hif_memory_skills().items() if (m := _KEY.search(desc))}


def start_skills(planned, statuses, *, first: bool) -> tuple[tuple[str, ...], str]:
    """开考时的回忆附魔 = 方案里的（planned）和画面核对后的结果 + 说明（没有要说的为空）。

    开考第一帧（first：第 1 回合、还没出过牌喝过饮料）状态栏里有卡名图标 + 「n回」的就是回忆附魔；之后出过的持续效果卡也用卡名图标，
    分不开，只信方案。画面和方案有重合：取并集（图标可能有没认出来的）；完全不同：图标都认出来了 = 方案过期，按画面；
    还有没认出的卡名图标：可能就是方案里那个，也取并集。画面一个都没认出：按方案。"""
    planned = tuple(planned or ())
    seen: list[str] = []
    unknown = any(not s.get("type") and not s.get("name") for s in statuses or ())
    for s in (statuses or ()) if first else ():
        if s.get("type") or not s.get("value") or s.get("unit") not in ("stack", "none", None):
            continue
        sid = _skill_by_card().get(_norm(s.get("name") or ""))
        if sid and sid not in seen:
            seen.append(sid)
    if not seen or set(seen) <= set(planned):
        return planned, ""
    names = {sid: card for card, sid in _skill_by_card().items()}
    shown = "、".join(names[s] for s in seen)
    if planned and not unknown and not set(seen) & set(planned):
        return tuple(seen), f"回忆附魔按开考画面（{shown}），和编成方案的不同"
    return planned + tuple(s for s in seen if s not in planned), f"回忆附魔按开考画面补（{shown}）"


def skills_from_abilities(texts: list[str]) -> list[str]:
    """回忆能力文字（OCR）→ H.I.F 回忆技能 ID：先按说明里的卡名找（文字是考试附魔那类、又出现这张卡的名字；被截断的也行），
    再按整段相似度（≥ 0.85）。属性词条等对不上的忽略。同技能只算一次（主数据 isUniqueActivation）。"""
    skills = hif_memory_skills()
    out: list[str] = []
    for raw in texts:
        t = _norm(raw)
        if not _EXAM_ABILITY.search(t):
            continue
        # 名字最早出现的那张、同一处取最长的：后半截的效果说明里也可能带别的卡名
        found = min(((t.find(n), -len(n), sid) for n, sid in _skill_by_card().items() if n in t), default=None)
        hit = found[2] if found else None
        if hit is None:
            scored = max(
                skills.items(), key=lambda kv: difflib.SequenceMatcher(None, _norm(kv[1]), t).ratio(), default=None
            )
            if scored and difflib.SequenceMatcher(None, _norm(scored[1]), t).ratio() >= 0.85:
                hit = scored[0]
        if hit and hit not in out:
            out.append(hit)
    return out


_CZ = None


def customize_counts(card_id: str, upgrade: int, customize: dict | None) -> list[int] | None:
    """一张卡的定制 {定制 ID: 次数} → 按主数据这张卡 produceCardCustomizeIds 顺序的次数列表（R2Setup 牌组项的第 3 位）。
    没有定制返回 None；定制 ID 不在这张卡的列表里的忽略（任务 ② 验证 2：デイドリーミング 定制后打出挂的是 enc03，不是 enc01）。"""
    global _CZ
    if not customize:
        return None
    if _CZ is None:
        from hiro.bench_bridge.advisor import _customize_ids

        _CZ = _customize_ids()
    ids = _CZ(card_id, int(upgrade or 0))
    counts = [int(customize.get(i) or 0) for i in ids]
    return counts if any(counts) else None


def parse_deck_entry(s: str) -> tuple:
    """「卡ID+强化/定制ID*次数」（gakumas-bench 题目写法）或 {id, upgrade_count, customizes}（bench 公开编成）→ (card_id, upgrade, {定制 ID: 次数})。"""
    if isinstance(s, dict):  # bench 交给算法的公开编成：{id, upgrade_count?, customizes?: [{id, customize_count}]}
        cz = {}
        for c in s.get("customizes") or []:
            cz[c["id"]] = cz.get(c["id"], 0) + int(c.get("customize_count") or 1)
        if (
            "produce_card_id" in s
        ):  # bench 模板展开后的 GKMS 写法（初 / N.I.A 题）：{produce_card_id, current_upgrade_count, customizes}
            up = s.get("current_upgrade_count", s.get("base_upgrade_count"))
            return s["produce_card_id"], int(up or 0), cz
        return s["id"], int(s.get("upgrade_count") or 0), cz
    head, _, cz = str(s).partition("/")
    cid, _, u = head.partition("+")
    out: dict = {}
    # 一张卡可以带多个定制，用「/」（bench 题目）或「,」连起来：卡ID+1/定制A/定制B（偶像之路对拍：只认逗号时两个定制都没生效，
    # 「強気に変更」→「強気 2 段」那个定制丢了，集中机制分数偏差就是它）
    for part in filter(None, re.split(r"[/,]", cz)):
        k, _, n = part.partition("*")
        out[k] = out.get(k, 0) + int(n or 1)
    return cid, int(u or 0), out


def supports_from_plan(plan: dict) -> list[dict]:
    """开局编成方案的支援卡（自有 + 租借）→ supportCardList 项。"""
    from hiro.sim.engine import master_commit

    from gakumas_exam.loadout import support_entry
    from gakumas_exam.master import shared

    m = shared(master_commit())
    sup = plan.get("support") or {}
    cards = list(sup.get("own") or []) + ([sup["rental"]] if sup.get("rental") else [])
    return [support_entry(m, c["support_card_id"], int(c.get("level") or 1)) for c in cards if c.get("support_card_id")]


def current_plan() -> dict | None:
    """这一局的开局编成方案；HIRO_FORMATION_PLAN=off / 读不了时 None。"""
    path = os.environ.get("HIRO_FORMATION_PLAN") or ""
    if path.lower() == "off":
        return None
    try:
        from hiro.brain.formation_plan import load

        return load(path or None)
    except Exception as e:  # noqa: BLE001
        logger.info("开局编成方案读不了：%s", e)
        return None


def _custom_items(produce: dict | None, idol: str | None) -> tuple:
    """账本里的 P 道具；定制 P 道具按偶像的计划改正（记账时不知道偶像，一律记成ロジック）。不知道偶像时照账本。"""
    from hiro.bench_bridge.advisor import _engine_on_path, _plan_number
    from hiro.brain import pitem

    items = tuple((produce or {}).get("items") or ())
    if not idol or not any(str(i).startswith("customize_pitem-") for i in items):
        return items
    _engine_on_path()  # _plan_number 查引擎的主数据；没进 sys.path 时它只返回 None
    n = _plan_number(idol)  # 2 センス / 3 ロジック / 4 アノマリー
    if n not in (2, 3, 4):
        logger.warning("偶像 %s 的计划查不到：定制 P 道具照账本的 ID（ロジック）", idol)
        return items
    return tuple(pitem.for_plan(i, f"{n - 1:02d}") for i in items)


def next_exam_enchants(produce: dict | None, idol: str | None) -> tuple[list[str], str | None]:
    """定制 P 道具「次の試験開始時」的加成 → (开考附魔 ID, 说明)。引擎只认「以降の試験開始時」那种（最后一段），这种要当开考附魔给；
    本战前一定换成最后一段，所以只有选拔要用。"""
    from hiro.brain import pitem

    produce = produce or {}
    seen = produce.get("pitem_triggers")
    try:
        items = _custom_items(produce, idol)
        if "pitem_triggers" in produce and seen is None:
            return [], None  # 没读到是哪一件：run_loadout 已说明
        out = [e for i in items for e in pitem.next_exam_enchants(i, seen or [])]
        old = ""
        if (seen is None or "unrecorded" in seen) and any(pitem.next_exam_enchants(i) for i in items):
            old = "没有触发记录（旧账本）" if seen is None else "之前的触发没记全（旧账本）"
    except Exception as e:  # noqa: BLE001  主数据不可用：少算这份加成，别的编成照用
        return [], f"定制 P 道具的「次の試験」加成查不到（{type(e).__name__}: {e}）：按没有搜"
    if not out and not old:
        return [], None
    said = f"定制 P 道具的「次の試験」加成 {len(out)} 份（{'、'.join(seen or [])}）"
    return out, f"{said}，{old}，可能少算" if old else said


def run_loadout(produce: dict | None, plan: dict | None, *, idol: str | None = None) -> tuple[dict, list[str]]:
    """{items, supports, skills}（都是 tuple，给 R2Setup）+ 说明。idol：偶像卡 ID，定制 P 道具按它的计划改正。"""
    notes: list[str] = []
    items = _custom_items(produce, idol)
    if "pitem_triggers" in (produce or {}) and (produce or {})["pitem_triggers"] is None:
        notes.append("定制 P 道具没读到选的是哪一件：按上一段的算，这一段的加成按没有搜")
    if not items:
        notes.append("P 道具没记账：按没有 P 道具搜")
    supports: tuple = ()
    skills: tuple = ()
    if not plan:
        notes.append("没有开局编成方案：支援卡 / 回忆附魔按没有搜")
    else:
        try:
            supports = tuple(supports_from_plan(plan))
        except Exception as e:  # noqa: BLE001
            notes.append(f"支援卡换算失败（{type(e).__name__}: {e}）：按没有搜")
        chosen = (plan.get("memory") or {}).get("chosen") or []
        if chosen and not any("abilities" in c for c in chosen):
            notes.append("编成方案里的回忆没存能力文字（旧方案）：回忆附魔按没有搜")
        texts = [t for c in chosen for t in c.get("abilities") or []]
        skills = tuple(skills_from_abilities(texts))
    return {"items": items, "supports": supports, "skills": skills}, notes
