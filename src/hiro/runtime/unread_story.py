"""未读剧情：停下等人看，不替人跳过（用户 2026-11-20）。

开关 HIRO_UNREAD_STORY：skip（缺省，和以前一样跳过）/ stop。stop 时：
- 识别：剧情页点 SKIP（或快进）后，游戏对未读剧情会弹「スキップ確認：未読のコミュです」/ 快进确认框；读过的剧情直接跳过、不弹。
  所以这个确认框就是「未读」的信号（KAA 的 handle_unread_commu、主循环 FIRST_RUN_SETTINGS 都在这里点「決定」，stop 时改走这里）。
- 动作：点「キャンセル」（不跳），写等人文件（HIRO_WAIT_FILE，缺省 %LOCALAPPDATA%/hiro/waiting-for-user.txt）、发系统通知，然后等：
  - 删掉等人文件 → 继续；如果还停在剧情里，接下来 ALLOW_SKIP_S 秒内的未读确认框按「決定」（= 你同意跳过这段）；
  - 连续 LEFT_POLLS 次认出是日文原版的游戏页面、不在剧情里（你自己看完 / 手动跳过了）→ 删掉等人文件，继续；
    汉化插件开着（界面是中文、认不出页面）时不算，接着等：关掉汉化后程序才继续；
  - 剧情完了、紧接着又是一页带剧情底栏的提示（N.I.A 営業开头那句，12-28）：左上的剧情标题没了、台词一直没动
    （约 9 秒；没抓到离开剧情页的那一帧时约 30 秒，都不超过时限的一半）→ 交回主循环点 SKIP（真是另一段未读剧情会再弹确认框、再停下，不会漏）；
  - 剧情框的文字 HIRO_UNREAD_TIMEOUT_S 秒（缺省 60）没变（没人在推进剧情）→ 关游戏 / 模拟器（hiro.runtime.close_game，目标按 HIRO_CLOSE_GAME，没开时关模拟器），
    抛 UnreadStoryTimeout（ResumeBlocked 的子类：run_hif 退出码 3）。培育进度在服务器上，下次 `run_hif resume` 接着跑。
  「有没有人在看」只看剧情框文字（OCR）：剧情里人物待机、风吹等画面一直在动，按像素变化判不了（用户 11-20）。
  剧情里插的过场动画 / LIVE（没有剧情底栏、或横屏）是剧情自己在播，不计空闲（最多 PLAYING_MAX_S）；横屏帧也不算「回到游戏」（用户 11-21）。
  对话文字逐字打出来也算变化，那只在有人点了之后才发生。
- 授業开场（左上页签只写「授業」，只是训练员的提示）例外：点キャンセル后再点一下台词框，点完剧情就没了（进了授業三选一）就不等人、
  不通知；进了下一句 / 认不出照常等人（用户 12-16）。真剧情不多点这一下。
- 突破过场（选拔打完的「第N回突破!」，有底栏、没台词）例外：点キャンセル后自己走进结算（右上「審査基準」HUD），不等人、不通知；
  后面的「〜を削除しました」是结算的一部分（用户 11-24、12-21）。出了台词 / 一直认不出照常等人。这一步不点画面。
- 等的时间按暂停计（pause_flag.hold），空转看门狗、收尾超时不会把它算成没进展。
- 进入等待时存一帧到 reports/live/unread/（剧情框位置的校准样本）。
另外 stop 时开局的「早送り設定」不再打开「未読コミュでも早送り」，「演出スキップ設定」不动剧情类开关（skip_settings）。
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from hiro.loop.errors import ResumeBlocked

logger = logging.getLogger(__name__)

POLL_S = 3.0
DIALOG_Y = (760, 1240)  # 剧情框（含名字条）的 y 范围（720×1280）；底栏按钮的字另外去掉
BAR_WORDS = ("ログ", "AUTO", "AUT0", "SKIP", "早送", "SKI")
SAME_TEXT = 0.8  # 剧情框文字相似度达到这个算没变（OCR 同一帧读两次会差一两个字）
LEFT_POLLS = 5  # 连续这么多次（约 15 秒）不在剧情页、也没有确认框，才算你已经看完 / 手动跳过
LEFT_POLLS_SURE = 2  # 认出明确的游戏页面词（GAME_PAGE_WORDS）时：连续这么多次就算剧情结束（不用等 15 秒）
# 剧情里也会插过场动画 / LIVE（没有剧情底栏、可能横屏，用户 11-21）：这时剧情自己在播，不算没人推进；
# 但一直没有底栏超过这么久（比如你把界面隐藏了走开），照常计时
PLAYING_MAX_S = 600.0
ALLOW_SKIP_S = 120.0  # 删等人文件后这么久内的未读确认框按「決定」
# 授業开场（训练员一两句、セレクトチェンジ的「AをBにチェンジ」）也用剧情框，游戏也弹未读确认框，但不是剧情（用户 12-16）。
# 认出来时点キャンセル后再点一下台词框：这么久内剧情页没了、回到游戏 = 只是提示，不停；进了下一句 / 认不出 = 照常当剧情停下
LESSON_TAB = "授業"
LESSON_TAB_BOX = (330, 110)  # 左上页签：中心 x、y 都小于这个（720×1280）
INTRO_CHECK_S = 5.0  # 授業开场点完到授業三选一的过渡时长没有实机数据，宽一点（超了只是照常通知）
INTRO_BAR_WAIT_S = 1.5  # 点キャンセル后等剧情底栏重新认出来最多这么久（确认框淡出、底栏淡入）
INTRO_SURE = 2  # 连续这么多帧认出游戏页才算授業开场结束（单帧 OCR 漏读剧情底栏时不误判，同 LEFT_POLLS_SURE）
INTRO_POLL_S = 0.5
# 选拔「第N回突破!」过场也弹未读确认框，但没有台词，自己走进结算。12-21 实机：点キャンセル后约 1 秒就是结算演出；
# 本机 155 张未读帧里真剧情基本没有「審査基準」；例外：剧情里花 P / 掉体力时 HUD 会盖出来（11-24 おでかけ -50P），台词框还在，
# 所以还要台词框位置没有台词
HUD_WORD = "審査基準"
HUD_TAB = "選抜試験"  # 左上页签「H.I.F選抜試験」
HUD_MAX_Y = 140  # 右上 HUD 的字中心 y 小于这个（720×1280）
LINE_Y = (900, 1130)  # 名字条 + 台词的中心 y（720×1280）
PASSED_CHECK_S = 5.0  # 既没台词也没 HUD 时最多看这么久，之后照常等人；连续两帧有台词就判定，不等满


# 左上角的剧情标题（「おでかけ」「プロデュースコミュ」、支援卡名 + 话名）：12 月 197 段等人里留有截图的，剧情没完时一直都在
TITLE_BOX = LESSON_TAB_BOX
TITLE_SAME = 0.5  # 标题相似度达到这个算同一个（淡入淡出时会错读几个字：「小恩魔」「秘密の道味」）
OVER_S = 9.0  # 标题没了、中间离开过剧情页、台词没动：这么多秒就算剧情已经完了
OVER_UNSURE_S = 30.0  # 标题没了，但没抓到离开剧情页的那一帧（拿卡页点得快），或一直没读到过标题：等久一点
AGAIN_S = 30.0  # 交回后这么久内又停在同一句上 = 确实是没标题的未读剧情：这次不再交回，照常计时关游戏


class UnreadStoryTimeout(ResumeBlocked):
    """未读剧情等人超时，已关游戏。"""


def mode(env: Mapping[str, str] | None = None) -> str:
    v = ((env if env is not None else os.environ).get("HIRO_UNREAD_STORY") or "skip").strip().lower()
    if v not in ("skip", "stop"):
        logger.warning("HIRO_UNREAD_STORY=%r 不认识（skip / stop），按 skip", v)
        return "skip"
    return v


def stopping(env: Mapping[str, str] | None = None) -> bool:
    return mode(env) == "stop"


def timeout_s(env: Mapping[str, str] | None = None) -> float:
    try:
        return max(15.0, float((env if env is not None else os.environ).get("HIRO_UNREAD_TIMEOUT_S") or 60))
    except ValueError:
        return 60.0


def wait_file(env: Mapping[str, str] | None = None) -> Path:
    env = env if env is not None else os.environ
    if env.get("HIRO_WAIT_FILE"):
        return Path(env["HIRO_WAIT_FILE"])
    base = env.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "hiro" / "waiting-for-user.txt"


def _norm(t: str) -> str:
    return t.replace(" ", "").replace("　", "")


def _texts_only(items) -> list[str]:
    return [t if isinstance(t, str) else t[0] for t in items]


def dialog_text(items) -> str:
    """剧情框里的文字（去掉底栏按钮）。items：字符串，或 (文字, 中心 y)；有 y 时只取 DIALOG_Y 里的。"""
    out = []
    for it in items:
        t, y = (it, None) if isinstance(it, str) else (it[0], it[1])
        n = _norm(t)
        if not n or any(w in n.upper() for w in BAR_WORDS) or (y is not None and not DIALOG_Y[0] <= y <= DIALOG_Y[1]):
            continue
        out.append(n)
    return "".join(out)


class Screen(list):
    """一帧的 OCR 结果 [(文字, 中心 y)]，带 portrait（竖屏）、page（主循环判页结果的页名，没判 None）、tab（左上角的字）。"""

    portrait = True
    tab: Sequence[str] | None = None  # None = 没读
    page: str | None = None


# 主循环判页（hiro.vision.classify）认出这些以外的页 = 已经回到游戏（剧情结束）。11-28 DMM：剧情后是「活動支給」页，
# 页面上只有汉字（活動支給 / 審査基準），GAME_PAGE_WORDS 和假名数都不中，被当成过场干等（最多 PLAYING_MAX_S 后还会关游戏）
NOT_GAME_PAGES = (
    None,
    "unknown",
    "commu",
    "DIALOG",
    "LOADING",
    "TRANSITION",
    "LIVE",
)  # 剧情中间也会有黑屏加载 / 过场 / LIVE


def read_screen(img, classify: Callable | None = None) -> Screen:
    """截图 → Screen（等人时用）。横屏（LIVE / 部分过场）记 portrait=False；给了 classify（img → PageHit）时记页名。"""
    from hiro.vision.ocr import screen_texts

    boxes = screen_texts(img)
    out = Screen((b.text, b.rect.center.y) for b in boxes)
    x, y = TITLE_BOX
    out.tab = [n for b in boxes if b.rect.center.x < x and b.rect.center.y < y and len(n := _norm(b.text)) >= 2]
    out.portrait = img is None or img.shape[0] >= img.shape[1]
    if classify is not None and img is not None:
        try:
            out.page = getattr(classify(img), "name", None)
        except Exception as e:  # noqa: BLE001  判页出错：只按文字判
            logger.info("未读剧情：判页出错：%r", e)
    return out


def _changed(a: str | None, b: str) -> bool:
    if a is None:
        return True
    from difflib import SequenceMatcher

    return a != b and SequenceMatcher(None, a, b).ratio() < SAME_TEXT


def _same_title(a: Sequence[str], b: Sequence[str]) -> bool:
    """两帧左上角的字里有一个对得上（容错读）。"""
    from difflib import SequenceMatcher

    return any(SequenceMatcher(None, x, y).ratio() >= TITLE_SAME for x in a for y in b)


def is_unread_dialog(texts) -> bool:
    """「スキップ確認」/ 快进确认框（未読のコミュです …）。"""
    flat = [_norm(t) for t in _texts_only(texts)]
    return any("未読" in t for t in flat) and any(("スキップ" in t or "早送り" in t) for t in flat)


FF_WORDS = ("早送", "快进", "快進", "快转", "快轉")  # 底栏「早送り」；后几个是汉化插件开着时可能的译名
BAR_KEYS = ("ログ", "AUT", "SKI", "LOG", "跳过", "跳過", "自动", "自動", "日志", "日誌", "记录", "記録")
# 认得出的游戏页面（日文原版界面）：看到这些字才算「剧情已经结束、回到了游戏」。汉化插件开着时界面是中文，
# 程序认不出页面，宁可接着等（超时就关游戏），也不在看不懂的界面上继续操作（AGENTS.md：游戏界面必须是日文原版）
# 只用带假名的词：体力 / 決定 / 相談 这类汉字词中文界面里也有（测试 test_chinese_ui_after_story_does_not_resume）
GAME_PAGE_WORDS = ("レッスン", "ドリンク", "残りターン", "スキルカード", "次へ", "プロデュース", "アイテム", "おでかけ",
                   "お休み", "ホーム", "キャンセル", "パラメータ",
                   # 剧情结束直接进考试（11-20 DMM：第 2 回 選抜試験 的开场剧情 → Now loading → 考试开始页，没认出来，干等 60 秒关了游戏）
                   "スター性", "ターン", "オーディション", "ステージ", "NOWLOADING", "LOADING",
                   # 游戏系统提示（11-24 mao3：剧情后进选拔第 3 场前的「思考の基本と視線の基本を削除しました」只有 8 个假名，
                   # 被当成过场干等 23 秒）。剧情页有底栏，is_commu 先排除，剧情台词里的「わかりました」不会走到这里
                   "削除しました", "獲得しました", "強化しました", "チェンジしました", "上昇した")  # fmt: skip
KANA_MIN = 8  # 没命中上面的词时：假名至少这么多字、又没有简体中文专用字，也算日文原版页面
SIMPLIFIED_ONLY = set(
    "的了们这个说吗么没时对还会为过让给现样着里么么吧呢该么点关开发东车门间问"
)  # 汉化插件译文常见、日文里不用的简体字


def _kana(text: str) -> int:
    return sum(1 for ch in text if "ぁ" <= ch <= "ゟ" or "ァ" <= ch <= "ヺ")


def is_lesson_intro(boxes) -> bool:
    """授業开场：左上页签只写「授業」（前面偶尔多一个图标读成的单字）。真剧情写「親愛度 第N話」「プロデュースコミュ」「おでかけ」等。
    12-16 本机 100 多张未读剧情帧离线核对，「授業」只出现在授業开场。boxes：OCR 框（.text、.rect.center.x / .y）。"""
    bx, by = LESSON_TAB_BOX
    # 页签前的图标偶尔和字读成一个框（「签授業」）：允许前面多一个字
    return any(
        b.rect.center.x < bx and b.rect.center.y < by and (n := _norm(b.text)).endswith(LESSON_TAB) and len(n) <= 3
        for b in boxes
    )


def _intro_ends(advance: Callable[[], object], texts: Callable[[], list], sleep, clock) -> bool:
    """授業开场：点一下台词框，INTRO_CHECK_S 内回到认得出的游戏页（授業三选一等）返回 True；进了下一句 / 一直认不出返回 False。"""
    t0 = clock()
    while True:
        try:
            cur = texts()
        except Exception as e:  # noqa: BLE001
            logger.info("未读剧情：授業开场点之前截图失败：%r", e)
            cur = None
        if cur is not None and is_commu(cur) and not is_unread_dialog(cur):
            break
        if clock() - t0 >= INTRO_BAR_WAIT_S:
            logger.info("未读剧情：授業开场点之前画面不是剧情（确认框还在？），不点，照常等人")  # 不算降级
            return False
        sleep(INTRO_POLL_S)
    before = dialog_text(cur)
    advance()
    t0, sure = clock(), 0
    while clock() - t0 < INTRO_CHECK_S:
        sleep(INTRO_POLL_S)
        try:
            cur = texts()
        except Exception:  # noqa: BLE001  截图失败：再看一次
            continue
        portrait = getattr(cur, "portrait", True)
        if is_commu(cur):
            sure = 0
            if _changed(before, dialog_text(cur)):
                return False  # 进了下一句（或台词逐字打完）：当剧情
            continue
        known = getattr(cur, "page", None) not in NOT_GAME_PAGES
        sure = sure + 1 if portrait and not is_unread_dialog(cur) and (known or is_game_page(cur)) else 0
        if sure >= INTRO_SURE:
            return True
    return False


def is_commu(texts) -> bool:
    """剧情页底栏：「早送り」+ ログ / AUTO / SKIP 任一（同 HiroController._skip_commu 的判据）；汉化插件的译名也认。"""
    texts = _texts_only(texts)
    up = [t.upper() for t in texts]
    return any(w in t for t in texts for w in FF_WORDS) and any(k in t for t in up for k in BAR_KEYS)


def has_hud(items) -> bool:
    """选拔后的删卡画面：顶上有「審査基準」HUD 和「H.I.F選抜試験」页签，没有剧情底栏。items：[(文字, 中心 y)]。
    授業 / 外出 / 本戦的 HUD 页签不同，不算（用户 12-21：凑数剧情也不跳）。"""
    from hiro.vision.textnorm import contains

    top = [it[0] for it in items if not isinstance(it, str) and it[1] < HUD_MAX_Y]
    return not is_commu(items) and all(any(contains(t, w) for t in top) for w in (HUD_WORD, HUD_TAB))


def _line_box(items) -> bool:
    """台词框的位置有台词（不看底栏）。结算提示「〜を削除しました」也在这一带，不算；背景读出的单个乱字不算。"""
    text = "".join(_norm(it[0]) for it in items if not isinstance(it, str) and LINE_Y[0] <= it[1] <= LINE_Y[1])
    if any(w in text for w in GAME_PAGE_WORDS if w.endswith("した")):
        return False
    return sum("ぁ" <= ch <= "ヺ" or "一" <= ch <= "鿿" for ch in text) >= 2


def _scene_passes(texts: Callable[[], list], sleep, clock) -> bool:
    """点キャンセル后不点画面、只看：连续 INTRO_SURE 帧是选拔的 HUD、又没有台词返回 True（突破过场，自己走完了）；
    连续 INTRO_SURE 帧有台词返回 False（确认框淡出时的残字只有一帧）；PASSED_CHECK_S 内都看不出也返回 False。"""
    from hiro.runtime.loop import _pass_through

    t0, sure, talk = clock(), 0, 0
    while True:
        try:
            cur = texts()
        except _pass_through():
            raise
        except Exception as e:  # noqa: BLE001  截图失败：再看一次
            logger.info("未读剧情：看是不是突破过场时截图失败：%r", e)
            cur = None
        if cur is not None:
            sure = sure + 1 if has_hud(cur) and not _line_box(cur) and not is_unread_dialog(cur) else 0
            if sure >= INTRO_SURE:
                return True
            # 不用 dialog_text：它含底栏那一行，▷▷ 图标读成「DD」会把没有台词的过场当成有台词
            talk = talk + 1 if is_commu(cur) and not is_unread_dialog(cur) and _line_box(cur) else 0
            if talk >= INTRO_SURE:
                return False
        if clock() - t0 >= PASSED_CHECK_S:
            return False
        sleep(INTRO_POLL_S)


def has_game_word(texts) -> bool:
    """画面上有明确的游戏页面词（GAME_PAGE_WORDS），不是只靠假名数量猜的。"""
    up = [_norm(t).upper() for t in _texts_only(texts)]
    return not is_commu(texts) and any(w in t for t in up for w in GAME_PAGE_WORDS)


def is_game_page(texts) -> bool:
    """日文原版的游戏页面（不在剧情里）。"""
    texts = _texts_only(texts)
    if is_commu(texts):
        return False
    up = [_norm(t).upper() for t in texts]
    if any(w in t for t in up for w in GAME_PAGE_WORDS):
        return True
    joined = "".join(up)
    return _kana(joined) >= KANA_MIN and not (set(joined) & SIMPLIFIED_ONLY)


# Windows 通知（Toast）：借 PowerShell 的 AppId 发，scenario=reminder 会一直留在屏幕上直到点掉，带提示音。
# 托盘气泡（NotifyIcon.ShowBalloonTip）在 Windows 11 + 管理员进程（DMM 版）下 11-20 实测没弹出来，所以换成这个。
# 标题 / 正文经环境变量传进去（不拼进命令行，免得引号和中文出问题）
TOAST_PS = (
    "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null;"
    "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null;"
    "$t = [Security.SecurityElement]::Escape($env:HIRO_NOTIFY_TITLE); $b = [Security.SecurityElement]::Escape($env:HIRO_NOTIFY_BODY);"
    "$x = New-Object Windows.Data.Xml.Dom.XmlDocument;"
    "$x.LoadXml(\"<toast scenario='reminder'><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual>"
    "<actions><action content='OK' arguments='dismiss' activationType='system'/></actions>"
    "<audio src='ms-winsoundevent:Notification.Reminder'/></toast>\");"
    r"$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe';"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))"
)


# 标题、正文当参数传，不拼进脚本：AppleScript 的字符串只认双引号，拼的话还要转义（CodeRabbit #661）
MAC_NOTIFY = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")


def notify(title: str, body: str) -> None:
    """系统通知，尽力而为（失败只记日志）：Windows 发 Toast（TOAST_PS），macOS 用 osascript（MAC_NOTIFY，没实测）。
    HIRO_NOTIFY=0 关掉。"""
    if os.environ.get("HIRO_NOTIFY") == "0":
        return
    try:
        if sys.platform == "win32":
            env = dict(os.environ, HIRO_NOTIFY_TITLE=title, HIRO_NOTIFY_BODY=body)
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", TOAST_PS], env=env,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
        elif sys.platform == "darwin":
            subprocess.Popen(["osascript", *(x for line in MAC_NOTIFY for x in ("-e", line)), title, body])
    except Exception as e:  # noqa: BLE001
        logger.warning("发通知失败：%r", e)


_allow_until = [0.0]


_over: list = [float("-inf"), None]  # 上次按「剧情已经完了」交回的时刻、那一页的台词


def allow_skip(now: float | None = None) -> bool:
    """你删了等人文件后的一小段时间里，未读确认框按「決定」。"""
    return (time.monotonic() if now is None else now) < _allow_until[0]


def _save_frame(snap, folder: str = "unread") -> None:
    if snap is None:
        return
    try:
        import cv2

        img = snap()
        d = Path("reports/live") / folder
        d.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(d / f"{time.strftime('%Y%m%d-%H%M%S')}.png"), img)
    except Exception as e:  # noqa: BLE001
        logger.warning("未读剧情：存帧失败：%r", e)


def _show_game(env: Mapping[str, str], why: str = "未读剧情") -> None:
    """DMM 版：后台点击把游戏窗口挪到了点击点落在光标下的位置，常常半个窗口在屏幕外，人没法看剧情。挪到屏幕正中（用户 11-20）。"""
    from hiro.devices import device_name

    if device_name(env=env) != "dmm" or sys.platform != "win32":
        return
    try:
        from hiro.devices import win_window

        pos = win_window.center()
        logger.info("%s：游戏窗口挪到屏幕正中 %s", why, pos)
    except Exception as e:  # noqa: BLE001
        logger.warning("%s：挪游戏窗口失败：%r", why, e)


def _is_intro(intro: Callable[[], bool]) -> bool:
    """intro() 出了普通异常（截图 / OCR）：当不是授業开场，照常通知等人（#654 CodeRabbit：原来整个 handle 抛出去，跳过等人）。
    停机 / 日切换 / 设备没了这类主循环兜底也不接的照样往外抛。"""
    from hiro.runtime.loop import _pass_through

    try:
        return bool(intro())
    except _pass_through():
        raise
    except Exception as e:  # noqa: BLE001
        logger.warning("未读剧情：判授業开场时截图 / 识别出错（%r），按剧情暂停等人", e)  # 不算降级：退回原来的停下等人
        return False


def handle(*, cancel: Callable[[], object], confirm: Callable[[], object], texts: Callable[[], list],
           snap: Callable[[], object] | None = None,
           sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
           close: Callable[..., object] | None = None, notifier: Callable[[str, str], None] = notify,
           env: Mapping[str, str] | None = None, intro: Callable[[], bool] | None = None,
           advance: Callable[[], object] | None = None) -> str:  # fmt: skip
    """未读确认框在屏幕上时调。skip 模式 / 刚同意过跳过：点「決定」返回 "skipped"。
    stop 模式：点「キャンセル」，等人；返回 "user"（删了等人文件）/ "left"（剧情页不在了）；超时关游戏并抛 UnreadStoryTimeout。
    intro() 为真（授業开场）且给了 advance（点台词框）：先点一下，点完剧情就没了返回 "intro"（不等人、不通知）；
    还有下一句就照常等人。真剧情不多点（不跳过第一句）。
    点キャンセル后没有台词、自己走进结算（突破过场）：返回 "passed"（不等人、不通知）。"""
    env = env if env is not None else os.environ
    if not stopping(env) or allow_skip(clock()):
        confirm()
        return "skipped"
    cancel()
    if intro is not None and advance is not None and _is_intro(intro):
        if _intro_ends(advance, texts, sleep, clock):
            logger.info("未读剧情：授業开场，点一下就结束了（只是提示，不是剧情），不暂停")
            return "intro"
        logger.info("未读剧情：授業开场点一下后还有下一句（或认不出），按剧情暂停等人")
    from hiro.loop.pause_flag import hold

    with hold():
        passed = _scene_passes(texts, sleep, clock)
    if passed:
        logger.info("未读剧情：没有台词、已经到选拔后的删卡画面（突破过场），不暂停")
        return "passed"
    _show_game(env)
    path = wait_file(env)
    limit = timeout_s(env)
    msg = (f"{time.strftime('%Y-%m-%d %H:%M:%S')} 遇到未读剧情，已暂停。\n"
           f"看完剧情程序会自己继续；想跳过就删掉这个文件；剧情 {limit:.0f} 秒没推进会关闭游戏。\n")  # fmt: skip
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(msg, encoding="utf-8")
    except OSError as e:
        logger.warning("写等人文件 %s 失败：%r", path, e)
    logger.warning("未读剧情：点了キャンセル，暂停等人（%s；剧情 %.0f 秒没推进就关游戏）", path, limit)
    _save_frame(snap)
    notifier(
        "数字小广：遇到未读剧情",
        f"已暂停。看完会自动继续；删掉 {path.name} 就跳过；剧情 {limit:.0f} 秒没推进会关闭游戏。",
    )
    with hold():
        last_change, away, sure, last_text, playing_since = clock(), 0, 0, None, None
        title, gap, over = (), False, None  # 这段剧情的标题；读到标题后离开过剧情页；(有没有别的标题, 从何时起台词没动)
        again = _over[1] if clock() - _over[0] < AGAIN_S else None
        while True:
            sleep(POLL_S)
            if not path.exists():
                _allow_until[0] = clock() + ALLOW_SKIP_S
                logger.warning("未读剧情：等人文件删了，继续（%.0f 秒内的未读确认框按「決定」）", ALLOW_SKIP_S)
                return "user"
            try:
                cur = texts()
            except Exception as e:  # noqa: BLE001
                logger.warning("未读剧情：等人时截图失败：%r", e)
                cur = None
            if cur is not None:
                portrait = getattr(cur, "portrait", True)
                # 横屏（剧情里的 LIVE）不算回到游戏：字幕 / 曲目信息里也有假名
                # 主循环认得出的游戏页；剧情底栏还在就不算（判页把剧情里的选项框之类认成别的页时不提前继续，11-28 review）
                known = portrait and not is_commu(cur) and getattr(cur, "page", None) not in NOT_GAME_PAGES
                game = portrait and (known or is_game_page(cur)) and not is_unread_dialog(cur)
                away = away + 1 if game else 0
                sure = sure + 1 if (game and (known or has_game_word(cur))) else 0
                if away >= LEFT_POLLS or sure >= LEFT_POLLS_SURE:
                    path.unlink(missing_ok=True)
                    logger.warning("未读剧情：剧情页已经不在了（看完 / 手动跳过），继续")
                    return "left"
                if not portrait or not is_commu(cur):
                    gap, over = bool(title), None
                    # 过场动画 / 剧情里的 LIVE：剧情自己在播，不算没人推进（最多 PLAYING_MAX_S，之后照常计时）
                    playing_since = clock() if playing_since is None else playing_since
                    if clock() - playing_since < PLAYING_MAX_S:
                        if last_text is not None:
                            logger.info("未读剧情：过场 / LIVE 在播（没有剧情底栏），不计空闲")
                        last_change, last_text = clock(), None
                        continue
                else:
                    playing_since = None
                    text = dialog_text(cur)
                    tab = getattr(cur, "tab", None)
                    if tab and (not title or _same_title(title, tab)):
                        title, gap, over = title or tab, False, None  # 还是同一段剧情（中间只是过场）
                    elif tab is not None:
                        if tab:
                            gap = False  # 换成了别的标题：接着的是下一段剧情，之后偶尔漏读一帧标题不能按短的算
                        if over is None or over[0] != bool(tab) or _changed(last_text, text):
                            over = (bool(tab), clock())
                        # 别的标题：人可能正在看，等到时限的一半再交回（已读的话 SKIP 就过了）
                        need = limit / 2 if tab else min(OVER_S if gap else OVER_UNSURE_S, limit / 2)
                        if clock() - over[1] >= need and (again is None or _changed(again, text)):
                            _over[:] = [clock(), text]
                            path.unlink(missing_ok=True)
                            logger.warning("未读剧情：剧情已经完了，现在是另一页（%s…），继续", text[:20])
                            return "left"
                    if _changed(last_text, text):
                        if last_text is not None:
                            logger.info("未读剧情：剧情在推进（%s…）", text[:20])
                        last_change, last_text = clock(), text
            if clock() - last_change >= limit:
                break
    with contextlib.suppress(OSError):
        path.write_text(msg + f"{time.strftime('%H:%M:%S')} 超时没人管，已关闭游戏。\n", encoding="utf-8")
    from hiro.runtime import close_game

    what = close_game.target(env)
    (close or close_game.close)("emulator" if what == "off" else what, why="未读剧情等人超时")
    raise UnreadStoryTimeout(f"未读剧情 {limit:.0f} 秒没推进，已关闭游戏；看完剧情后 run_hif resume 续跑")
