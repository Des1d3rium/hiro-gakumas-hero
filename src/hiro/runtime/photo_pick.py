"""LIVE 之后选回忆照片：停下等人自己挑（用户 2026-11-21）。

LIVE 演出时游戏会自动拍照，演出完是「メモリーにするフォト」页：从这些照片里选一张存成回忆的封面，
点「次へ」后弹「選択したフォトをメモリーとして保存しますか? ※保存していないフォトは削除されます」，点「決定」。
程序原来直接用默认的第一张（hiro.loop.resume.finish_produce_end / hiro.runtime.finish）。

开关 HIRO_PHOTO_PICK：auto（缺省，和以前一样用第一张）/ stop。stop 时第一次看到选照片页：
- 不点，写等人文件（同 hiro.runtime.unread_story.wait_file）、发系统通知；DMM 版把游戏窗口挪到屏幕正中；
- 等你自己选、点「次へ」和「決定」，期间一下都不点。看到后面的页面（回忆生成 / 详情 / 结算 / 剧情 / 读取 / 本战开始页 / 首页），或看到你点完「決定」
  在保存、之后离开了选照片页 → 删掉等人文件，接着点结算画面。只是选照片页的标题没了不算（12-21：多半是点开了大图，原来 9 秒就当
  选完了，回来后自动点了「次へ」「決定」）。标题不在、又认不出是什么页，画面 GONE_MAX_S 秒没动静（或一共等满 cap_s）→ 返回
  "unknown"，收尾先只点左上角空白（finish.HANDS_OFF_S 秒），免得卡住，也不去点大图上的按钮；
- 判错了又回到选照片页：接着等你，不自动点，也不再通知一次；
- 删掉等人文件 = 用默认的那张，程序接着点；
- 画面 HIRO_PHOTO_TIMEOUT_S 秒（缺省 600）没变化（没人管）→ 用默认的那张接着点（不关游戏：照片不影响进度，选拔之后还要接着打本战）。
  你还在换着看就一直等，最多 cap_s（TIMEOUT_CAP 倍、封顶 CAP_MAX_S）。
后两种（删文件 / 没人管）之后 AUTO_AFTER_S 秒内再看到选照片页 / 确认框就自动点，不再等第二次。
等的时间按暂停计（pause_flag.hold），收尾超时、空转看门狗不算。
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Mapping

logger = logging.getLogger(__name__)

PAGE_WORD = "メモリーにするフォト"
CONFIRM_WORD = "メモリーとして保存しますか"
# 确认框整句「選択したフォトをメモリーとして保存しますか? ※保存していないフォトは削除されます」常被 OCR 断成两行、读错字：
# 认出任一段就算（N50，G3 第 3 轮 11-26 Windows：收尾一直点「次へ」，确认框认不出、没点「決定」，180 秒超时）
CONFIRM_WORDS = (CONFIRM_WORD, "メモリーとして保存", "保存していないフォト")
# 选照片页自己的别的字：标题没读到、但这些还在，仍算在选照片页
PAGE_BUTTONS = ("アルバム保存", "端末保存")  # 前一个容错也认「このフォトをアルバムに保存」
# 选完照片之后会到的页面
AFTER_WORDS = (
    "ファン数",
    "獲得アイテム",
    "プロデュース完了",
    "選抜試験突破者",
    "開始確認",
    "本戦へ",
    "完了する",
    "LOADING",
    "TAPで次へ",
)
HOME_WORDS = ("ホーム", "ガシャ", "アイドル")  # 首页底栏，三个都在才算
POLL_S = 1.5
AFTER_POLLS = 2  # 连续这么多次认出后面的页面，算你选完了
LEFT_POLLS = 3  # 看到过保存之后，连续这么多次离开选照片页，算你选完了
GONE_MAX_S = 60.0  # 标题不在、又认不出是什么页，画面这么久没动静：返回 "unknown"
SAVED_FORGET_POLLS = 6  # 看到过保存、却又在选照片页上待了这么多次：没真的走，当没保存过
TIMEOUT_CAP = 5  # 一直有人在动时，最多等 HIRO_PHOTO_TIMEOUT_S 的这么多倍
CAP_MAX_S = 900.0  # 上面那个上限再长也不超过 15 分钟（等待秒数本身更长时按等待秒数）
MOVED = 3.0  # 缩小后的灰度图平均差超过这个 = 画面变了（换了张照片 / 点开大图）
AUTO_AFTER_S = 300.0  # 用默认照片之后这么久内自动点；你选完之后这么久内再等不重复通知

_auto_until = [0.0]
_quiet_until = [0.0]


def mode(env: Mapping[str, str] | None = None) -> str:
    """HIRO_LIVE 是 watch / pick / auto 时由它定（hiro.runtime.live_mode.photo_override），否则看 HIRO_PHOTO_PICK。"""
    from hiro.runtime import live_mode

    if (forced := live_mode.photo_override(env)) is not None:
        return forced
    v = ((env if env is not None else os.environ).get("HIRO_PHOTO_PICK") or "auto").strip().lower()
    if v not in ("auto", "stop"):
        logger.warning("HIRO_PHOTO_PICK=%r 不认识（auto / stop），按 auto", v)
        return "auto"
    return v


def timeout_s(env: Mapping[str, str] | None = None) -> float:
    try:
        return max(30.0, float((env if env is not None else os.environ).get("HIRO_PHOTO_TIMEOUT_S") or 600))
    except ValueError:
        return 600.0


def cap_s(env: Mapping[str, str] | None = None) -> float:
    """画面一直在动时最多等多久。"""
    limit = timeout_s(env)
    return max(limit, min(limit * TIMEOUT_CAP, CAP_MAX_S))


def is_photo_page(texts) -> bool:
    from hiro.vision.textnorm import contains

    return any(contains(t, PAGE_WORD) for t in texts)


SAVING_WORD = "保存中"


def is_saving(texts) -> bool:
    """选照片页点完「次へ」后游戏转圈「保存中」：这时画面还是选照片页，再点「次へ」没用（N163：12-03 Windows 每 0.5 秒点一次、
    约 30 次）。照片上方的「このフォトをアルバムに保存」不算。"""
    return any(t.replace(" ", "").startswith(SAVING_WORD) for t in texts)


def is_photo_confirm(texts) -> bool:
    from hiro.vision.textnorm import contains

    return any(contains(t, w) for t in texts for w in CONFIRM_WORDS)


def on_photo_page(texts, least: int = 1) -> bool:
    """还在选照片页：标题，或它自己的保存按钮读到至少 least 种。"""
    from hiro.vision.textnorm import contains

    return is_photo_page(texts) or sum(any(contains(t, w) for t in texts) for w in PAGE_BUTTONS) >= least


# H.I.F 选拔的回忆详情页底部的页签（「アビリティ」「イベント」常被读成一段；没有「メモリー変換 / 再生成」这些按钮）
RESULT_TABS = ("基本情報", "編成", "アビリティ", "履歴")


def is_memory_result(texts) -> bool:
    """选完照片紧接着的两页：回忆生成页（「MEMORY」+ 圆的「生成」）、回忆详情页（它自己的按钮至少两个，加「次へ」；
    选拔的是底部页签至少三个，加「次へ」，12-24 不认识这种，白等了约 2 分钟）。
    盖着确认框不算（人点了「再生成」，要由人处理）：读到「キャンセル」，或「次へ」被盖住读不到。
    12-23 不认识这两页，「保存中」又一闪没截到，白等了约 2 分半。"""
    from hiro.brain.farm import DETAIL_WORDS
    from hiro.vision.textnorm import contains

    read = [t.replace(" ", "") for t in texts]
    if any(contains(t, "キャンセル") for t in read):
        return False
    if "生成" in read and any("MEMORY" in t.upper() for t in read):
        return True
    own = [any(contains(t, w) for t in read) for w in DETAIL_WORDS] + ["再生成" in read]
    tabs = [any(contains(t, w) for t in read) for w in RESULT_TABS]
    return "次へ" in read and (sum(own) >= 2 or sum(tabs) >= 3)


def is_after(texts) -> bool:
    """选完照片之后的页面：回忆生成 / 详情 / 结算 / 读取 / 剧情 / 本战开始页 / 首页。"""
    from hiro.runtime.unread_story import is_commu
    from hiro.vision.textnorm import contains

    if on_photo_page(texts) or is_photo_confirm(texts):
        return False
    return (
        is_commu(texts)
        or is_memory_result(texts)
        or any(contains(t, w) for t in texts for w in AFTER_WORDS)
        or all(any(w in t for t in texts) for w in HOME_WORDS)
    )


def _moved(a, b) -> bool:
    """两帧画面差得多不多（没有图时当没变）。"""
    if a is None or b is None:
        return False
    import cv2

    if a.shape != b.shape:
        return True
    small = [cv2.resize(cv2.cvtColor(i, cv2.COLOR_BGR2GRAY), (45, 80), interpolation=cv2.INTER_AREA) for i in (a, b)]
    return float(cv2.absdiff(*small).mean()) > MOVED


def should_wait(texts, env: Mapping[str, str] | None = None, now: float | None = None) -> bool:
    """这一帧要不要停下等人：stop 模式、画面是选照片页 / 保存确认框（「決定」也由你点）、不是刚说好用默认的。"""
    now = time.monotonic() if now is None else now
    return mode(env) == "stop" and (on_photo_page(texts) or is_photo_confirm(texts)) and now >= _auto_until[0]


def wait(*, texts: Callable[[], list], sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
         notifier: Callable[[str, str], None] | None = None, env: Mapping[str, str] | None = None, image: Callable[[], object] | None = None,
         snap: Callable[[str], None] | None = None, cap: float | None = None) -> str:  # fmt: skip
    """选照片页在屏幕上、should_wait 为真时调。返回 "user"（你选完了）/ "unknown"（不在选照片页了，但认不出是什么页，
    调用方先别点按钮）/ "file"（删了等人文件）/ "timeout"（没人管，用默认）。
    后两种返回后 AUTO_AFTER_S 秒内 should_wait 为假，调用方自动点；前两种之后又看到选照片页就再等，不替你点。
    image() 是 texts() 刚读的那一帧（判断有没有人在动）；snap(原因) 存一帧（标题不在了又认不出时，留着查）。
    cap：最多等多久，缺省 cap_s（重新等人时传剩下的时间，只管认不出的画面；又看到选照片页就换回 cap_s）。"""
    from hiro.loop.pause_flag import hold
    from hiro.runtime import unread_story

    env = env if env is not None else os.environ
    notifier = notifier or unread_story.notify
    path = unread_story.wait_file(env)
    limit = timeout_s(env)
    full = cap_s(env)
    cap = full if cap is None else cap
    unread_story._show_game(env, "选回忆照片")
    msg = (
        f"{time.strftime('%Y-%m-%d %H:%M:%S')} 到了选回忆照片页，已暂停。\n"
        f"在游戏里选好照片、点「次へ」和「決定」，程序会自己继续；删掉这个文件 = 用默认的第一张；画面 {limit:.0f} 秒没变化也用默认的。\n"
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(msg, encoding="utf-8")
    except OSError as e:
        logger.warning("写等人文件 %s 失败：%r", path, e)
    logger.warning("选回忆照片：暂停等人自己选（%s；画面 %.0f 秒没变化就用默认的第一张）", path, limit)
    if clock() >= _quiet_until[0]:
        notifier(
            "数字小广：选回忆照片",
            f"已暂停，请在游戏里选照片并点「次へ」「決定」。删掉 {path.name} 或画面 {limit:.0f} 秒没变化就用默认的第一张。",
        )
    result = "timeout"
    with hold():
        start = active = clock()
        after = left = stayed = 0
        gone_since: float | None = None
        confirm = saved = False
        last_img, last_kind = image() if image else None, "photo"
        while clock() - active < limit and clock() - start < cap:
            sleep(POLL_S)
            if not path.exists():
                result = "file"
                logger.warning("选回忆照片：等人文件删了，用默认的照片继续")
                break
            try:
                cur = texts()
            except Exception as e:  # noqa: BLE001
                logger.warning("选回忆照片：等人时截图失败：%r", e)
                continue
            asking, saving, page = is_photo_confirm(cur), is_saving(cur), on_photo_page(cur)
            img = image() if image else None
            if getattr(img, "shape", (1, 0))[1] > getattr(img, "shape", (1, 0))[0]:
                page = True  # 横屏：LIVE 已经播完，只能是照片的大图，还在选
            kind = "confirm" if asking else "saving" if saving else "photo" if page else "other"
            if kind != last_kind or _moved(last_img, img):
                active, last_img, last_kind = clock(), img, kind
            if saving and confirm:
                saved, stayed = True, 0  # 你点了「決定」。先见过确认框才算：页面上的「アルバムに保存」也可能转圈
            elif kind == "photo":
                confirm = False  # 确认框点了キャンセル，回来接着选
                stayed += 1
                saved = saved and stayed < SAVED_FORGET_POLLS  # 保存完会在这页上再停几秒才走
            confirm = confirm or asking
            if kind != "other":
                if cap < full:  # 重新等人时只剩一点时间，人又回到选照片页接着挑：重新给足
                    cap, start = full, clock()
                after = left = 0
                gone_since = None
                continue
            if gone_since is None:
                gone_since = clock()
                logger.info("选回忆照片：选照片页的标题不在了，读到：%s", " ".join(cur)[:120])
                if snap is not None and not is_after(cur):
                    snap("gone")
            left += 1
            after = after + 1 if is_after(cur) else 0
            if after >= AFTER_POLLS or (saved and left >= LEFT_POLLS):
                result = "user"
                logger.warning("选回忆照片：选完了，继续点结算画面")
                break
            if clock() - max(gone_since, active) >= GONE_MAX_S or clock() - start >= cap - POLL_S:
                result = "unknown"
                logger.warning(
                    "选回忆照片：选照片页 %.0f 秒不在、也认不出是什么页，先只点空白；回到选照片页会接着等",
                    clock() - gone_since,
                )
                if snap is not None:
                    snap("unknown")
                break
        else:
            logger.warning("选回忆照片：画面 %.0f 秒没变化（没人管），用默认的照片继续", limit)
    path.unlink(missing_ok=True)
    (_quiet_until if result in ("user", "unknown") else _auto_until)[0] = clock() + AUTO_AFTER_S
    return result
