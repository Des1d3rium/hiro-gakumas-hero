"""点了牌、游戏没收，画面却因为别的原因变了（固有道具扣体力、上一张牌这时才加分）：不能记成打出
（12-28 选拔 3 第 1 回合 静かな意志+、本战 R2 第 1 回合 成功への道筋+，各差一张牌，引擎跟着错）。
没看到 SELECT、没点第二下的出牌才核对；真打出去的不能判成没打出去。"""

from types import SimpleNamespace as NS

import hiro.exec.exam as ex
from hiro.contracts import Action
from hiro.contracts import Decision as DC

import pytest

A, B, C = ("p_a", 1), ("p_b", 1), ("p_c", 0)
QUIET, DRAW = "集中+4", "手札をすべて入れ替える"


def _hand(*cards):
    return [{"card_id": c, "upgrade": u} for c, u in cards]


def _frame(*cards, remaining=12, hp=32, hand=True):
    return NS(img="img", remaining=remaining, hp=hp, genki=0, cards=list(cards), drinks=[], t=0.0,
              hand=_hand(*cards) if hand else None, signature=(remaining, hp, cards))  # fmt: skip


@pytest.fixture
def screen(monkeypatch):
    """之后依次截到的画面；放完了一直是最后一帧。"""
    t = [0.0]
    box = NS(frames=[], selects=[], clicks=[], t=t)

    def shot():
        t[0] += 0.1
        return box.frames.pop(0) if len(box.frames) > 1 else box.frames[0]

    monkeypatch.setattr(ex, "device", NS(screenshot=shot, click=lambda *a: box.clicks.append(a)))
    monkeypatch.setattr(ex, "Frame", lambda img: img)
    monkeypatch.setattr(ex, "_selects", lambda img: box.selects)
    monkeypatch.setattr(ex, "active_clock", lambda: t[0])
    monkeypatch.setattr(ex, "sleep", lambda s: t.__setitem__(0, t[0] + s))
    monkeypatch.setitem(ex.WAIT_INFO, "select", False)
    monkeypatch.setitem(ex.WAIT_INFO, "dialog", False)
    return box


def _check(screen, before, slot, *after, text=QUIET):
    screen.frames = list(after)
    return ex._play_not_taken(before, slot, confirmed=False, text=text)


def test_hand_unchanged_only_hp_dropped(screen):
    assert _check(screen, _frame(A, B), 0, _frame(A, B, hp=30)) is True
    assert _check(screen, _frame(A, A, B), 2, _frame(A, A, B, hp=30)) is True  # 点的是最右一张
    assert screen.clicks == []  # 只判断，不在这里补点


def test_card_left_hand(screen):
    assert _check(screen, _frame(A, B), 0, _frame(B, hp=30)) is False
    assert (
        _check(screen, _frame(A), 0, _frame(remaining=12), _frame(A, remaining=11)) is False
    )  # 打完最后一张，换了回合


def test_redraw_same_card_changes_order(screen):
    """打出后立刻抽到同名卡：新抽的排在最右边，顺序变了。"""
    assert _check(screen, _frame(A, B), 0, _frame(B, A), text=DRAW) is False


def test_redraw_same_card_at_the_end_is_ambiguous(screen):
    """点的那张右边没有别的卡，抽回同名卡后看起来一模一样：会动手牌的牌说不准，照旧算打出；不动手牌的牌不会这样。"""
    assert _check(screen, _frame(B, A), 1, _frame(B, A), text=DRAW) is False
    assert _check(screen, _frame(B, A, A), 1, _frame(B, A, A), text=DRAW) is False
    assert _check(screen, _frame(B, A), 1, _frame(B, A), text=None) is False  # 不知道效果：说不准
    assert _check(screen, _frame(A, B), 0, _frame(A, B), text=DRAW) is True  # 右边有别的卡：不会原样


def test_stale_hand_frame_is_not_enough(screen):
    """打出后头一帧还是旧手牌（残影），下一帧才变：要连着两帧都没变才算。"""
    assert _check(screen, _frame(A, B), 0, _frame(A, B), _frame(B)) is False


def test_animation_frames_are_skipped(screen):
    gone, unread = _frame(A, B, remaining=None), _frame(A, B, hand=False)
    assert _check(screen, _frame(A, B), 0, _frame(A, B), gone, unread, _frame(A, B), _frame(A, B)) is True
    screen.t[0] = 0.0
    assert _check(screen, _frame(A, B), 0, unread) is False  # 一直读不出：没有证据
    assert screen.t[0] < ex.TURN_END_CHECK_S + 1


def test_unread_cards(screen):
    none = (None, None)
    assert _check(screen, _frame(none, B), 0, _frame(none, B)) is False  # 点的那张没认出：不判
    assert _check(screen, _frame(A, none), 0, _frame(A, none)) is True
    assert _check(screen, _frame(A, none), 0, _frame(A, none), text=DRAW) is False  # 右边那张可能也是 A
    assert _check(screen, _frame(A, B), 0, _frame(("p_a", 0), B)) is False  # 强化变了：发生过事情


def test_other_evidence_wins(screen, monkeypatch):
    same = _frame(A, B), 0, _frame(A, B)
    assert ex._play_not_taken(same[0], 0, confirmed=True, text=QUIET) is False
    screen.selects = [object()]  # 卡停在选中态：下一轮的 SELECT 兜底会把它打出去
    assert _check(screen, *same) is False
    screen.selects = []
    for k in ("select", "dialog"):  # 等变化时补点过 SELECT / 按过确认框：牌正在打出
        monkeypatch.setitem(ex.WAIT_INFO, k, True)
        assert _check(screen, *same) is False
        monkeypatch.setitem(ex.WAIT_INFO, k, False)


def test_wait_change_tells_dialog_from_change(monkeypatch):
    monkeypatch.setattr(ex, "device", NS(screenshot=lambda: _frame(A)))
    monkeypatch.setattr(ex, "Frame", lambda img: img)
    monkeypatch.setattr(ex, "_handle_dialogs", lambda img, select=True: True)
    assert ex._wait_change(_frame(A).signature) is True and ex.WAIT_INFO["dialog"] is True
    assert ex._wait_change(("别的",)) is True and ex.WAIT_INFO["dialog"] is False


# ---------------------------------------------------------------- 整个考试循环
class Loop:
    n = 0

    def __init__(self, interval):
        type(self).n = 0

    def __iter__(self):
        return self

    def __next__(self):
        type(self).n += 1
        if self.n > 30:
            raise StopIteration


class Advisor:
    def __init__(self):
        self.calls = []

    def on_round_start(self, n, ctx): ...

    def on_round_end(self, result): ...

    def decide(self, state, memory, previews, legal):
        return DC(Action.play_card(0), "测试", "rule")

    def executed(self, action):
        self.calls.append("executed")

    def not_executed(self, action, why):
        self.calls.append(why)


def _exam(monkeypatch, screen, after):
    before = _frame(A, B)
    card = NS(card_id="p_a", upgrade=1, name="A", slot=0, text=QUIET)
    state = NS(hand=[card], drinks=[], legal_actions=lambda: ["play:0"])
    commits, logs = [], []
    memory = NS(turn=1, last_remaining=None, history=[], plan=["旧计划"], blocked=[], max_hp=None)
    brain = NS(profile=NS(idol_id="i"), new_memory=lambda e: memory, commit=lambda s, m, d: commits.append(d.action))
    source = NS(begin=lambda c: None, read=lambda f, m: (state, None), confidence=lambda: "screen", previews=lambda s: None,
                executed=lambda a, r: commits.append("source"), end=lambda r: None)  # fmt: skip
    screen.frames = [after]
    monkeypatch.setattr(ex, "Loop", Loop)
    monkeypatch.setattr(ex, "_handle_dialogs", lambda img, slow=False, select=True: False)
    monkeypatch.setattr(ex, "_settle_fast", lambda img, **kw: before)
    monkeypatch.setattr(ex, "_stable_frame", lambda **kw: before)
    monkeypatch.setattr(ex, "_stale_before_tap", lambda f: None)
    monkeypatch.setattr(ex, "_execute", lambda d, f: ex.PLAY_RESULT.__setitem__("confirmed", False) or [[223, 1010]])
    monkeypatch.setattr(ex, "_play_missed", lambda f, c, observable=True: False)
    monkeypatch.setattr(ex, "_screen_slot", lambda f, s, d: d.slot)
    adv = Advisor()
    done = iter([False, True])
    ex.run_exam(
        brain, "qualify-3", NS(log=lambda k, **kw: logs.append(k)), lambda img: next(done), source=source, advisor=adv
    )
    return commits, adv.calls, logs, memory


def test_exam_loop_does_not_book_untaken_play(monkeypatch, screen):
    commits, calls, logs, memory = _exam(monkeypatch, screen, _frame(A, B, hp=30))
    assert commits == [] and memory.plan == []
    assert len(calls) == 1 and "手牌没变" in calls[0]
    assert "battle_play_not_taken" in logs and "battle_play_missed_turn_end" not in logs


def test_exam_loop_books_real_play(monkeypatch, screen):
    commits, calls, logs, _ = _exam(monkeypatch, screen, _frame(B, hp=30))
    assert commits == ["play:0", "source"] and calls == ["executed"] and "battle_play_not_taken" not in logs


def test_no_master_data_counts_as_unknown_card(monkeypatch):
    """没装主数据时按「查不到这张牌」处理，不能让考试循环抛错停下。"""
    from hiro import master
    from hiro.state.catalog import CatalogUnavailable

    def missing(*a):
        raise CatalogUnavailable("没有主数据")

    monkeypatch.setattr(master, "card", missing)
    assert ex._master_card("p_a", 1) is None
    assert ex._play_observable("p_a", 1) is True
