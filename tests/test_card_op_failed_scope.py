"""N328（12-14 Windows 第 89 张 有村麻央 初 LEGEND，job 20261214-112753-06e4）：授業トラブル项之后的「チェンジ」选卡页被判成删卡页（N330），
按删卡规则选了眠気，游戏不让换トラブル卡，点了 10 s 页面没关 → 眠気记进 HifCore.op_failed["remove"]（类属性、整局有效）→ 6 分钟后相談删卡
对话框先按 op_failed 滤掉眠気，决策只能在剩下的里挑，125P 删了輝くキミへ，眠気还在。
op_failed 原意是 q10 满级卡强化不了别再试（强化失败记整局）；删卡失败只在当次事件 / 当次相談内有效（同一事件里重新决策时仍跳过那张）。"""

from types import SimpleNamespace as NS

from hiro.contracts import Action, ActionKind, Decision, ExecutionResult, GameState

import pytest


def _core(monkeypatch, decisions, seen):
    pytest.importorskip("kaa")  # 策略钩子导入时就要 KAA
    from hiro.produce import hif
    from hiro.vision.ocr import Box, Text

    monkeypatch.setattr(hif, "screen_texts", lambda *a, **k: [Text("キャンセル", Box(155, 1150, 175, 1170))])
    monkeypatch.setattr(hif, "device", NS(click=lambda *r: None, screenshot=lambda: None))
    monkeypatch.setattr("hiro.produce.card_ops.CARD_OP_REGION", {"enhance": None, "remove": None})
    monkeypatch.setattr("hiro.produce.card_ops.confirm_skip_after_cancel", lambda **k: None)
    monkeypatch.setattr(hif, "sleep", lambda x: None)
    monkeypatch.setattr(hif.HifCore, "op_failed", {})
    fresh = {"cards": [{"card_id": "x"}, {"card_id": "y"}], "cancelable": True}

    def observe(**k):  # 真的 observe 每次重读画面：卡格是整副（钩子再按 op_failed 滤）
        s.state = GameState(page_fields=dict(fresh))
        return "obs"

    s = NS(
        state=GameState(page_fields=dict(fresh)),
        observe=observe,
        verify=lambda a, **k: ExecutionResult(action=a, ok=True),
        record=lambda *a, **k: None,
        recover=lambda *a, **k: None,
    )

    def decide(page, state):
        seen.append([c["card_id"] for c in state.page_fields["cards"]])
        return decisions.pop(0)

    h = hif.HifCore.__new__(hif.HifCore)
    h.s, h.deciders = s, NS(decide=decide)
    h._scan_change_deck = lambda *a, **k: False
    h._stop = lambda page, why, **k: (_ for _ in ()).throw(RuntimeError(why))
    return h


def _pick(kind, cid):
    return Decision(Action(kind, {"card_id": cid, "index": 0, "upgrade": 0}), f"选 {cid}", "rule", 0.7)


def _cancel(kind):
    return Decision(Action(kind, {"cancel": True}), "没有可选的卡", "rule", 0.7)


def test_remove_failure_does_not_carry_to_next_event(monkeypatch):
    """上一个删卡事件里删不成的卡（眠気在チェンジ页上），下一个事件还能选；同一事件里重新决策时仍跳过它。"""
    seen = []
    k = ActionKind.REMOVE_CARD
    h = _core(monkeypatch, [_pick(k, "x"), _cancel(k), _pick(k, "x")], seen)
    done = []
    monkeypatch.setattr("hiro.produce.card_ops.remove_card", lambda ctx, cid: done.append(cid) and False)
    h._card_event("SKILL_CARD_REMOVAL", None, "remove_card")  # x 删不成 → 同一事件重新决策（x 已滤掉）→ 取消
    assert seen == [["x", "y"], ["y"]]
    monkeypatch.setattr("hiro.produce.card_ops.remove_card", lambda ctx, cid: done.append(cid) or True)
    h._card_event("SKILL_CARD_REMOVAL", None, "remove_card")
    assert seen[2] == ["x", "y"] and done == ["x", "x"]  # 改前：第二个事件 cards 里没有 x


def test_remove_failure_visible_to_later_consult_dialog(monkeypatch):
    """事件里删不成的卡，之后相談删卡对话框（_choose_dialog_card）也照常能选（N328 原样：这里被滤掉，删了别的卡）。"""
    seen = []
    k = ActionKind.REMOVE_CARD
    h = _core(monkeypatch, [_pick(k, "x"), _cancel(k), _pick(k, "x")], seen)
    monkeypatch.setattr("hiro.produce.card_ops.remove_card", lambda ctx, cid: False)
    h._card_event("SKILL_CARD_REMOVAL", None, "remove_card")
    assert h._choose_dialog_card("remove", [{"card_id": "x"}, {"card_id": "y"}]) == "x"
    assert seen[-1] == ["x", "y"]


def test_enhance_failure_still_kept_for_the_whole_run(monkeypatch):
    """强化失败（q10：满级卡识别没读出「+」）照旧记整局：下一个事件、相談对话框都不再给决策。"""
    seen = []
    k = ActionKind.ENHANCE_CARD
    h = _core(monkeypatch, [_pick(k, "x"), _cancel(k), _cancel(k), _cancel(k)], seen)
    monkeypatch.setattr("hiro.produce.card_ops.enhance_card", lambda ctx, cid: False)
    h._card_event("SKILL_CARD_ENHANCE", None, "enhance_card")
    h._card_event("SKILL_CARD_ENHANCE", None, "enhance_card")
    h._choose_dialog_card("enhance", [{"card_id": "x"}, {"card_id": "y"}])
    assert seen == [["x", "y"], ["y"], ["y"], ["y"]]
