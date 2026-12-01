"""N143（CodeRabbit #285）：点按钮的中断处理器点了框没关，会每拍重复点、吃掉这一拍，看门狗永远等不到「没进展」。
同一个处理器连着处理超过 STREAK_MAX_S 就不再拦。"""

from types import SimpleNamespace as NS

from hiro.runtime import interrupts


def _rt(now):
    return NS(clock=lambda: now[0])


def stuck_box(frame, rt):
    return "点了某个框"


def other(frame, rt):
    return None


def test_stuck_handler_released_after_cap():
    now = [0.0]
    rt = _rt(now)
    chain = (stuck_box, other)
    assert interrupts.check(None, rt, chain) == "点了某个框"
    now[0] = interrupts.STREAK_MAX_S - 1
    assert interrupts.check(None, rt, chain) == "点了某个框"
    now[0] = interrupts.STREAK_MAX_S + 1
    assert interrupts.check(None, rt, chain) is None  # 不再拦：交回判页 / 看门狗


def test_streak_resets_when_handler_stops():
    now, state = [0.0], {"on": True}
    rt = _rt(now)

    def flaky(frame, rt):
        return "点了" if state["on"] else None

    chain = (flaky,)
    assert interrupts.check(None, rt, chain)
    now[0] = 80.0
    state["on"] = False
    assert interrupts.check(None, rt, chain) is None  # 有一拍没处理：重新计时
    state["on"] = True
    now[0] = 150.0
    assert interrupts.check(None, rt, chain) == "点了"


def test_exempt_handlers_not_capped():
    now = [0.0]
    rt = _rt(now)

    def comm(frame, rt):  # 名字在 STREAK_EXEMPT 里：自己有上限
        return "点リトライ"

    assert interrupts.check(None, rt, (comm,))
    now[0] = 10 * interrupts.STREAK_MAX_S
    assert interrupts.check(None, rt, (comm,)) == "点リトライ"


def test_capped_handler_not_called_during_cooldown_then_rearmed():
    """超时后冷却期内不再调用它（调用就会点按钮：主循环判页 / 兜底同一帧再点一次，一拍两方动手，#292 review）；
    冷却完重新给它机会，再卡住还会再记一次警告。"""
    now, calls = [0.0], []
    rt = _rt(now)

    def stuck(frame, rt):
        calls.append(now[0])
        return "点了"

    chain = (stuck,)
    assert interrupts.check(None, rt, chain) == "点了"
    now[0] = interrupts.STREAK_MAX_S + 1
    interrupts.check(None, rt, chain)  # 这一拍认定卡住
    n = len(calls)
    now[0] = interrupts.STREAK_MAX_S + 5
    assert interrupts.check(None, rt, chain) is None and len(calls) == n  # 冷却中：不调用、不拦
    now[0] = 3 * interrupts.STREAK_MAX_S + 10
    assert interrupts.check(None, rt, chain) == "点了" and len(calls) == n + 1  # 冷却完：重新计时、照常处理


def test_warning_logged_again_for_a_second_stuck_episode(caplog):
    import logging

    now, state = [0.0], {"on": True}
    rt = _rt(now)

    def flaky(frame, rt):
        return "点了" if state["on"] else None

    chain = (flaky,)
    with caplog.at_level(logging.WARNING, logger=interrupts.__name__):
        for t in (0.0, interrupts.STREAK_MAX_S + 1):
            now[0] = t
            interrupts.check(None, rt, chain)
        now[0] = 5 * interrupts.STREAK_MAX_S
        state["on"] = False
        interrupts.check(None, rt, chain)  # 框关了：重新计时
        state["on"] = True
        for t in (6 * interrupts.STREAK_MAX_S, 7 * interrupts.STREAK_MAX_S + 1):
            now[0] = t
            interrupts.check(None, rt, chain)
    assert sum("不再拦" in r.getMessage() for r in caplog.records) == 2
