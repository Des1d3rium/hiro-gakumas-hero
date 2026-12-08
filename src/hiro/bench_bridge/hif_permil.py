"""H.I.F 考试的三属性倍率：按三维 + スター性 + 场次推算，画面读数只用来核对（12-07 用户定的三层）。

1. 推算：进考试前就能算出三项倍率（三维、スター性在选行动页读到，场次和偶像已知）。
2. 核对：考前说明页 / 考试画面左上角 / 审查日程面板读到的倍率，和推算差 2% 以内就以推算为准；超出可能范围的是读错了，不用；
   差得多但在范围内的，这一项按读数（有的加成只加某一项），都记识别异常；
   两项以上读数朝同一方向偏同样的比例时，说明账号的审查参数加成 A 不是缺省值，按读数修正 A（三项一起跟着改）。
3. 兜底也校验：スター性没读到时按读数定出共同系数，没有可信读数就按スター性加成的合理范围给估算值，并标明是估算；
   不再用写死的参考倍率。

公式（GKMS：GakumasCLI engine/audition.py base_permils、engine/card_data.py effective_audition_parameter_permil、
produce/produce_effects.py star_bonus，按服务器回包核对过；float32 运算同客户端）：

    倍率 = ceil10( 基础 × (1 + A/1000) × (1 + (S + V)/1000) )
    基础 = 三维在本场得分曲线上插值（低于审查基准扣分）+ 1000，取整到 10   → hiro.bench_bridge.tower.score_bonus_permils
    S    = スター性加成：星 < BL 时 ceil(200 + 800·星/BL)，否则 min(2000, ceil(1000 + 1000·(星 − BL)/W))
    A    = 审查参数加成（账号的成长面板等，常见 500）；V = 投票加成（选拔 0）

攻略站题库 285 份 H.I.F 实战存档核对过结构：同一场里三项共用同一个系数，A = 500、S 封顶时正好 × 4.5（最常见，也是上限）。
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

import numpy as np

ATTRS = ("Vo", "Da", "Vi")
# 场次 → スター性加成的基准线 BL 和斜率分母 W（GKMS STAR_BONUS_LINE：选拔①②③、本战①②）
STAR_LINE = {
    "qualify-1": (50, 70),
    "qualify-2": (200, 145),
    "qualify-3": (400, 215),
    "r1": (600, 270),
    "r2": (800, 325),
}
DEFAULT_A = 500
A_MAX = 1000  # 判读数是否「可能」时 A 的上界（实测存档都 ≤ 500，放宽到 1000 免得误伤养成更高的账号）
S_MIN, S_MAX = 200, 2000
FALLBACK_S = 1900  # スター性没读到、也没有可信读数时的估算（题库存档 k 的中位数约 4.35 → S ≈ 1900）
AGREE = 0.02  # 读数和推算相差 2% 以内算一致
SAME_RATIO = 0.01  # 两项读数对推算的比例相差 1% 以内，算同一方向的偏差


def stage_of(label: str | None) -> str | None:
    """考试标签 → 场次键（qualify-1..3 / r1 / r2）；不是 H.I.F 的考试回 None。"""
    base = str(label or "").split("#", 1)[0].lower()
    return base if base in STAR_LINE else None


def star_bonus(stage: str | None, star: int | None) -> int | None:
    """スター性 → 加成千分比（200–2000）。场次不认识或星数未知回 None。"""
    if stage not in STAR_LINE or star is None:
        return None
    bl, w = STAR_LINE[stage]
    star = int(star)
    v = 200 + 800 * star / bl if star < bl else 1000 + 1000 * (star - bl) / w
    return min(S_MAX, math.ceil(v - 1e-9))


def _f32(x: float) -> float:
    return float(np.float32(x))


def effective(base: int, a: int, s: int, v: int = 0) -> int:
    """一项倍率（千分比）：同 GKMS effective_audition_parameter_permil（float32 运算，最后取整到 10）。"""
    x = _f32(_f32(1.0 + _f32(a / 1000.0)) * float(base))
    x = _f32(x * _f32(1.0 + _f32((s + v) / 1000.0)))
    return math.ceil(_f32(x / 10.0)) * 10


def bounds(base: dict, v: int = 0) -> dict:
    """按三维推算出的每项倍率的可能范围（A 在 0–A_MAX、S 在 200–2000）：读数超出就是读错了。"""
    return {k: (effective(b, 0, S_MIN, v), effective(b, A_MAX, S_MAX, v)) for k, b in base.items()}


@dataclass
class Resolved:
    permil: dict | None  # {Vo, Da, Vi} 千分比；None = 定不下来（三维没记账、读数也不全）
    source: str  # 推算 / 推算（A 按读数修正为 …）/ 读数定スター性加成 / 估算（…）/ 读数 / 无
    note: str = ""
    anomalies: list[str] = field(default_factory=list)
    a: int = DEFAULT_A  # 用的 A（读数修正过就是修正后的值，交回调用方记下来给后面几场用）
    s: int | None = (
        None  # 用的スター性加成（推算时由星数算出；只有封顶 2000 时修正出的 A 才可靠到能记下来：星数读旧了也不影响）
    )


def _complete(base: dict | None) -> bool:
    return bool(base) and all(int(base.get(k) or 0) > 0 for k in ATTRS)


def _match(base: dict, seen: dict, a_values, s_values, v: int) -> list[tuple[int, int]]:
    """哪些 (A, S) 组合能让每项读数都和公式算出来的一模一样。"""
    return [(a, s) for a in a_values for s in s_values if all(effective(base[k], a, s, v) == seen[k] for k in seen)]


def resolve(
    base: dict | None,
    seen: dict | None,
    *,
    star: int | None,
    stage: str | None,
    a: int = DEFAULT_A,
    v: int = 0,
) -> Resolved:
    """三层合起来：base = 三项基础值（tower.score_bonus_permils）；seen = 画面读到的倍率（每项最后一次读数，千分比）。"""
    seen = {k: int(x) for k, x in (seen or {}).items() if k in ATTRS and x and int(x) > 0}
    if base is None or not _complete(base):
        # 三维没记账：只能靠画面，三项都读到才给
        if len(seen) == 3:
            return Resolved(dict(seen), "读数", "三维没记账，用画面读数", a=a)
        return Resolved(None, "无", f"三维没记账，画面只读到 {sorted(seen)}", a=a)
    base = {k: int(base[k]) for k in ATTRS}
    anomalies: list[str] = []
    rng = bounds(base, v)
    ok = {}
    for k, x in seen.items():
        lo, hi = rng[k]
        if lo * (1 - AGREE) <= x <= hi * (1 + AGREE):
            ok[k] = x
        else:
            anomalies.append(f"{k} 读到 {x / 10:g}%，超出按三维推算的范围 {lo / 10:g}%–{hi / 10:g}%，不用")

    s = star_bonus(stage, star)
    if s is not None:
        pred = {k: effective(base[k], a, s, v) for k in ATTRS}
        off = {k: x for k, x in ok.items() if abs(x / pred[k] - 1) > AGREE}
        if not off:
            note = f"读数 {len(ok)} 项和推算一致" if ok else "画面没读到倍率"
            return Resolved(pred, "推算", note, anomalies, a, s)
        ratios = {k: x / pred[k] for k, x in off.items()}
        if len(off) >= 2 and max(ratios.values()) - min(ratios.values()) <= SAME_RATIO and len(off) == len(ok):
            # 两项以上朝同一方向偏同样的比例：账号的 A 不是这个值，按读数修正
            hits = _match(base, off, range(A_MAX + 1), (s,), v)
            if hits:
                a2 = hits[len(hits) // 2][0]
            else:
                r = statistics.median(ratios.values())
                a2 = max(0, min(A_MAX, round(((1 + a / 1000) * r - 1) * 1000)))
            fixed = {k: effective(base[k], a2, s, v) for k in ATTRS}
            why = f"读数 {sorted(off)} 都偏 {statistics.median(ratios.values()):.3f} 倍"
            return Resolved(fixed, f"推算（A 按读数修正为 {a2}）", why, anomalies, a2, s)
        # 差得多但在可能范围内：这一项用读数（有的加成只加某一项，GKMS effect_bonus_permils 按属性给；题库 505 份里约 3% 是这样），记异常
        got = dict(pred)
        for k, x in off.items():
            got[k] = x
            anomalies.append(
                f"{k} 读到 {x / 10:g}%，推算 {pred[k] / 10:g}%，差 {abs(x / pred[k] - 1):.0%}，这一项按读数"
            )
        return Resolved(got, "推算 + 读数", f"{sorted(off)} 和推算对不上，按读数", anomalies, a, s)

    # スター性没读到：用可信读数定出 S（三项共用），没有就估算
    if ok:
        hits = _match(base, ok, (a,), range(S_MIN, S_MAX + 1), v)
        if hits:
            s2 = hits[len(hits) // 2][1]
        else:
            ks = {k: x / base[k] for k, x in ok.items()}
            kmed = statistics.median(ks.values())
            for k, kk in ks.items():
                if abs(kk / kmed - 1) > AGREE:
                    anomalies.append(f"{k} 读到 {ok[k] / 10:g}%，和其他读数对不上，不用")
            s2 = round((kmed / (1 + a / 1000) - 1) * 1000) - v
            s2 = max(S_MIN, min(S_MAX, s2))
        got = {k: effective(base[k], a, s2, v) for k in ATTRS}
        return Resolved(
            got, "读数定スター性加成", f"スター性没读到，按读数 {sorted(ok)} 定出加成 {s2}‰", anomalies, a, s2
        )
    got = {k: effective(base[k], a, FALLBACK_S, v) for k in ATTRS}
    lo_hi = "；".join(f"{k} {rng[k][0] / 10:g}%–{rng[k][1] / 10:g}%" for k in ATTRS)
    return Resolved(
        got,
        "估算（スター性和倍率都没读到）",
        f"按スター性加成 {FALLBACK_S}‰ 估算，可能范围 {lo_hi}",
        anomalies,
        a,
        FALLBACK_S,
    )
