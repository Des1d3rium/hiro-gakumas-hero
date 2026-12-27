"""结算收尾路上插的剧情（12-21 实机：选拔打完、选完照片，去本战开始页前播「親愛度 第33話」）：原来当认不出的画面一直点左上角空白，
台词一句句被点过去。现在和主循环一样点 SKIP，未读的停下等人。"""

import os
from pathlib import Path

from hiro.runtime import finish, photo_pick, scenes, unread_story
from hiro.runtime.frame import Frame
from hiro.vision import quick
from hiro.vision.ocr import Box, Text

import pytest
from test_opening import frame, rig  # 同目录（pytest 把测试目录放进 sys.path）


def T(text, x, y):
    return Text(text, Box(x - 20, y - 10, x + 20, y + 10))


BAR = [T("SKIP", 235, 1201), T("ログ", 371, 1200), T("DD AUTO", 487, 1200), T("DD早送り", 625, 1199)]
STORY = [T("親愛度", 49, 50), T("第33話", 62, 80), T("佑芽", 84, 927), T("欢迎回来", 133, 994), *BAR]
CONFIRM = [T("スキップ確認", 152, 938), T("未読のコミュです", 152, 1020), T("スキップしますか?", 160, 1056),
           T("キャンセル", 212, 1162), T("決定", 523, 1161)]  # fmt: skip
START = [T("開始確認", 360, 60)]


@pytest.fixture
def game(monkeypatch):
    def make(frames, on_tap):
        rt, t = rig(monkeypatch, frames, on_tap)
        monkeypatch.setattr(scenes, "screen_texts", lambda img: rt.screen.frame.texts)
        return rt, t

    return make


def test_unread_story_on_the_way_waits_for_the_player(monkeypatch, game):
    monkeypatch.setenv("HIRO_UNREAD_STORY", "stop")
    waited = []

    def handle(*, cancel, **kw):
        cancel()
        waited.append(1)
        return "left"

    monkeypatch.setattr(unread_story, "handle", handle)

    def on_tap(taps):
        return {(235, 1201): [frame({}, CONFIRM)], (212, 1162): [frame({}, START)]}.get(taps[-1])

    rt, _ = game([frame({}, STORY)], on_tap)
    assert finish.finish_produce_end(rt) is True
    assert rt.raw_device.taps == [(235, 1201), (212, 1162)] and waited == [1]  # 没点过台词，也没点「決定」


def test_read_story_is_skipped_once(monkeypatch, game):
    """读过的剧情点 SKIP 直接跳；还在淡出时不连点（第二下会落到下一页上）。"""
    monkeypatch.setenv("HIRO_UNREAD_STORY", "stop")
    rt, _ = game([frame({}, STORY)], lambda taps: [frame({}, STORY)] * 3 + [frame({}, START)])
    assert finish.finish_produce_end(rt) is True
    assert rt.raw_device.taps == [(235, 1201)]


def test_line_with_a_start_page_word_is_still_story(monkeypatch, game):
    """台词里说到「本戦へ」不当成本战开始页。"""
    monkeypatch.setenv("HIRO_UNREAD_STORY", "stop")
    line = [T("さあ、本戦へ", 200, 994), *BAR]
    rt, _ = game([frame({}, line)], lambda taps: [frame({}, START)])
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [(235, 1201)]


def test_unreadable_skip_uses_the_bar_template(monkeypatch, game):
    """底栏认得出、SKIP 三个字没读到：按底栏模板的位置点，不点台词。"""
    monkeypatch.setenv("HIRO_UNREAD_STORY", "stop")
    rt, _ = game([frame({}, [t for t in STORY if t.text != "SKIP"])], lambda taps: [frame({}, START)])
    monkeypatch.setattr(quick, "commu_bar", lambda img: rt.screen.frame.texts != START)
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [finish.COMMU_SKIP_TAP]


def test_real_story_frame():
    """实机帧：12-21 20:43 选拔收尾路上的剧情。"""
    import cv2

    root = Path(os.environ.get("HIRO_FIXTURES", Path(__file__).parent / "fixtures"))
    path = root / "pages" / "finish-story-dmm-20261221.jpg"
    if not path.exists():
        pytest.skip("需要实机截图 pages/finish-story-dmm-20261221.jpg")
    f = Frame(cv2.imread(str(path)), 0.0)
    assert unread_story.is_commu([t.text for t in f.texts]) and quick.commu_bar(f.img)


def _stop_mode(monkeypatch, handle):
    monkeypatch.setenv("HIRO_UNREAD_STORY", "stop")
    monkeypatch.setattr(unread_story, "handle", handle)


def test_dialog_without_its_title_still_waits(monkeypatch, game):
    """确认框的标题没读到、正文读到了：照样停下等人，不点「決定」。"""

    def handle(*, cancel, **kw):
        cancel()
        return "left"

    _stop_mode(monkeypatch, handle)
    rt, _ = game([frame({}, CONFIRM[1:])], lambda taps: [frame({}, START)])
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [(212, 1162)]


def test_unreadable_cancel_is_retried(monkeypatch, game):
    """「キャンセル」一时没读到：不直接停掉这一局，下一拍再试，期间一下都不点。"""
    calls = []

    def flaky(**kw):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("未读剧情确认框上没找到「キャンセル」")
        rt.screen.shot = lambda: frame({}, START)
        return "left"

    _stop_mode(monkeypatch, flaky)
    rt, _ = game([frame({}, CONFIRM)], None)
    assert finish.finish_produce_end(rt) is True and len(calls) == 3 and rt.raw_device.taps == []


def test_story_with_nothing_readable_to_tap_is_not_stuck(monkeypatch, game):
    """读到「早送り」「AUTO」、没读到 SKIP，底栏模板也没认出来：几拍之后按固定位置点，不能干等到超时。"""
    _stop_mode(monkeypatch, None)
    rt, _ = game([frame({}, [t for t in STORY if t.text != "SKIP"])], lambda taps: [frame({}, START)])
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [finish.COMMU_SKIP_TAP]


def test_certificate_over_a_dimmed_story_bar_is_not_story(monkeypatch, game):
    """证书页后面透出暗掉的剧情底栏：按结算页点，不一直点 SKIP。"""
    _stop_mode(monkeypatch, None)
    rt, _ = game([frame({}, [T("選抜試験突破者", 360, 300), T("TAPで次へ", 360, 1100), *BAR])],
                 lambda taps: [frame({}, START)])  # fmt: skip
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [finish.BLANK_TAP]


CLOSE = {"Common.ButtonIconClose": (650, 100)}
PHOTO = [T("メモリーにするフォトを選んで", 360, 445), T("次へ", 360, 1157)]


@pytest.fixture
def photo(monkeypatch, tmp_path):
    for k, v in {"HIRO_PHOTO_PICK": "stop", "HIRO_NOTIFY": "0", "HIRO_WAIT_FILE": str(tmp_path / "w.txt")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("HIRO_LIVE", raising=False)
    monkeypatch.setattr(photo_pick, "_auto_until", [0.0])
    monkeypatch.setattr(photo_pick, "_quiet_until", [0.0])
    monkeypatch.setattr(unread_story, "_save_frame", lambda *a: None)
    monkeypatch.setattr(unread_story, "_show_game", lambda *a: None)
    real = photo_pick.wait
    monkeypatch.setattr(photo_pick.time, "monotonic", lambda: clock[0].clock())
    clock = [None]

    def use(rt):
        clock[0] = rt
        monkeypatch.setattr(photo_pick, "wait", lambda **kw: real(**kw, sleep=rt.sleep, clock=rt.clock))

    return use


def test_enlarged_photo_never_gets_a_button_tap(monkeypatch, game, photo):
    """真的走一遍等人：大图开着 60 秒没动，交回收尾后也不点 ✕ / 「決定」；用户关掉大图、选完，再接着走。"""
    big = frame(CLOSE, [T("決定", 360, 1160)])
    rt, _ = game([frame({}, PHOTO), *[big] * 60, *[frame({}, PHOTO)] * 5, frame({}, START)], None)
    photo(rt)
    assert finish.finish_produce_end(rt) is True
    assert set(rt.raw_device.taps) <= {finish.BLANK_TAP}


def test_still_browsing_after_unknown_goes_back_to_waiting(monkeypatch, game, photo):
    """大图停了一分多钟、程序开始点空白，人又回来翻：重新等人，不会过一阵去点 ✕ / 「決定」。"""

    def big(v):
        f = frame(CLOSE, [T("決定", 360, 1160)])
        f.img[:] = v
        return f

    still = [big(0)] * 45
    moving = [big(i // 5 % 2 * 90) for i in range(5, 100)]
    rt, _ = game([frame({}, PHOTO), *still, *moving, *[frame({}, PHOTO)] * 3, frame({}, START)], None)
    photo(rt)
    # 假时钟不扣等人的时间（实机的 active_clock 会扣），上限放宽
    assert finish.finish_produce_end(rt, timeout=600) is True
    assert set(rt.raw_device.taps) <= {finish.BLANK_TAP} and len(rt.raw_device.taps) < 10


def test_back_on_photo_page_gets_a_full_wait_again(monkeypatch, game, photo):
    """重新等人时只剩几秒、人关掉大图回到选照片页接着挑：重新给足时间，不能几秒后当没人管替他点「次へ」。"""
    monkeypatch.setenv("HIRO_PHOTO_TIMEOUT_S", "60")

    def big(v):
        f = frame(CLOSE, [T("決定", 360, 1160)])
        f.img[:] = v
        return f

    def page(v):
        f = frame({}, PHOTO)
        f.img[:] = v
        return f

    flip = [big(i // 3 % 2 * 90) for i in range(147)]  # 翻约 220 秒
    still = [big(200)] * 42  # 停在一张上看 60 秒
    again = [big(i % 2 * 90) for i in range(3)]
    choosing = [page(i // 10 % 2 * 90) for i in range(80)]  # 回来挑 2 分钟
    rt, _ = game([frame({}, PHOTO), *flip, *still, *again, *choosing, frame({}, START)], None)
    photo(rt)
    results = []
    inner = photo_pick.wait
    monkeypatch.setattr(photo_pick, "wait", lambda **kw: results.append(inner(**kw)) or results[-1])
    assert finish.finish_produce_end(rt, timeout=10**5) is True
    assert results == ["unknown", "user"] and set(rt.raw_device.taps) <= {finish.BLANK_TAP}


@pytest.mark.parametrize(("wait_s", "at_most"), [("60", 400), ("180", 1000), ("600", 1000)])
def test_moving_unknown_page_shares_one_limit(monkeypatch, game, photo, wait_s, at_most):
    """选完后停在会动、又认不出的结算页：几次等人共用一个上限，不会每次重新等满。"""
    monkeypatch.setenv("HIRO_PHOTO_TIMEOUT_S", wait_s)
    done = []

    def on_tap(taps):
        if taps[-1] == (360, 1160):
            done.append(1)
        return None

    rt, now = game([frame({}, PHOTO)], on_tap)
    n = [0]

    def shot():
        n[0] += 1
        f = (
            frame({}, START)
            if done
            else frame({}, PHOTO)
            if n[0] == 1
            else frame({"Common.ButtonNext": (360, 1160)}, [T("???", 360, 600)])
        )
        f.img[:] = n[0] % 3 * 60
        rt.screen.frame = f
        return f

    rt.screen.shot = shot
    photo(rt)
    assert finish.finish_produce_end(rt, timeout=10**5) is True and now["now"] < at_most


def test_unknown_page_after_photo_is_not_stuck(monkeypatch, game, photo):
    """选完后到了认不出的结算页：先只点空白，过一阵照常点按钮，不会卡到超时。"""
    page = frame({"Common.ButtonNext": (360, 1160)}, [T("???", 360, 600)])
    rt, _ = game([frame({}, PHOTO), page], lambda taps: [frame({}, START)] if taps[-1] == (360, 1160) else None)
    photo(rt)
    assert finish.finish_produce_end(rt) is True
    assert rt.raw_device.taps[-1] == (360, 1160) and set(rt.raw_device.taps[:-1]) == {finish.BLANK_TAP}


def test_photo_page_enters_finish_with_loose_title():
    """实机帧标题偶尔读成「フオト」：主循环照样进结算收尾（不然就不会停下等人）。"""
    from hiro.runtime import play

    assert play._produce_finished(frame({}, [T("メモリーにするフオトを選んでください", 360, 443)]))
    assert play._produce_finished(frame({}, [T("端末保存", 439, 1060), T("アルバム保存", 594, 1060)]))


DETAIL = [T("メモリー変換", 110, 442), T("獲得可能スキルカード", 160, 685), T("あと1回可能", 85, 1115),
          T("再生成", 130, 1160), T("次へ", 360, 1160), T("メモリーー覧", 590, 1160)]  # fmt: skip
OK_XY, CANCEL_XY, NEXT_XY = (523, 1160), (212, 1160), (360, 1160)


def _regen_dialog(
    *, cancel="キャンセル", title="メモリー再生成", body="ジュエルを50個使用して再生成しますか", ok="決定", behind=True
):
    """再生成确认框：没有实机截图，按同类框的位置拟的。behind：详情页上半截还透在后面（False = 字全被盖住）。"""
    rows = [(title, 150, 700), (body, 360, 900), (cancel, *CANCEL_XY), (ok, *OK_XY)]
    return [*([DETAIL[0]] if behind else []), *(T(t, x, y) for t, x, y in rows if t)]


@pytest.mark.parametrize(
    "dialog",
    [
        _regen_dialog(),
        _regen_dialog(body="メモリー再生成チケットを1枚使用します"),
        _regen_dialog(cancel="キヤンセル"),
        _regen_dialog(ok="再生成する"),
        _regen_dialog(ok=""),
        _regen_dialog(ok="→決定"),
        # 框把详情页的字全盖住，标题也没读到 / 读歪
        _regen_dialog(behind=False),
        _regen_dialog(behind=False, title="", body="チケットを1枚使用します"),
        _regen_dialog(behind=False, title="メモリー再生戌", body="チケットを1枚使用します"),
        _regen_dialog(behind=False, title="再生成確認", body=""),
    ],
)
@pytest.mark.parametrize("before", [[PHOTO], [PHOTO, DETAIL], [PHOTO, DETAIL, DETAIL]])
def test_regen_dialog_opened_by_the_player_is_never_confirmed(monkeypatch, game, photo, before, dialog):
    """人在详情页自己点了「再生成」：框里的「決定」可能花钻石，程序不点；一直没人管才点「キャンセル」，再照常走。"""
    monkeypatch.delenv("HIRO_FARM", raising=False)

    def on_tap(taps):
        return {OK_XY: [frame({}, START)], NEXT_XY: [frame({}, START)], CANCEL_XY: [frame({}, DETAIL)]}.get(taps[-1])

    rt, _ = game([frame({}, x) for x in [*before, dialog]], on_tap)
    photo(rt)
    assert finish.finish_produce_end(rt, timeout=400) is True
    taps = rt.raw_device.taps
    assert OK_XY not in taps and CANCEL_XY in taps and taps[-1] == NEXT_XY


@pytest.mark.parametrize(
    "dialog",
    [
        _regen_dialog(cancel=""),
        _regen_dialog(cancel="", title="", body=""),
        _regen_dialog(cancel="", behind=False),
        _regen_dialog(cancel="", behind=False, title="再生成確認", body=""),
        _regen_dialog(cancel="", behind=False, title="", body="メモリー再生成チケットを使用しますか"),
    ],
)
def test_regen_dialog_without_readable_cancel_stops(monkeypatch, game, dialog):
    """「キャンセル」读不到：一下都不点，超时停机交给人。"""
    monkeypatch.delenv("HIRO_FARM", raising=False)
    rt, _ = game([frame({}, dialog)], lambda taps: [frame({}, START)])
    with pytest.raises(Exception, match="没完成"):
        finish.finish_produce_end(rt, timeout=100)
    assert rt.raw_device.taps == []


def test_reward_page_with_regen_ticket_is_not_a_dialog(monkeypatch, game):
    """领到「メモリー再生成チケット」的奖励页照常点 OK，不当成确认框卡住。"""
    monkeypatch.delenv("HIRO_FARM", raising=False)
    page = [T("獲得アイテム", 360, 200), T("メモリー再生成チケット", 360, 600), T("OK", 360, 1160)]
    rt, _ = game([frame({}, page)], lambda taps: [frame({}, START)])
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [(360, 1160)]


def test_detail_page_goes_on_quickly(monkeypatch, game, photo):
    monkeypatch.delenv("HIRO_FARM", raising=False)
    rt, _ = game([frame({}, PHOTO), frame({}, DETAIL)], lambda taps: [frame({}, START)])
    photo(rt)
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [NEXT_XY]


@pytest.mark.parametrize("behind", [True, False])
def test_dialog_with_nothing_readable_after_detail_page(monkeypatch, game, photo, behind):
    """框刚弹出、字还没读到，只有「決定」的模板命中：到过详情页就不点。"""
    monkeypatch.delenv("HIRO_FARM", raising=False)
    popping = frame({"Produce.SaveMemoPic.ButtonConfirm": OK_XY}, [DETAIL[0]] if behind else [])
    rt, _ = game([frame({}, PHOTO), frame({}, DETAIL), frame({}, DETAIL), popping], None)
    photo(rt)
    with pytest.raises(Exception, match="没完成"):
        finish.finish_produce_end(rt, timeout=60)
    assert OK_XY not in rt.raw_device.taps


def test_player_confirms_regen_then_finish_goes_on(monkeypatch, game, photo):
    """人自己确认了再生成（框偶尔漏读一帧）：出新结果后照常点「次へ」，后面别的确认框照常处理。"""
    monkeypatch.delenv("HIRO_FARM", raising=False)
    assist = [T("アシストモードでプロデュース開始します", 360, 700), T("キャンセル", *CANCEL_XY), T("決定", *OK_XY)]
    done = [T("プロデュース完了", 360, 300), T("完了する", 360, 1150)]
    d = _regen_dialog()
    frames = [PHOTO, DETAIL, DETAIL, *[d] * 5, [], *[d] * 5, [], [*DETAIL, T("再生成しました", 360, 300)]]

    def on_tap(taps):
        return {NEXT_XY: [frame({}, done)], (360, 1150): [frame({}, assist)], OK_XY: [frame({}, START)]}.get(taps[-1])

    rt, _ = game([frame({}, x) for x in frames], on_tap)
    photo(rt)
    assert finish.finish_produce_end(rt) is True
    assert [xy for xy in rt.raw_device.taps if xy != finish.BLANK_TAP] == [NEXT_XY, (360, 1150), OK_XY]


@pytest.mark.parametrize(
    "page",
    [
        [
            T("獲得アイテム", 360, 200),
            T("ジュエル", 360, 500),
            T("強化に使用するアイテム", 360, 600),
            T("OK", 360, 1160),
        ],
        [DETAIL[0], T("アチーブメント達成", 360, 700), T("OK", 360, 1160)],
        [DETAIL[0], T("ミッション達成", 360, 500), T("ジュエル×50", 360, 700), T("OK", 360, 1160)],
    ],
)
def test_ok_only_notice_is_not_a_regen_dialog(monkeypatch, game, page):
    monkeypatch.delenv("HIRO_FARM", raising=False)
    rt, _ = game([frame({}, page)], lambda taps: [frame({}, START)])
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [(360, 1160)]


ASSIST = [T("アシストモードでプロデュース開始します", 360, 700), T("キャンセル", *CANCEL_XY), T("決定", *OK_XY)]
OTHER_DIALOG = [T("確認", 150, 700), T("キャンセル", *CANCEL_XY), T("決定", *OK_XY)]


@pytest.mark.parametrize("mode", ["stop", "auto"])
@pytest.mark.parametrize(
    "then, last",
    [
        ([ASSIST], OK_XY),  # 详情页之后直接弹アシストモード的框
        ([[T("NOW LOADING...", 600, 1240)], OTHER_DIALOG], OK_XY),  # 认出了下一页：后面的确认框照常点
        (
            [[T("ミッション達成", 360, 500), T("ジュエル×50", 360, 700), T("OK", 360, 1160)]],
            NEXT_XY,
        ),  # 送ジュエル的通知
    ],
)
def test_guard_ends_after_detail_page(monkeypatch, game, photo, mode, then, last):
    monkeypatch.delenv("HIRO_FARM", raising=False)
    step = []

    def on_tap(taps):
        if taps[-1] == NEXT_XY and not step:
            step.append(1)
            return [frame({}, x) for x in then]
        return [frame({}, START)] if taps[-1] == last else None

    rt, _ = game([frame({}, x) for x in ([PHOTO] if mode == "stop" else []) + [DETAIL] * 3], on_tap)
    photo(rt)
    monkeypatch.setenv("HIRO_PHOTO_PICK", mode)
    assert finish.finish_produce_end(rt) is True
    assert [xy for xy in rt.raw_device.taps if xy != finish.BLANK_TAP] == [NEXT_XY, last]


def test_ticket_dialog_already_open_at_start(monkeypatch, game):
    """续跑时框已经开着，详情页的字和标题都没读到：写着用チケット就不点「決定」。"""
    monkeypatch.delenv("HIRO_FARM", raising=False)
    dialog = _regen_dialog(behind=False, title="", body="チケットを1枚使用します")
    rt, now = game([frame({}, dialog)], lambda taps: [frame({}, START)])
    assert finish.finish_produce_end(rt) is True
    assert rt.raw_device.taps == [CANCEL_XY] and 58 <= now["now"] <= 66  # 说好等 60 秒


# H.I.F 选拔的回忆详情页：自己就有「アシストモード」标签，底部是页签
SELECTION = [T("アシストモード", 105, 571), T("基本情報", 93, 1082), T("編成", 225, 1082), T("アビリティイベント", 412, 1081),
             T("履歴", 626, 1082)]  # fmt: skip


@pytest.mark.parametrize("mode", ["stop", "auto"])
@pytest.mark.parametrize(
    "texts",
    [
        [*SELECTION, T("キャンセル", *CANCEL_XY), T("決定", *OK_XY)],
        [SELECTION[0], T("キャンセル", *CANCEL_XY), T("決定", *OK_XY)],  # 框盖住全部页签，只露出标签
        [*SELECTION[:2], T("キャンセル", *CANCEL_XY), T("決定", *OK_XY)],
        [SELECTION[0], T("決定", *OK_XY)],  # 「キャンセル」没读到
        [T("アシストモード-", 105, 571), T("キャンセル", *CANCEL_XY), T("決定", *OK_XY)],  # 标签多读一个字符
        [T("ーアシストモード", 105, 571), T("キャンセル", *CANCEL_XY), T("決定", *OK_XY)],
        [SELECTION[0]],  # 框刚弹出，字都没读到，只有按钮图认得出
    ],
)
def test_dialog_over_selection_detail_is_not_confirmed(monkeypatch, game, photo, mode, texts):
    """详情页上的「アシストモード」标签不算到了下一页：盖着认不出标题的确认框时照样不点「決定」。"""
    monkeypatch.delenv("HIRO_FARM", raising=False)
    detail = [*SELECTION, T("次へ", *NEXT_XY)]
    dialog = frame({"Produce.SaveMemoPic.ButtonConfirm": OK_XY}, texts)
    rt, _ = game([*([frame({}, PHOTO)] if mode == "stop" else []), *[frame({}, detail)] * 3, dialog], None)
    photo(rt)
    monkeypatch.setenv("HIRO_PHOTO_PICK", mode)
    with pytest.raises(Exception, match="没完成"):
        finish.finish_produce_end(rt, timeout=60)
    assert OK_XY not in rt.raw_device.taps


def test_selection_detail_goes_on_right_after_pick(monkeypatch, game, photo):
    """选拔：人选完照片到了详情页，马上点「次へ」，中间不点空白。"""
    monkeypatch.delenv("HIRO_FARM", raising=False)
    detail = frame({}, [*SELECTION, T("次へ", *NEXT_XY)])
    rt, _ = game([frame({}, PHOTO), detail], lambda taps: [frame({}, START)])
    photo(rt)
    assert finish.finish_produce_end(rt) is True and rt.raw_device.taps == [NEXT_XY]
