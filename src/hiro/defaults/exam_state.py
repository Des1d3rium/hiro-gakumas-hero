"""ExamStateSource 默认实现：画面识别 + 状态机记账（confidence = "screen"，牌库顺序未知）。

流程：识别层读整帧（hiro.vision.hif.read_hif_exam）→ Observation → reduce → GameState.exam（契约字段）→ BattleState。
- 读不到的字段保持 None，BattleState / 提示词标「未识别」，不猜。
- 识别给的手牌与执行器定位的手牌（frame.cards，点击用）张数相同时用识别的（带强化次数）；张数对不上时退回执行器的读数。
- 过场白光帧（识别 hand_layout="overlay"，压暗的牌被抬亮、可打性不可信）：返回 (None, "hand_overlay")，执行器等稳重截。

frame 是执行器的帧对象（鸭子类型）：.img、.cards（每个有 .card / .available）、.drinks（[(饮料, 位置)]）、
.remaining / .hp / .genki，可选 .hand（识别层单独读出的手牌）和 .hand_views()。
"""

from __future__ import annotations

import time
from typing import Any

from hiro.brain.cards import card_view, drink_view
from hiro.brain.state import REMAINING_MAX, BattleState, ExamMemory, exam_kwargs, plausible_remaining

OVERLAY_LAYOUTS = ("overlay",)


def read_screen(img) -> dict:
    """识别层的考试读数；识别异常不能打断考试，返回 {error}，observation 会把它记进 field_meta。"""
    try:
        from hiro.vision.hif import read_hif_exam
    except ImportError as e:  # 识别层没装
        return {"error": f"识别层不可用：{e!r}"}
    try:
        return read_hif_exam(img)
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)}


def screen_fields(raw: dict, session=None, img=None) -> dict:
    """识别读数 → GameState.exam（契约字段）。有 session 时写进主循环状态，只取这一帧写进去的字段（旧值不冒充本帧读数）。"""
    if session is not None:
        obs = session.observe(scene="HIF_EXAM", area="produce", img=img, fields=raw)
        st = session.state
        return {k: v for k, v in (st.exam or {}).items()
                if (src := st.sources.get(f"exam.{k}")) is not None and src.seq == obs.seq and src.origin == "screen"}  # fmt: skip
    from hiro.contracts import GameState
    from hiro.loop.reduce import reduce
    from hiro.vision.observe import observation

    st = reduce(GameState(), observation(0, time.time(), "HIF_EXAM", raw, area="produce"))
    return dict(st.exam or {})


def hand_mismatch(a: list, b: list) -> list[str]:
    """张数相同时，两边卡 ID 不同的槽位（「识别名≠执行器名」）。"""
    return [
        f"{i}:{x.name}≠{y.name}"
        for i, (x, y) in enumerate(zip(a, b))
        if x.card_id and y.card_id and x.card_id != y.card_id
    ]


def gate_remaining(memory: ExamMemory, candidates: list, conflicts: list[str] | None = None) -> int | None:
    """本拍的剩余回合（N352）：候选依次是识别读数、执行器读数（Frame.remaining，识别读不到时原本就用它）。先取和上一次采信的
    （memory.last_remaining）相同或差 1 的；没有再取 plausible_remaining 放行的（上跳 = 新的一场、连续两拍对得上）。都不放行：本拍按
    未识别处理，沿用上一次的值，读数记进 memory.pending_remaining 等下一拍。12-15 job 1d2f 那一拍识别读成 1、执行器读的是 10，就取 10。
    超过 REMAINING_MAX 的候选当没读到；都没读到时 None（不猜）。

    上跳 2 以上的依据只有 (a)（上一次采信的 ≤ 2），不传 left_exam：一个 ExamMemory 只管一场考试（exec.exam.run_exam 每场
    brain.new_memory；结算页 ended / EXAM_END_PAGES 就退出循环；读回的记忆遇到画面剩余回合更大时丢掉重开；场次按审查日程面板改了也
    重开），考试循环里不会点再挑戦，进到下一场时 last_remaining 是 None、第一拍直接采信。所以同一个记忆里的上跳只可能是读错。"""
    seen = [c for i, c in enumerate(candidates) if c is not None and c not in candidates[:i]]
    over = [c for c in seen if c > REMAINING_MAX]
    seen = [c for c in seen if c <= REMAINING_MAX]
    if over and conflicts is not None:
        conflicts.append(f"剩余回合读数 {over} 超过任何模式的回合数上限 {REMAINING_MAX}，按未识别处理")
    if not seen:
        memory.unread_remaining += 1
        return None
    judged = [(c, *plausible_remaining(memory.last_remaining, c, memory.pending_remaining, resync=memory.resync_turn,
                                       unread=memory.unread_remaining)) for c in seen]  # fmt: skip
    rejected = [why for _, got, _, why in judged if got is None and why]
    for _, got, pending, why in sorted((j for j in judged if j[1] is not None), key=lambda j: j[3] is not None):
        memory.pending_remaining, memory.unread_remaining = pending, 0
        if conflicts is not None and (notes := [*rejected, why] if why else rejected):
            conflicts.append("；".join(notes) + f"；本拍采用 {got}")
        return got
    memory.pending_remaining = seen[0]
    if conflicts is not None and rejected:
        conflicts.append("；".join(rejected) + f"；本拍沿用 {memory.last_remaining}")
    return memory.last_remaining


def screen_state(memory: ExamMemory, profile, exam_fields: dict, frame=None, *, target_score: int | None = None,
                 conflicts: list[str] | None = None) -> BattleState:  # fmt: skip
    """GameState.exam（+ 执行器的帧）→ BattleState（截图来源）。"""
    kw = exam_kwargs(exam_fields)
    if frame is not None:
        loc_hand = [
            card_view(i, c.card if c else None, available=bool(c and c.available)) for i, c in enumerate(frame.cards)
        ]
        recognized = exam_fields.get("hand") is not None and len(kw["hand"]) == len(loc_hand)
        if not recognized and getattr(frame, "hand", None) is not None:
            kw["hand"], recognized = frame.hand_views(), True
        if not recognized:
            if conflicts is not None:
                conflicts.append(
                    f"考试手牌：识别 {[c.name for c in kw['hand']]} ≠ 执行器 {[c.name for c in loc_hand]}，采用执行器（点击按它的槽位）"
                )
            kw["hand"] = loc_hand
            kw["drinks"] = [drink_view(i, dr) for i, (dr, _) in enumerate(frame.drinks)]
        else:
            if conflicts is not None and (diff := hand_mismatch(kw["hand"], loc_hand)):
                conflicts.append(f"考试手牌：识别与执行器不一致 {diff}，采用识别（执行器只用于点击位置）")
            if len(kw["drinks"]) != len(frame.drinks):
                kw["drinks"] = [drink_view(i, dr) for i, (dr, _) in enumerate(frame.drinks)]
        for k, v in (("hp", frame.hp), ("genki", frame.genki)):
            if kw[k] is None:
                kw[k] = v
    kw["remaining_turns"] = gate_remaining(
        memory, [kw["remaining_turns"], getattr(frame, "remaining", None) if frame is not None else None], conflicts
    )
    memory.observe_turn(kw["remaining_turns"])
    return BattleState.build(memory, profile, target_score=target_score, source="screen", **kw)


class ScreenExamStateSource:
    """考试局面只从画面来；不提供预演。"""

    def __init__(self):
        self.profile = None
        self.target_score: int | None = None
        self.session = None
        self.last_raw: dict | None = None

    def begin(self, context: dict[str, Any]) -> None:
        """context：profile（IdolProfile）/ target_score / session（hiro.loop.session.Session，可选）。"""
        ctx = context or {}
        self.profile = ctx.get("profile")
        self.target_score = ctx.get("target_score")
        self.session = ctx.get("session")

    def read(self, frame: Any, memory: Any) -> tuple[Any | None, str]:
        raw = getattr(frame, "raw", None) or read_screen(frame.img)
        self.last_raw = raw
        if isinstance(raw, dict) and raw.get("hand_layout") in OVERLAY_LAYOUTS:
            return None, "hand_overlay"
        fields = screen_fields(raw, self.session, img=getattr(frame, "img", None))
        conflicts = self.session.state.conflicts if self.session is not None else None
        state = screen_state(memory, self.profile, fields, frame, target_score=self.target_score, conflicts=conflicts)
        return state, "screen"

    def confidence(self) -> str:
        return "screen"

    def executed(self, action, result) -> None:
        """画面来源不续推：下一帧重新读。"""

    def previews(self, state: Any) -> list | None:
        return None

    def end(self, result: dict[str, Any] | None) -> None:
        self.last_raw = None
