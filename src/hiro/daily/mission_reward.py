"""领任务奖励，移植 KAA tasks/daily/mission_reward：
1. 任务页（ミッション）：デイリー / ウィークリー 两个页签各点一次「一括受取」，等按钮变灰，中间的奖励框点 ✕ 关；
   每日的领完后核对左边的点数（N/100）：没到 100、或没能确认，就记 outcome.notice，结束时提醒用户（12-21：竞技场没开，
   100 点那档的ジュエル没拿到，一个字都没说）。只看任务页，不猜是哪一项没做成；认得出没完成的任务名就带上。
2. 通行证页（パス）：逐个点「受取」、关奖励框，按滚动条每次往下拖 10% 轨道，直到到底；领到过以后碰到一整屏没有可领的就停。
KAA 的「活动奖励」是空实现（TODO），这里也不做。说明框（「ミッションパスPt獲得」等，只有閉じる）由日常中断 Popup 关。
"""

from __future__ import annotations

import logging
import re

from hiro import outcome
from hiro.daily import common
from hiro.runtime import nav
from hiro.runtime.loop import ResumeBlocked
from hiro.vision.textnorm import contains
from hiro.vision.ui_templates import point

logger = logging.getLogger(__name__)

MISSION_ENTRY = "Daily.ButtonMission"
MISSION_TITLE = "Daily.MissonRewards.TitleIcon"
MISSION_CLAIM = "Daily.MissonRewards.ButtonClaim"
TABS = (("daily", "Daily.MissonRewards.PointDaily"), ("weekly", "Daily.MissonRewards.PointWeekly"))
PASS_ENTRY = "Daily.ButtonPass"
PASS_TITLE = "Daily.PassRewards.IconTitle"
PASS_CLAIM = "Daily.PassRewards.ButtonClaim"
ICON_CLOSE = "Common.ButtonIconClose"
PASS_SCROLLBAR = (699, 328, 8, 608)  # KAA R.Daily.PassRewards.Scrollbar.rect（x, y, w, h）
SCROLL_STEP = 0.1
MAX_SCROLLS = 30  # 每次 10% 轨道，十几次就到底；防止把手认错时一直拖
MAX_CLAIMS_PER_SCREEN = 20
TIMEOUT = 30.0
DAILY_GOAL = 100  # 每日点数最后一档（主数据 mission-daily-point：30 / 60 / 100，100 那档给ジュエル）
POINTS_AREA = (0, 235, 170, 295)  # 每日点数「120/100」的位置（x1, y1, x2, y2；奖励图标下面的 30 / 60 / 100 在右边）
LABEL_AREA = (0, 195, 170, 235)  # 点数上面的「DAILY」（周任务页是别的字；它的最高档也是 100，光看分母分不出）
POINTS_TRIES = 6  # 点数最多读几次，连续两次一样才算
LIST_TOP, LIST_BOTTOM = 300, 960  # 任务卡片列表
LIST_SCROLLS = 6  # 找没完成的任务时最多往下翻几次
PROGRESS = re.compile(r"(\d+)[/／](\d+)")


def _enter(rt, entry: str, title: str, what: str) -> None:
    nav.goto_home(rt)

    def step(f):
        if nav.find(f, title) is not None:
            return True
        if (m := nav.find(f, entry)) is not None:
            nav.tap_match(rt, m)
        return None

    rt.drive(step, TIMEOUT, what, every=0.5)


def claim_tab(rt, name: str) -> bool:
    """当前页签有亮的「一括受取」就点，然后关奖励框直到按钮变灰。返回领没领。"""
    f = common.frame(rt)
    if (m := nav.find(f, MISSION_CLAIM)) is None or common.enabled(f, m) is not True:
        logger.info("%s 任务没有可领的奖励", name)
        return False
    nav.tap_match(rt, m)
    rt.sleep(0.5)

    def step(f):
        if (b := nav.find(f, MISSION_CLAIM)) is not None and common.enabled(f, b) is False:
            return True
        if (c := nav.find(f, ICON_CLOSE)) is not None:
            nav.tap_match(rt, c)
            rt.sleep(1)
        return None

    rt.drive(step, TIMEOUT, f"领 {name} 任务奖励", every=0.5)
    logger.info("领了 %s 任务奖励", name)
    return True


_checked = [False]  # 这次运行里每日核对过没有（有结论、或已经提醒了都算）


def daily_checked() -> bool:
    return _checked[0]


def _on_daily_tab(f) -> bool:
    x1, y1, x2, y2 = LABEL_AREA
    return any(
        x1 <= t.rect.center[0] <= x2 and y1 <= t.rect.center[1] <= y2 and contains(t.text.upper(), "DAILY")
        for t in f.texts
    )


def _daily_points(f) -> int | None:
    """这一帧左边的每日点数；不在每日页签、读不出、分母不是 100 都返回 None。"""
    if not _on_daily_tab(f):
        return None
    x1, y1, x2, y2 = POINTS_AREA
    for t in f.texts:
        x, y = t.rect.center
        if x1 <= x <= x2 and y1 <= y <= y2 and (m := PROGRESS.fullmatch(t.text.replace(" ", ""))):
            return int(m[1]) if int(m[2]) == DAILY_GOAL else None
    return None


def _unfinished(texts) -> list[str]:
    """这一屏进度没满的任务名（进度「0/1」上面约 90 像素那行）。"""
    out = []
    for t in texts:
        x, y = t.rect.center
        m = PROGRESS.fullmatch(t.text.replace(" ", ""))
        if m is None or not LIST_TOP < y < LIST_BOTTOM or x < 300 or int(m[1]) >= int(m[2]):
            continue
        names = [n.text for n in texts if 60 <= y - n.rect.center[1] <= 120 and n.rect.center[0] < 420]
        if names:
            out.append(max(names, key=len))
    return out


def _unfinished_tasks(rt) -> list[str]:
    """往下翻任务列表，收没完成的任务名；翻不动了就停。只是给提醒补充说明，认不出就空着。"""
    names, last = [], None
    for _ in range(LIST_SCROLLS):
        f = common.frame(rt)
        names += [n for n in _unfinished(f.texts) if n not in names]
        seen = [t.text for t in f.texts if LIST_TOP < t.rect.center[1] < LIST_BOTTOM]
        if seen == last:
            break
        last = seen
        rt.device.swipe(360, 850, 360, 450, duration=0.5)
        rt.sleep(1.0)
    return names


def check_daily(rt) -> str | None:
    """领完每日后核对领满没有，没有就提醒用户。返回点数「80/100」，没读出来返回 None。"""
    points = last = None
    claimed = False
    for i in range(POINTS_TRIES):
        if i:
            rt.sleep(0.7)
        f = common.frame(rt)
        now = _daily_points(f)
        if now is not None and now == last:
            points = now
            b = nav.find(f, MISSION_CLAIM)
            claimed = b is not None and common.enabled(f, b) is False
            if claimed:
                break
        last = now
    _checked[0] = True
    if points is None:
        outcome.notice("没能确认每日任务奖励有没有领满（没读到每日点数），请打开游戏的任务页看一下")
        return None
    text = f"{points}/{DAILY_GOAL}"
    logger.info("每日点数 %s，「一括受取」%s", text, "已灰" if claimed else "没认出是灰的")
    if points < DAILY_GOAL:
        tasks: list[str] = []
        try:
            tasks = _unfinished_tasks(rt)
        except (common.TaskTimeout, ResumeBlocked):
            raise
        except Exception as e:  # noqa: BLE001  任务名只是补充说明
            logger.warning("找没完成的每日任务名出错，跳过：%r", e)
        finally:  # 超时打断也要先把「没领满」说出来
            more = f"。没完成的有：{'、'.join(tasks)}" if tasks else ""
            outcome.notice(f"每日任务没领满：点数 {text}，{DAILY_GOAL} 点的钻石没拿到{more}")
    elif not claimed:
        outcome.notice(f"每日点数够了（{text}），但没能确认奖励都领了，请打开游戏的任务页看一下")
    return text


def claim_missions(rt) -> list[str]:
    _enter(rt, MISSION_ENTRY, MISSION_TITLE, "进任务页")
    rt.sleep(1)
    got = []
    for name, pt in TABS:
        rt.device.tap(*point(pt))
        rt.sleep(1.5)
        if name == "daily" and not _on_daily_tab(common.frame(rt)):  # 点页签那一下可能丢了：再点一次
            rt.device.tap(*point(pt))
            rt.sleep(1.5)
        if claim_tab(rt, name):
            got.append(name)
        if name == "daily":
            check_daily(rt)
    return got


def _claim_one_pass(rt) -> bool:
    """这一屏有「受取」就点一个：点到奖励框出来，再关到回通行证页。没有返回 False。"""
    if nav.find(common.frame(rt), PASS_CLAIM) is None:
        return False

    def press(f):
        if nav.find(f, ICON_CLOSE) is not None:
            return True
        if (m := nav.find(f, PASS_CLAIM)) is not None:
            nav.tap_match(rt, m)
            rt.sleep(1)
        return None

    def close(f):
        if (m := nav.find(f, ICON_CLOSE)) is not None:
            nav.tap_match(rt, m)
            rt.sleep(1)
            return None
        return True if nav.find(f, PASS_TITLE) is not None else None

    rt.drive(press, TIMEOUT, "点通行证「受取」")
    rt.drive(close, TIMEOUT, "关通行证奖励框")
    return True


def claim_pass(rt) -> int:
    _enter(rt, PASS_ENTRY, PASS_TITLE, "进通行证页")
    n, last = 0, None
    for _ in range(MAX_SCROLLS):
        got = 0
        for _ in range(MAX_CLAIMS_PER_SCREEN):
            if not _claim_one_pass(rt):
                break
            got += 1
        n += got
        if n > 0 and got == 0:
            rt.sleep(1.0)  # 一帧没认出「受取」不算：画面稳了再看一次（CodeRabbit #138）
            while got < MAX_CLAIMS_PER_SCREEN and _claim_one_pass(rt):
                got += 1
            n += got
        if n > 0 and got == 0:
            # 能领的都连在当前等级附近：领到过以后又一整屏没有可领的，下面也不会有，不再往下拖（11-27 用户：每天划到底浪费时间）
            break
        rt.sleep(0.5)
        bar = common.scrollbar(common.frame(rt).img, PASS_SCROLLBAR)
        if bar is None or bar.position >= 0.99 or bar == last:  # 认不出 / 到底 / 拖了没动
            break
        last = bar
        common.scroll_by(rt, PASS_SCROLLBAR, bar, SCROLL_STEP)
        rt.sleep(0.8)
    logger.info("通行证领了 %d 个", n)
    return n


def run(rt) -> str:
    got = claim_missions(rt)
    rt.sleep(1)
    n = claim_pass(rt)
    nav.goto_home(rt)
    tabs = "、".join(got) if got else "无"
    return f"任务奖励：{tabs}；通行证：{n} 个"
