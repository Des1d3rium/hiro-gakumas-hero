"""本战开局的アシストモード确认框（matto49/hiro-gakumas-hero#656 审查意见）：框出现得晚时，等它出现和点完核对共用 10 秒，
点了三次还在也走不到「停下」，被当成本战已经开始。"""

from types import SimpleNamespace as NS

import hiro.runtime.opening as op
from hiro.runtime.opening import ResumeBlocked

import pytest


class _Rt:
    """假时钟：tick 花 0.5 秒。shows(now, taps) → 这一刻框在不在。"""

    def __init__(self, shows, produce=lambda now, taps: False):
        self.now, self.taps, self.shows, self.produce = 0.0, [], shows, produce
        self.device = NS(tap=lambda x, y: self.taps.append(round(self.now, 1)))

    def clock(self):
        return self.now

    def sleep(self, s):
        self.now += s

    def tick(self):
        self.now += 0.5
        return NS(dialog=self.shows(self.now, len(self.taps)), produce=self.produce(self.now, len(self.taps))), None


@pytest.fixture(autouse=True)
def _pages(monkeypatch):
    monkeypatch.setattr(op, "_assist_start_dialog", lambda f: (523, 1159) if f.dialog else None)
    monkeypatch.setattr(op, "_in_produce", lambda rt, f: f.produce)


@pytest.mark.parametrize("appears", [0.0, 3.0, 9.0])
def test_dialog_that_never_closes_stops(appears):
    rt = _Rt(lambda now, taps: now >= appears)
    with pytest.raises(ResumeBlocked, match="还在"):
        op._confirm_assist_start(rt)
    assert len(rt.taps) == op.ASSIST_TAPS


@pytest.mark.parametrize("appears", [0.0, 9.0])
def test_one_tap_closes_it(appears):
    rt = _Rt(lambda now, taps: now >= appears and not taps, produce=lambda now, taps: taps > 0)
    op._confirm_assist_start(rt)
    assert len(rt.taps) == 1


def test_no_dialog_hands_back_after_the_wait():
    rt = _Rt(lambda now, taps: False)
    op._confirm_assist_start(rt)
    assert not rt.taps and op.ASSIST_WAIT_S <= rt.now < op.ASSIST_WAIT_S + 2
