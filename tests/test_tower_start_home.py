"""N193（12-03 Windows 第 21 张 葛城リーリヤ）：偶像之路开局时游戏停在「メモリー一覧」（回忆列表），偶像之路判页认不出、
也没有处理器，181 秒停机。开局先看第一帧：首页 / 偶像之路自己的页（或日切换后的再开框）照常；别的页先回首页（同初 / H.I.F 开局准备）；
回不了首页就停下，写明停在哪页。"""

from types import SimpleNamespace as NS

from hiro.loop.errors import ResumeBlocked
from hiro.runtime import tower_play

import pytest

pytestmark = pytest.mark.synthetic


class RT:
    def __init__(self, frames, home_raises=False):
        self.frames, self.home_raises, self.went_home = list(frames), home_raises, 0

    def drive(self, step, timeout, what):
        return step(self.frames.pop(0))


def _frame(page, texts=()):
    return NS(img=page, texts=[NS(text=t) for t in texts])


@pytest.fixture
def patched(monkeypatch):
    calls = []

    def classify(img):
        return NS(name=img)

    def goto_home(rt, timeout=60.0):
        calls.append("home")
        if rt.home_raises:
            raise ResumeBlocked("回首页：60s 没完成")
        return _frame("home")

    monkeypatch.setattr(tower_play, "tower_classify", classify)
    monkeypatch.setattr(tower_play.nav, "goto_home", goto_home)
    return calls


@pytest.mark.parametrize("page", ["home", "TOWER_LAYERS", "TOWER_EXAM", "TOWER_RESULT", "TOWER_RESUME"])
def test_known_pages_start_in_place(patched, page):
    tower_play.ensure_start_page(RT([_frame(page)]))
    assert patched == []  # 不回首页（打到一半的考试 / 结果页不能离开）


def test_unknown_page_goes_home_first(patched):
    tower_play.ensure_start_page(RT([_frame("unknown", ["メモリー一覧", "詳細を見る"])]))
    assert patched == ["home"]


def test_cannot_go_home_stops_and_says_where(patched):
    with pytest.raises(ResumeBlocked, match=r"偶像之路开局.*回不到首页.*unknown.*メモリー一覧"):
        tower_play.ensure_start_page(RT([_frame("unknown", ["メモリー一覧", "詳細を見る"])], home_raises=True))


def test_date_change_during_start_is_recovered(monkeypatch):
    """开局准备时碰上日切换：交给日切换外壳回首页、重来，不直接抛出去（CodeRabbit #343）。"""
    from hiro.loop.date_change import DateChanged
    from hiro.runtime import play

    calls = []

    def start():
        calls.append("start")
        if calls.count("start") == 1:
            raise DateChanged("日付変更")

    monkeypatch.setattr(play, "recover_date_change", lambda rt, session: calls.append("recover"))
    tp = NS(finished=True, run=NS(tries={}, best={}, cleared=set(), gave_up_three=set()), result_handled=False,
            _acted=None, _partial_since=None, exam_draws=None, _nav_reset=lambda: calls.append("reset"))  # fmt: skip
    rt = NS(run=lambda until: calls.append("run"))
    tower_play.play_segment(rt, None, tp, start=start)
    assert calls == ["reset", "start", "recover", "reset", "start", "run"]  # 每次开局准备前都先对游戏日（reset）
