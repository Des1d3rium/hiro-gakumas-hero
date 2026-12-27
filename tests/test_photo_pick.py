"""LIVE 后选回忆照片：HIRO_PHOTO_PICK=stop 时停下等人（hiro.runtime.photo_pick）。"""

from hiro.runtime import photo_pick as pp

import numpy as np
import pytest

PAGE = ["メモリーにするフォト", "次へ"]
CONFIRM = ["選択したフォトをメモリーとして保存しますか?", "決定"]
OTHER = ["プロデュース", "完了", "ファン数"]


@pytest.fixture(autouse=True)
def _reset(tmp_path, monkeypatch):
    pp._auto_until[0] = pp._quiet_until[0] = 0.0
    monkeypatch.setenv("HIRO_NOTIFY", "0")
    yield
    pp._auto_until[0] = pp._quiet_until[0] = 0.0


def _env(tmp_path, **kw):
    return {"HIRO_PHOTO_PICK": "stop", "HIRO_WAIT_FILE": str(tmp_path / "wait.txt"), **kw}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _run(tmp_path, frames, env=None, on_sleep=None, **kw):
    clk = Clock()
    seq = iter(frames)
    notes = []

    def sleep(s):
        clk.sleep(s)
        if on_sleep:
            on_sleep(clk)

    r = pp.wait(texts=lambda: next(seq, frames[-1]), sleep=sleep, clock=clk, notifier=lambda *a: notes.append(a),
                env=env or _env(tmp_path), **kw)  # fmt: skip
    return r, clk, notes


def test_mode_default_auto_and_bad_value():
    assert pp.mode({}) == "auto"
    assert pp.mode({"HIRO_PHOTO_PICK": "STOP"}) == "stop"
    assert pp.mode({"HIRO_PHOTO_PICK": "x"}) == "auto"


def test_should_wait_only_stop_and_photo_page(tmp_path):
    assert not pp.should_wait(PAGE, {}, now=0)
    assert pp.should_wait(PAGE, _env(tmp_path), now=0)
    assert pp.should_wait(CONFIRM, _env(tmp_path), now=0)  # 「決定」也由你点（12-21）
    assert not pp.should_wait(OTHER, _env(tmp_path), now=0)


def test_user_picks_then_continues(tmp_path):
    r, clk, notes = _run(tmp_path, [PAGE, PAGE, CONFIRM, OTHER, OTHER, OTHER])
    assert r == "user"
    assert len(notes) == 1
    assert not (tmp_path / "wait.txt").exists()
    assert pp.should_wait(PAGE, _env(tmp_path), now=clk.t + 1)  # 判错了又回到选照片页：接着等，不自动点


BIG = ["×"]  # 点开大图：没有标题、没有按钮
SAVING = [*PAGE, "保存中"]


def test_enlarged_photo_is_not_done(tmp_path):
    """12-21 实机：标题 9 秒不在就当选完了，回到选照片页后替用户点了「次へ」「決定」。"""
    snaps = []
    r, clk, notes = _run(tmp_path, [PAGE, *[BIG] * 20, PAGE, CONFIRM, SAVING, OTHER], snap=snaps.append)
    assert r == "user" and clk.t > 23 * pp.POLL_S and len(notes) == 1  # 一直等到真的到了后面的页
    assert snaps == ["gone"]  # 留一帧，查当时是什么画面


@pytest.mark.parametrize(
    "after",
    [
        ["ファン数", "獲得アイテム"],
        ["親愛度", "第33話", "SKIP", "ログ", "DD AUTO", "DD早送り"],
        ["NOW LOADING..."],
        ["開始確認"],
        ["ホーム", "ガシャ", "アイドル"],
    ],
)
def test_page_after_is_enough_without_seeing_the_save(tmp_path, after):
    """没截到确认框和「保存中」（点得快）：认出后面的页面照样马上继续。"""
    r, clk, _ = _run(tmp_path, [PAGE, after])
    assert r == "user" and clk.t == pytest.approx(3 * pp.POLL_S)


# 12-23 实机两帧的读数（job 20261223-234458-2c36，23:54:20 和 23:55:55）
GENERATE = ["MEMORY", "理局", "生成"]
RESULT = ["開始時", "メモリー変換", "Campus mode!!", "プロデュース履歴", "秦谷美鈴", "獲得可能スキルカード", "あと1回可能",
          "次へ", "再生成", "メモリーー覧"]  # fmt: skip


# 12-24 实机帧的读数（job 20261224-225522-b158，23:31:38）：H.I.F 选拔的回忆详情页是分页签的，没有「メモリー変換 / 再生成」
SELECTION_RESULT = ["SS", "2026/12/25 Hatsuboshi IDOL FESTIVAL", "選抜試験", "Wildest Flower", "SSR", "花海 咲季", "アシストモード",
                    "ボーカル", "ダンス", "ビジュアル", "体力", "スター性", "Pアイテム", "カスタム", "Pアイドル", "サポート", "スキルカード",
                    "メモリー", "基本情報", "編成", "アビリティイベント", "履歴", "次へ"]  # fmt: skip


@pytest.mark.parametrize(
    "after",
    [
        SELECTION_RESULT,
        [t for t in SELECTION_RESULT if t != "履歴"],
        GENERATE,
        ["SELECTIONMEMORY", "合美家", "生成"],
        RESULT,
        [t for t in RESULT if t != "再生成"],
    ],
)
def test_memory_pages_after_pick_are_enough(tmp_path, after):
    """「保存中」一闪没截到：回忆生成页 / 回忆详情页也说明选完了，原来不认识，白等 96 秒 + 只点空白 60 秒。"""
    r, clk, _ = _run(tmp_path, [PAGE, after])
    assert r == "user" and clk.t == pytest.approx(3 * pp.POLL_S)


@pytest.mark.parametrize(
    "texts",
    [
        [*RESULT, "再生成しますか?", "キャンセル", "決定"],  # 你自己点了再生成：框里的「決定」要由你点
        [*RESULT, "キヤンセル"],  # 读歪一个字也算有框
        [t for t in RESULT if t != "次へ"],  # 「次へ」没露出来：可能有框盖着
        ["メモリー変換", "メモリー再生成", "次へ"],  # 框标题不是「再生成」按钮
        ["再編成", "メモリー一覧", "次へ"],
        ["メモリー一覧"],  # 只有一个词
        [*SELECTION_RESULT, "キャンセル", "決定"],  # 选拔的详情页上盖着确认框
        [t for t in SELECTION_RESULT if t != "次へ"],
        ["編成", "履歴", "次へ"],  # 页签只读到两个
        ["基本情報", "次へ"],
        ["MEMORY", "理局"],  # 「生成」还没出来
        ["このメモリーを生成"],  # 不是单独的「生成」按钮
        [*PAGE, "生成", "MEMORY"],  # 还在选照片页
    ],
)
def test_not_a_memory_result_page(texts):
    assert not pp.is_after(texts)


def test_unknown_page_after_the_save(tmp_path):
    r, clk, _ = _run(tmp_path, [CONFIRM, SAVING, PAGE, BIG])
    assert r == "user" and clk.t == pytest.approx((3 + pp.LEFT_POLLS) * pp.POLL_S)


def test_cancelled_confirm_then_enlarged_photo_keeps_waiting(tmp_path):
    r, clk, _ = _run(tmp_path, [CONFIRM, PAGE, *[BIG] * 10, OTHER])
    assert r == "user" and clk.t == pytest.approx(14 * pp.POLL_S)


def test_unknown_page_returns_unknown_not_user(tmp_path):
    """认不出的画面 60 秒没动静：交回去，但说清楚「不知道是不是选完了」；回到选照片页接着等，不重复通知。"""
    r, clk, notes = _run(tmp_path, [PAGE, BIG])
    assert r == "unknown" and pp.GONE_MAX_S <= clk.t <= pp.GONE_MAX_S + 3 * pp.POLL_S
    assert pp.should_wait(PAGE, _env(tmp_path), now=clk.t + 1)
    notes2 = []
    pp.wait(texts=lambda: OTHER, sleep=clk.sleep, clock=clk, notifier=lambda *a: notes2.append(a), env=_env(tmp_path))
    assert len(notes) == 1 and notes2 == []


def test_browsing_enlarged_photos_is_not_unknown(tmp_path):
    """大图开着、还在翻（画面在变）：不按 60 秒算；一直在变也不会永远等（最多一个等待上限）。"""
    shots = [np.full((1280, 720, 3), v, np.uint8) for v in (0, 60)]
    n = [0]

    def image():
        n[0] += 1
        return shots[n[0] // 10 % 2]

    r, clk, _ = _run(tmp_path, [PAGE, *[BIG] * 80, OTHER], image=image)
    assert r == "user" and clk.t > 80 * pp.POLL_S
    env = _env(tmp_path, HIRO_PHOTO_TIMEOUT_S="60")  # 助手里等待秒数的缺省值：翻大图超过它也不算
    r, clk, _ = _run(tmp_path, [PAGE, *[BIG] * 80, OTHER], image=image, env=env)
    assert r == "user" and clk.t > 80 * pp.POLL_S
    r, clk, _ = _run(tmp_path, [PAGE, BIG], image=image, env=env)
    assert r == "unknown" and clk.t == pytest.approx(60 * pp.TIMEOUT_CAP, abs=5)


def test_landscape_photo_is_still_choosing(tmp_path):
    """大图转成横屏：LIVE 早就播完了，横屏的只能是照片，不算离开。"""
    wide = np.zeros((720, 1280, 3), np.uint8)
    r, clk, _ = _run(tmp_path, [PAGE, BIG], image=lambda: wide, env=_env(tmp_path, HIRO_PHOTO_TIMEOUT_S="120"))
    assert r == "timeout" and clk.t >= 120


def test_one_line_is_not_two_buttons():
    assert not pp.on_photo_page(["このフォトをアルバムに保存"], least=2)
    assert pp.on_photo_page(["このフォトをアルバムに保存", "端末保存"], least=2)


def test_back_on_the_page_after_saving_keeps_waiting(tmp_path):
    """保存完又在选照片页待着（没走）：之后点开大图不算选完。"""
    r, clk, _ = _run(tmp_path, [CONFIRM, SAVING, *[PAGE] * 8, *[BIG] * 10, OTHER])
    assert r == "user" and clk.t == pytest.approx(22 * pp.POLL_S)


def test_page_without_its_title_still_waits(tmp_path):
    """标题漏读、只读到页面自己的按钮：照样停下等人。"""
    assert pp.should_wait(["端末保存", "アルバム保存", "次へ"], _env(tmp_path), now=0)


def test_cancelled_confirm_then_straight_to_enlarged_photo(tmp_path):
    """确认框点キャンセル后马上点开大图（中间没截到选照片页）：没见过「保存中」就不算选完。"""
    r, clk, _ = _run(tmp_path, [PAGE, CONFIRM, *[BIG] * 10, PAGE, OTHER])
    assert r == "user" and clk.t == pytest.approx(15 * pp.POLL_S)


def test_timeout_counts_from_the_last_change(tmp_path):
    """还在换着看照片就不超时；没变化满 60 秒才用默认的；一直在动也有上限。"""
    env = _env(tmp_path, HIRO_PHOTO_TIMEOUT_S="60")
    shots = [np.full((1280, 720, 3), v, np.uint8) for v in (0, 60)]
    n = [0]

    def browse(limit):
        def image():
            n[0] += 1
            return shots[(min(n[0], limit) // 20) % 2]  # 每 30 秒换一张，换到第 limit 帧为止

        return image

    r, clk, _ = _run(tmp_path, [PAGE], env=env, image=browse(80))
    assert r == "timeout" and 170 <= clk.t <= 185
    pp._auto_until[0], n[0] = 0.0, 0
    r, clk, _ = _run(tmp_path, [PAGE], env=env, image=browse(10**9))
    assert r == "timeout" and clk.t == pytest.approx(60 * pp.TIMEOUT_CAP)


def test_confirm_dialog_keeps_waiting(tmp_path):
    r, clk, _ = _run(tmp_path, [CONFIRM] * 5 + [OTHER] * 3)
    assert r == "user"
    assert clk.t == pytest.approx((5 + pp.AFTER_POLLS) * pp.POLL_S)


def test_delete_wait_file_uses_default(tmp_path):
    def rm(clk):
        if clk.t >= 6:
            (tmp_path / "wait.txt").unlink(missing_ok=True)

    r, _, _ = _run(tmp_path, [PAGE], on_sleep=rm)
    assert r == "file"
    assert not pp.should_wait(PAGE, _env(tmp_path), now=pp._auto_until[0] - 1)  # 说好用默认的：不再等第二次
    assert pp.should_wait(PAGE, _env(tmp_path), now=pp._auto_until[0] + 1)


def test_timeout_uses_default(tmp_path):
    r, clk, _ = _run(tmp_path, [PAGE], env=_env(tmp_path, HIRO_PHOTO_TIMEOUT_S="60"))
    assert r == "timeout"
    assert clk.t == pytest.approx(60)
    assert not (tmp_path / "wait.txt").exists()


def test_timeout_floor():
    assert pp.timeout_s({"HIRO_PHOTO_TIMEOUT_S": "5"}) == 30.0
    assert pp.timeout_s({}) == 600.0


def test_wait_is_paused_time(tmp_path):
    from hiro.loop import pause_flag

    seen = []

    def check(clk):
        seen.append(pause_flag.paused())

    _run(tmp_path, [PAGE, OTHER, OTHER, OTHER], on_sleep=check)
    assert seen and all(seen)
    assert not pause_flag.paused()
