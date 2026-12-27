"""续跑进培育、结算收尾回首页、活動支給（去 KAA 设计稿 §3.5；替代 hiro.loop.resume.enter_produce / finish_produce_end 和 KAA 的
AllowanceContext.claim）。跑在 hiro.runtime.Runtime 上，判据和旧版同一份（hiro.loop.resume_rules），不 import KAA / kotonebot。

规矩（同旧版）：破弃框只点キャンセル并停（中断层 red_line + opening.enter_produce）；结算后到了培育 / 本战开始确认页就到此为止、
绝不点开始（是否开下一局由上层决定）；有购买 / ジュエル字样的领奖页不点；关注制作人等花费类按钮不点。
"""

from __future__ import annotations

import logging
import re
import time

from hiro.loop import resume_rules as rr
from hiro.progress import report as report_progress
from hiro.runtime import nav, photo_pick
from hiro.runtime.loop import DONE, Outcome
from hiro.vision.ui_templates import box

logger = logging.getLogger(__name__)

RESUME_TIMEOUT = 40.0
LESSON_PARAM_UP = "上昇した"  # 课程结束属性上涨条「Vo.が0上昇した!」
LESSON_PARAM_UP_TAP = (360, 640)  # 画面中间空白（12-01 Windows 实机：点这里翻到「PERFECT / 獲得Pポイント」）
BRIEFING_HEAD, BRIEFING_PASS = "審査基準", "合格条件"  # 考前说明页（初 / H.I.F / N.I.A）的两个标题，N231
UNKNOWN_HOME_S = 8.0  # 续跑时画面一直认不出这么久：按回首页的按钮点一下（主页通知框之类，中断层没接的）
FINISH_TIMEOUT = 180.0
BLANK_TAP = (12, 12)  # 没有按钮的过场：点左上角空白（同 KAA skip() / hiro.loop.advance.ADVANCE_TAP）
END = Outcome("end", "培育结束")  # 页面处理器返回它：这一局打完了，Runtime.run 正常结束


def _texts(f) -> list[str]:
    return [t.text.replace(" ", "") for t in f.texts]


# 标题画面（左上「Ver. x.y.z」「プロデューサーID: タップで表示」、右下「メニュー」）：游戏刚重开时续跑会停在这里
# （11-26 C1：游戏卡死后重开，续跑 40 秒没进培育，因为不认识标题页）
TITLE_ID_HINT = "プロデューサーID"
TITLE_OTHER_HINTS = ("Ver.", "メニュー", "データ連携", "BANDAI")


def at_title(texts: list[str]) -> bool:
    return any(TITLE_ID_HINT in t for t in texts) and any(h in t for t in texts for h in TITLE_OTHER_HINTS)


def leave_title(rt) -> None:
    """标题页 → 首页，走日切换恢复同一条路（TAP TO START / 空白处、数据下载点确认、登录奖励 / 公告点掉，有购买字样不点）。
    点进去弹「機種変更…データ連携」框时 recover_to_home 抛 DataLinkBlocked 停机，交给玩家（登录 / 连携是用户本人的事）。"""
    from hiro.loop import date_change
    from hiro.produce.ops import ocr_boxes
    from hiro.runtime.loop import ResumeBlocked
    from hiro.vision.classify import classify

    logger.info("续跑：游戏在标题页，先回首页")

    ok = date_change.recover_to_home(
        lambda: rt.screen.shot().img, rt.device.tap, ocr_boxes, lambda img: classify(img).name == "home"
    )
    if not ok:
        raise ResumeBlocked("续跑：游戏停在标题页，没能回到首页")


def resume_produce(rt, timeout: float = RESUME_TIMEOUT) -> str:
    """进行中的培育续跑：首页 / 「プロデュース再開」框 → 点「再開する」→ 进培育。返回 resumed（点了再開）/ already（本来就在培育里）。
    活动登录奖励挡在前面时点底部空白翻掉。
    认不出的画面（unknown）不当成「已在培育内」（Mac 11-17：主页连弹 5 个「親愛度STEP3解放」+「使用期限確認」，判成 unknown
    → 直接开主循环，182 秒停机）：先交中断层处理，一直认不出 UNKNOWN_HOME_S 秒就点回首页的按钮；认出培育页 / 剧情才算 already，
    到超时还认不出就停机（ResumeBlocked），不盲进主循环。"""
    from hiro.loop import comm_error
    from hiro.vision import card_move
    from hiro.vision.classify import classify_scene
    from hiro.vision.quick import quick_page

    state = {"tapped_resume": False, "clicked_ongoing": False, "unknown_since": None}
    if at_title([t.text for t in rt.screen.shot().texts]):
        leave_title(rt)  # 回首页可能要下载数据，单独计时，不占续跑的 40 秒

    def step(f):
        if (btn := rr.resume_button(f.texts)) is not None or (btn := nav.find(f, "Produce.ButtonResume")) is not None:
            rt.device.tap(*btn.rect.center)
            state["tapped_resume"] = True
            return None
        if rr.resume_title(f.texts):
            # N117（11-30 Windows）：框正在往上滑，「再開する」还在屏幕外。判页会先认成 DIALOG（area produce），
            # 不能当成「已在培育内」去开主循环（那边没有这个框的处理器、LLM 见リタイア不点，180 秒停机）：等按钮滑进来
            return None
        home = nav.at_home(f)
        if state["tapped_resume"] and not home:
            return "resumed"
        if not home:
            texts = [t.text for t in f.texts]
            if any(h in t for t in texts for h in comm_error.TITLE_HINTS):  # noqa: SIM102
                # 通信エラー（E209 资源下载失败等）：有リトライ 只点リトライ。11-19：续跑入口没认这个框，判 unknown 9 秒后把
                # 「X タイトルへ」上的 X 当成关闭图标点了，游戏回标题（违反「通信错误一般不点タイトルへ」）。
                # 登录失效款由 handle 重截一帧核对后点一次タイトルへ 再停机；认不出款式的只有タイトルへ 不点、停机
                if (
                    comm_error.handle(f.boxes, rt.device.tap, sleep=rt.sleep, recheck=lambda: rt.screen.shot().boxes)
                    is not None
                ):
                    state["unknown_since"] = None
                    return None
            if any(LESSON_PARAM_UP in t for t in texts):
                # N137（12-01 Windows 秦谷美鈴）：续跑起点停在课程结束的「Vo.が0上昇した!」（属性上涨条），判页认不出（unknown），
                # 40 秒「续跑进培育」超时。点一下空白翻过去，下一页（PERFECT / 獲得Pポイント）判得出是培育内
                rt.device.tap(*LESSON_PARAM_UP_TAP)
                state["unknown_since"] = None
                return None
            q = quick_page(f.img)
            if (
                q
                and q.get("page") == "TRANSITION"
                and (q.get("fields") or {}).get("kind") == "login_bonus"
                and q.get("tap")
            ):
                rt.device.tap(*q["tap"])  # 活动登录奖励（培育外）：翻掉再说
                return None
            if (pos := nav._login_bonus_step(f)) is not None:
                # N151（12-02 Mac）：日切换后续跑停在每日登录奖励页，判页认成 DIALOG（area produce）当「已在培育内」开主循环，
                # 主循环没有首页处理器，LLM 把首页「課題」TAP 横幅当プロデュース中点进初星課題。先翻掉再判
                logger.info("续跑：每日登录奖励，点空白翻掉")
                rt.device.tap(*pos)
                state["unknown_since"] = None
                return None
            hit = classify_scene(f.img)
            if hit.area == "produce" or hit.name in ("commu", "LIVE"):
                # LIVE：培育里的横屏演出（初 True End 等，协调 11-17）。主循环有 LandscapeGuard 和「TAP TO START」，交给它
                logger.info("已在培育内（%s），直接开始主循环", hit.name)
                return "already"
            if card_move.is_card_move(f.img):
                # 12-24 选拔：停在考试的「保留へ移動」选卡框上续跑，classify_scene 不认这个框，40 秒超时。主循环认得（EXAM_CARD_MOVE）
                logger.info("已在培育内（考试的技能卡移动框），直接开始主循环")
                return "already"
            alt = getattr(rt, "classify", None)
            if callable(alt) and ((h2 := alt(f.img)).name.startswith("NIA_") or h2.name == "HIF_EXAM_BRIEFING"):
                # Runtime 自己的判页认出了 N.I.A 特有页（营業场所 / 话题 / 试镜选档 / 加分，hiro.runtime.nia_sample 的判页包装）：
                # 也是在培育内（协调 11-17：在营業事件页 resume，40 秒「续跑进培育」没完成）。
                # 初的考前说明页（審査基準 / 合格条件 / タップして次へ）同样靠这层 OCR 兜底才认得出（协调 11-20：停在这一页 resume 40 秒超时）
                logger.info("已在培育内（%s），直接开始主循环", h2.name)
                return "already"
            flat = _texts(f)  # 去掉空格再比：OCR 常把标题读成「審査 基準」（CodeRabbit #402）
            if any(BRIEFING_HEAD in t for t in flat) and any(BRIEFING_PASS in t for t in flat):
                # N231（12-06 Mac 手毬 初 PRO 中間前）：考前说明页底部「タップして次へ」被偶像的手挡住、读不到，
                # 采样器的考前说明页认不出（它要这行字防倍率跳动的演出），40 秒「续跑进培育」超时。「審査基準」+「合格条件」
                # 只出现在培育内的考前说明页：算已在培育内，交给主循环（主循环里这页判 unknown，照常点空白翻过去）
                logger.info("已在培育内（考前说明页，「タップして次へ」读不到），直接开始主循环")
                return "already"
            now = rt.clock()
            if state["unknown_since"] is None:
                state["unknown_since"] = now
                logger.info("续跑：画面认不出（%s），不当成培育内，等中断层 / 回首页", hit.name)
            elif now - state["unknown_since"] >= UNKNOWN_HOME_S:
                if any(comm_error.TO_TITLE_BUTTON in t for t in texts):
                    # 画面上有「タイトルへ」：关闭图标可能就是这个按钮上的 X，不点，等它变（タイトルへ 只由 comm_error / date_change 认准了点）
                    logger.warning("续跑：画面认不出，但有「タイトルへ」，不点关闭按钮")
                    return None
                for name in nav.HOME_BUTTONS:
                    if (m := nav.find(f, name)) is not None:
                        logger.info("续跑：画面认不出 %.0fs，点 %s 回首页", now - state["unknown_since"], name)
                        nav.tap_match(rt, m)
                        state["unknown_since"] = now
                        break
            return None
        state["unknown_since"] = None
        if home and not state["clicked_ongoing"]:
            rt.device.tap(*box("Produce.BoxProduceOngoing").center)
            state["clicked_ongoing"] = True
        return None

    return rt.drive(step, timeout, "续跑进培育")


_BUTTON_ARROWS = re.compile(r"^[→＞>›»➡︎]+")


def _farm_result(rt) -> None:
    """刷回忆：这局留下的回忆带什么卡，写日志和 trace（任务结果读它）。出错不影响收尾。"""
    from hiro.brain import farm

    try:
        trace = getattr(getattr(rt, "session", None), "trace", None)
        text = farm.write_result(getattr(trace, "dir", None))
    except Exception as e:  # noqa: BLE001
        logger.warning("刷回忆：整理结果出错：%s", e)
        return
    if text:
        logger.info("%s", text)
        if (s := getattr(rt, "session", None)) is not None:
            s.note(text)


COMMU_SKIP_TAP = (225, 1200)  # 剧情底栏「SKIP」的位置（同快速判页 commu）
COMMU_BLIND_BEATS = 4  # 认出剧情、但连续这么多拍 SKIP 和底栏模板都没认出来：按固定位置点一下
REWAIT_MAX = 3  # 只点空白的这段时间里画面又变了（人在翻大图）：重新等人，最多这么多次，免得会动的结算页一直等
HANDS_OFF_S = 60.0  # 等人选照片、最后停在认不出的画面（多半是大图）：这么久之内只点左上角空白，不点按钮
COMMU_RETAP_S = 2.0  # 点过 SKIP 这么久之内不再点（剧情在收尾，第二下会落到下一页上，同 play.COMMU_RETAP_S）


OVER_STORY = ("TAPで次へ", "選抜試験突破者")  # 盖在暗掉的剧情底栏上的结算页（证书页）：不是剧情


def _story(rt, f, texts: list[str], t: dict) -> bool:
    """收尾路上插的剧情（12-21：选完照片、去本战开始页前播「親愛度 第33話」，原来当认不出的画面一直点左上角，台词被一句句点过去）：
    照主循环点 SKIP；弹「スキップ確認：未読のコミュです」按 HIRO_UNREAD_STORY 停下等人 / 跳过。返回这一帧是不是剧情。"""
    from hiro.runtime import scenes, unread_story
    from hiro.vision import quick

    if unread_story.is_unread_dialog(texts):
        if scenes.first_run_settings(rt, f):
            return True
        if unread_story.stopping():  # 标题「スキップ確認」没读到、正文读到了：照样停下等人
            scenes.unread_confirm(rt)
            return True
        return False
    bar = quick.commu_bar(f.img)
    if not bar and (not unread_story.is_commu(texts) or any(w in x for x in texts for w in OVER_STORY)):
        t["blind"] = 0
        return False
    now = rt.clock()
    if now - t.get("skip_at", -COMMU_RETAP_S) < COMMU_RETAP_S:
        return True
    if scenes.commu_skip(rt, f):
        t["skip_at"], t["blind"] = now, 0
        return True
    t["blind"] = t.get("blind", 0) + 1
    fresh = rt.screen.shot()  # OCR 没读到「SKIP」：重截核对还是剧情，按底栏位置点
    if quick.commu_bar(fresh.img) or (t["blind"] >= COMMU_BLIND_BEATS and unread_story.is_commu(_texts(fresh))):
        logger.info("结算：路上的剧情，按底栏位置点 SKIP")
        rt.device.tap(*COMMU_SKIP_TAP)
        t["skip_at"], t["blind"] = now, 0
    return True


REGEN_DIALOG_WAIT_S = 60.0  # 人自己点开的「再生成」确认框：等人处理这么久，还在就点「キャンセル」
REGEN_HOLD_MAX_S = 600.0  # 反复开着框时，不计入收尾超时的等待总共最多这么久
REGEN_CANCEL_GAP_S = 3.0  # 框还在淡出时别连点：「キャンセル」底下就是详情页的「再生成」
REGEN_GONE_FRAMES = 3  # 连续这么多帧没有框才算关了（OCR 会漏读一两帧）


def _regen_dialog(rt, f, texts, t) -> bool:
    """人在回忆详情页点了「再生成」：框里的「決定」可能花钻石 / 用券，绝不替人点。先等人处理，太久没动才点「キャンセル」；
    「キャンセル」读不到就一下都不点（收尾超时停机，交给人）。返回 True = 这一帧归这里管。
    t["guard"]：到过回忆生成 / 详情页、还没认出下一页，这段时间确认按钮一律不点。"""
    from hiro.brain import farm
    from hiro.loop.pause_flag import hold
    from hiro.runtime.opening import ASSIST_START_TEXT
    from hiro.vision.textnorm import contains

    # 只认开局确认框的整句：选拔的回忆详情页自己也有「アシストモード」标签，框弹出来时常露在外面
    assist = any(contains(s, ASSIST_START_TEXT) for s in texts)
    if photo_pick.is_memory_result(texts):
        t["guard"] = True
    elif assist or (
        photo_pick.is_after(texts) and not farm.has_confirm_button(texts) and not any("キャンセル" in s for s in texts)
    ):
        t["guard"] = False
    found, cancel = farm.open_regen_dialog(f.texts, bool(t.get("guard")))
    if found and photo_pick.is_photo_confirm(texts):
        found = False  # 照片保存确认框，另有处理
    if not found:
        t["regen_gone"] = t.get("regen_gone", 0) + 1
        if t["regen_gone"] >= REGEN_GONE_FRAMES:
            t.pop("regen_wait", None)
            t.pop("regen_beat", None)
        return False
    t["regen_gone"] = 0
    if "regen_wait" not in t:
        t["regen_wait"] = 0.0
        logger.warning(
            "结算：开着再生成 / 钻石确认框，不点「決定」；%.0f 秒没人处理就点「キャンセル」", REGEN_DIALOG_WAIT_S
        )
    if t["regen_wait"] < REGEN_DIALOG_WAIT_S and t.get("regen_held", 0.0) < REGEN_HOLD_MAX_S:
        t["regen_wait"] += 1.0 + rt.clock() - t.get("regen_beat", rt.clock())  # 加上截图、认字的时间
        with hold():  # 等人的时间不算收尾超时；hold 时 rt.clock 不走，这 1 秒自己加
            rt.sleep(1.0)
        t["regen_beat"] = rt.clock()
        t["regen_held"] = t.get("regen_held", 0.0) + 1.0
        return True
    if cancel is not None and rt.clock() - t.get("regen_cancel", -REGEN_CANCEL_GAP_S) >= REGEN_CANCEL_GAP_S:
        logger.warning("结算：再生成 / 钻石确认框没人处理，点「キャンセル」")
        rt.device.tap(*cancel)
        t["regen_cancel"] = rt.clock()
    rt.sleep(0.5)
    return True


def _wait_photo(rt, f, cap: float, on_page) -> str:
    """等人选回忆照片（photo_pick.wait）：文字和画面用同一帧；认不出的画面另存到 reports/live/photo/。"""
    from hiro.runtime import unread_story

    last = [f]

    def texts() -> list[str]:
        last[0] = rt.screen.shot()
        read = _texts(last[0])
        if photo_pick.on_photo_page(read) or photo_pick.is_photo_confirm(read):
            on_page()
        return read

    return photo_pick.wait(
        texts=texts,
        image=lambda: last[0].img,
        cap=cap,
        snap=lambda why: unread_story._save_frame(lambda: last[0].img, "photo"),
    )


def finish_produce_end(rt, *, go_home: bool = False, timeout: float = FINISH_TIMEOUT) -> bool:
    """培育结束后的结算画面（プロデュース完了、获得道具、升级、活动积分、回忆照片…）点回首页。返回 True：回到首页，或停在了
    开始确认页（go_home=False 时到此为止，是否开下一局由上层决定）。超时抛 ResumeBlocked。"""
    t = {"home_icon": (85, 1185), "settled": False}
    last_progress = ""

    def photo_progress(text: str) -> None:
        nonlocal last_progress
        if text != last_progress:
            report_progress(text)
            last_progress = text

    def first(f, words, *, exact=True, min_y=0):
        for b in f.texts:
            # 按钮左边的箭头图标常被 OCR 读进来（11-25 初结算总览页「→完了する」，精确比对不上，一直点空白 180 秒停机）
            s = _BUTTON_ARROWS.sub("", b.text.replace(" ", "").strip())
            if (s in words if exact else any(w in s for w in words)) and b.rect.center.y > min_y:
                return b
        return None

    def wait_photo(f) -> None:
        def on_page() -> None:  # 重新等人时又回到了选照片页：总上限从这里重新算
            if t["rewait"]:
                t["rewait"], t["photo_end"] = 0, time.monotonic() + photo_pick.cap_s()

        how = _wait_photo(rt, f, t["photo_end"] - time.monotonic(), on_page)
        unknown = how == "unknown"
        if how in (
            "user",
            "unknown",
        ):  # 人选完了 / 不知道到了哪页：可能正开着「再生成」的框，认出下一页之前不点确认按钮
            t["guard"] = True
        t["hands_off"], t["hands_img"] = (rt.clock() + HANDS_OFF_S if unknown else 0.0), None

    def step(f):
        nonlocal last_progress
        if nav.at_home(f):
            if not t["settled"]:
                # 一路没点过结算画面（开局前「先确保在首页」：一上来就在首页，或从编成菜单点 ⌂ 回来）。N139：原来照样写
                # 「结算画面已点完」，开局路上每局冒一句；刷回忆时还会把上一局的回忆当成这局结果再记一遍
                logger.info("回到首页（没有结算画面要点）")
                return True
            logger.info("结算画面已点完，回到首页")
            _farm_result(rt)
            return True
        texts = _texts(f)
        if _story(rt, f, texts, t):  # 排在按文字认页之前：台词里也会有「本戦へ」「決定」这些字
            return None
        if go_home and rr.is_home_move_confirm(texts):
            ok = next((b for b in f.texts if "OK" in b.text.upper() and b.rect.center.y > 1000), None)
            rt.device.tap(
                *(ok.rect.center if ok is not None else rr.HOME_MOVE_OK)
            )  # ホーム移動確認：OK 只是回首页，回忆保留
            return None
        if any("開始確認" in s or "本戦へ" in s for s in texts):
            if not go_home:
                logger.info("结算后到了培育开始确认页，停止点击（是否开局由上层决定）")
                _farm_result(rt)  # 这个出口也是这局结束：刷回忆结果照样记（CodeRabbit #219）
                return True
            if (m := nav.find(f, "Common.ButtonHome")) is not None:
                nav.tap_match(rt, m)
            else:
                rt.device.tap(*t["home_icon"])  # 左下角首页图标；绝不点「本戦へ」
            return None
        from hiro.brain import farm

        if (xy := farm.regen_step(f.texts)) is not None:
            if xy == farm.WAIT:  # 在等再生成的确认框：这一帧什么都不点（也不走下面的通用按钮）
                rt.sleep(0.5)
                return None
            t["settled"] = True
            rt.device.tap(*xy)  # 刷回忆：回忆不是目标就再生成一次（确认框有钻石 / 不是免费一律取消）
            rt.sleep(1.0)
            return None
        if _regen_dialog(rt, f, texts, t):
            return None
        if photo_pick.is_saving(texts):
            photo_progress("结算：正在保存回忆照片")
            rt.sleep(0.5)  # N163：照片在保存（转圈），等转完；通信エラー 盖上来由中断层点リトライ
            return None
        if photo_pick.should_wait(texts):
            photo_progress("结算：等待你选择回忆照片")
            t["settled"] = True  # 人在游戏里点过结算画面（选照片），回首页要记刷回忆结果
            # HIRO_PHOTO_PICK=stop：停下等人自己选照片（用户 11-21），「決定」也由人点（12-21）
            t["rewait"], t["photo_end"] = 0, time.monotonic() + photo_pick.cap_s()  # 重新等人也共用这个上限
            wait_photo(f)
            return None
        if rt.clock() < t.get("hands_off", 0.0):
            if not photo_pick.is_after(texts):  # 可能还开着大图：下面的 ✕ / 「決定」不能替人点
                last, t["hands_img"] = t.get("hands_img"), f.img
                if photo_pick._moved(last, f.img) and t["rewait"] < REWAIT_MAX and time.monotonic() < t["photo_end"]:
                    t["rewait"] += 1
                    wait_photo(f)
                    return None
                rt.device.tap(*BLANK_TAP)
                rt.sleep(2.0)
                return None
            t["hands_off"] = 0.0
        if photo_pick.is_photo_confirm(texts):
            # 先判确认框：它弹出来后上面还露着选照片页的标题，先判选照片页会一直点 (360,1157)（键间空隙，N118 11-30 Windows）
            t["settled"] = True
            logger.info("结算：回忆照片保存确认框，点「決定」")
            photo_progress("结算：确认保存回忆照片")
            ok = first(f, ("決定",))
            rt.device.tap(*(ok.rect.center if ok is not None else (500, 1157)))
            return None
        if photo_pick.is_photo_page(texts):
            t["settled"] = True
            logger.info("结算：选回忆照片页，用选中的那张点「次へ」")  # N50：这两个分支原来不写日志，卡住时看不出点没点
            photo_progress("结算：选择回忆照片")
            nxt = first(f, ("次へ",))
            rt.device.tap(*(nxt.rect.center if nxt is not None else (360, 1157)))  # 选回忆照片：默认第一张
            return None
        if last_progress:
            report_progress("结算收尾回首页")
            last_progress = ""
        if go_home:
            # 编成页 / 偶像一览 / 设置这类菜单页：左下工具栏的 ⌂ 是 Common.ButtonToolbarHome（Mac 的メモリー編成页 0.87，
            # Common.ButtonHome 只有 0.36）。原来只认 ButtonHome，认不到就一直点 (12,12)，180 秒超时停机（协调 11-14）
            if (m := nav.home_button(f)) is not None:
                nav.tap_match(rt, m)
                return None
            if (b := nav.tower_back(f)) is not None:
                rt.device.tap(*b.rect.center)  # 偶像之路结果页 / 不合格名次页：回层选择页，下一拍点那里的首页
                return None
        t["settled"] = True  # 往下都是结算画面的点法（结算按钮、奖励、空白）；上面 go_home 那几支只是导航
        for name in ("InProduce.End.ButtonGenerate", "Produce.SaveMemoPic.ButtonConfirm", "Common.ButtonIconClose",
                     "InProduce.ButtonNextNoIcon", "Common.ButtonNext"):  # fmt: skip
            if name == "Produce.SaveMemoPic.ButtonConfirm" and (t.get("guard") or farm.is_detail_page(texts)):
                continue  # 这几页自己没有「決定」：命中的是盖着的框（字还没读到的再生成确认框）
            if (m := nav.find(f, name)) is not None:
                nav.tap_match(rt, m)
                return None
        if (hit := first(f, rr.END_BUTTON_TEXTS, min_y=700)) is not None:
            rt.device.tap(*hit.rect.center)
        elif (tap := rr.reward_tap(f.texts)) is not None:
            rt.device.tap(*tap)
        else:
            rt.device.tap(*BLANK_TAP)
        return None

    return rt.drive(step, timeout, "结算收尾回首页")


# ---------------------------------------------------------------- 页面处理器（平台模块挂进 handlers 注册表）
def on_produce_end(rt, f, hit) -> Outcome:
    """PRODUCE_END：点完结算回首页，这一局结束。"""
    finish_produce_end(rt)
    return END


def on_allowance(rt, f, hit) -> Outcome:
    """ALLOWANCE（活動支給）：有宝箱锁先点开，再点空白推进（同 KAA AllowanceContext.claim）；之后的选饮料 / 选卡由各自的处理器决策。"""
    if (m := nav.find(f, "InProduce.LootboxSliverLock")) is not None:
        nav.tap_match(rt, m)
        rt.sleep(1.0)
    rt.device.tap(*BLANK_TAP)
    return DONE
