# 部分逻辑基于 KAA（kotones-auto-assistant，GPL-3.0）
"""「特別指導」（技能卡定制）执行。KAA 的 ProduceAction 里没有这一项，选行动页识别给的是 options 里 option="special_guidance"
的中心（第三局 r10 第 19 天：(442, 1009)，与「相談」并排）。

画面按 q10 第 19 天实机全分辨率帧（reports/live/special-guidance/q10-*.png；tests/fixtures/special_guidance/）：
- 选卡页：4 列卡格（未滚动时 x 120/280/440/600、首行 y≈693、行距约 160，可滚动；位置优先用识别 cards[].center），
  底部「カスタマイズ可能スキルカード あと N枚」、「カスタマイズ」(360,1083)、「終了」(653,1083)。
- 选卡 →「カスタマイズ」→ 定制菜单页：上半是卡详情（定制前 / 后），中间「カスタマイズメニュー」下 3 个横排色块
  （x 143 / 364 / 578，名字 y≈837，价格 y≈884，上方「あと N回」，做满显示「カスタマイズ上限」），底部「一覧に戻る」(213,1083)、
  「合計あと N回」+「実行する」(497,1083)、右侧「終了」(653,977)。
- 色块 →「実行する」→ 弹「カスタマイズ実行確認」就点「実行する」(500,1160)，也有不弹、直接定制的 →「〜をカスタマイズしました」点一下 → 回到菜单
  （同一项可以连续做多级，例如 紙吹雪 元気 110→130→170%）。
- 退出：「終了」；还有可定制次数时弹「特別指導終了確認」→「終了する」(500,1160)。
所有等待按时间封顶，每步存 calib 帧。
"""

import logging
import re
from collections.abc import Callable

from hiro.contracts import Action, ActionKind, ExecutionResult
from hiro.devices.active import clock as _clock
from hiro.devices.active import device
from hiro.devices.active import sleep as _sleep
from hiro.produce.ops import Run, button_sv, find_text, orange_lit

import numpy as np

logger = logging.getLogger(__name__)

PAGE = "SPECIAL_GUIDANCE"
OPTION_CENTER = (442, 1009)  # r10 第 19 天识别值；有 page_fields.options 时以识别为准
TITLE = ("特別指導",)
SELECTED_HINT = ("カスタマイズできます", "スキルカードをカスタマイズ")  # 选中「特別指導」后浮出的说明（等第二下确认）
GRID_X0, GRID_Y0, GRID_STEP, GRID_COLS, GRID_ROWS = 140, 458, 147, 4, 3
SG_COLS, SG_ROW0, SG_PITCH = (119, 279, 438, 599), 707, 160  # 选卡页卡格（刚进来未滚动；识别 352f383 实测中心）
CUSTOMIZE_TAP, BACK_TAP, EXEC_TAP = (360, 1083), (213, 1083), (497, 1083)
CUSTOMIZE_BTN_ROI, EXEC_BTN_ROI = (260, 1058, 200, 50), (420, 1058, 170, 50)  # 橙色按钮亮 = 可点
EXEC_CONFIRM_TAP, END_CONFIRM_TAP = (500, 1160), (500, 1160)
MENU_COLS, MENU_BLOCK_Y = (143, 364, 578), 845
TOAST_TAP = (360, 1000)  # 「〜をカスタマイズしました」提示
BOTTOM_RIGHT = (360, 1110, 720, 1220)  # 弹窗底部右侧按钮

ENTER_TIMEOUT = 5.0
STEP_TIMEOUT = 3.0
DONE_TIMEOUT = 8.0


def grid_center(index: int) -> tuple[int, int] | None:
    row, col = divmod(index, GRID_COLS)
    if index < 0 or row >= GRID_ROWS:
        return None
    return GRID_X0 + GRID_STEP * col, GRID_Y0 + GRID_STEP * row


def option_center(page_fields: dict | None) -> tuple[int, int]:
    for o in (page_fields or {}).get("options") or []:
        if o.get("option") == "special_guidance" and o.get("center"):
            return tuple(o["center"])
    return OPTION_CENTER


def _runner(action, shoot, click, clock, sleep, ocr, calib) -> Run:
    return Run(
        action,
        PAGE,
        shoot or device.screenshot,
        click or device.click,
        clock,
        sleep,
        label="特別指導",
        ocr=ocr,
        calib=calib,
    )


def enter(
    page_fields: dict | None = None,
    *,
    shoot: Callable[[], np.ndarray] | None = None,
    click: Callable[[int, int], None] | None = None,
    clock: Callable[[], float] = _clock,
    sleep: Callable[[float], None] = _sleep,
    ocr=None,
    calib: bool = True,
) -> ExecutionResult:
    """选行动页进入特別指導：点一次选中、再点一次确认（与 KAA 选行动相同），直到按钮下方的「特別指導」标签消失。
    （「行動を選択してください」字太淡，OCR 常丢字，不用它判断。）"""
    act = Action(ActionKind.PRODUCE_NEXT, {"step_type": "SpecialGuidance", "option": "special_guidance"})
    r = _runner(act, shoot, click, clock, sleep, ocr, calib)
    r.page = "ACTION_SELECT"
    pos = option_center(page_fields)
    label = (pos[0] - 100, pos[1] + 20, pos[0] + 100, pos[1] + 110)  # 按钮下方的「特別指導」标签（r10：(440, 1080)）
    img = r.shoot()
    r.snap(img, "action-select")
    for _attempt in range(2):
        r.tap(pos)
        ok, img = r.until(lambda im: find_text(r.ocr(im), TITLE, region=label) is None, ENTER_TIMEOUT / 2)
        if ok:
            break
    if not ok:
        # DMM dmm2 选拔第 19 天：两下里丢了一下，画面停在「特別指導」已选中、等确认（上方浮出「…カスタマイズできます」说明），
        # 判「没进去」后改休息，之后被别的点击确认进了定制页、空等 183s 停机。看得到选中说明就再点一下确认；看不到（第二下多半
        # 已经确认、只是切换慢）就不点，多等一个 ENTER_TIMEOUT
        if find_text(r.ocr(img), SELECTED_HINT) is not None:
            r.snap(img, "selected-not-confirmed")
            r.tap(pos)
        ok, img = r.until(lambda im: find_text(r.ocr(im), TITLE, region=label) is None, ENTER_TIMEOUT)
    r.snap(img, "entered")
    if not ok:
        return r.result(False, f"点「特別指導」{len(r.taps)} 次后仍在选行动页")
    logger.info("已进入特別指導（%.1fs）", r.clock() - r.t0)
    return r.result(True, page_after=PAGE)


def sg_grid_center(index: int) -> tuple[int, int]:
    """选卡页第 index 张（未滚动时的位置；识别 cards 带 center 时优先用它）。"""
    row, col = divmod(index, len(SG_COLS))
    return SG_COLS[col], SG_ROW0 + SG_PITCH * row


def on_grid(boxes) -> bool:
    return (
        find_text(boxes, ("カスタマイズ可能スキルカード",)) is not None
        or find_text(boxes, ("カスタマイズするスキルカード",)) is not None
    )


def on_menu(boxes) -> bool:
    return find_text(boxes, ("カスタマイズメニュー",)) is not None and find_text(boxes, ("一覧に戻る",)) is not None


TOAST = (
    "カスタマイズしまし",
    "をカスタマイズ",
    "しました",
)  # OCR 断行不定：q12「…カスタマイズしまし / た」，q13「…をカスタマイズ / しました」
TOAST_REGION = (0, 920, 720, 1130)  # 提示框所在的屏幕下部（菜单色块在 y≈845，「カスタマイズ上限」不含这些词）


def has_toast(boxes) -> bool:
    return find_text(boxes, TOAST, region=TOAST_REGION) is not None


def executed(boxes, words=("しまし",)) -> bool:
    """定制已经做成：读到「〜をカスタマイズしました」，且没有确认框。缺省只认「しまし」：确认框正文也可能带「をカスタマイズ」，
    框还在滑入、标题按钮没读到时会混；持续 LOOSE_TOAST_S 或点过确认之后可以放宽到 TOAST。
    「実行する」只看底部弹窗的按钮位置：菜单页自己也有一个（y≈1083），出提示时可能还读得到。"""
    return (
        find_text(boxes, words, region=TOAST_REGION) is not None
        and find_text(boxes, ("実行確認",)) is None
        and find_text(boxes, ("実行する",), region=BOTTOM_RIGHT) is None
    )


def on_page(boxes) -> bool:
    """还在特別指導的定制页（选卡页 / 菜单页 / 菜单页叠着「〜をカスタマイズしました」提示，提示会挡住「一覧に戻る」）。"""
    return (
        on_grid(boxes) or on_menu(boxes) or has_toast(boxes) or find_text(boxes, ("カスタマイズメニュー",)) is not None
    )


def _to_grid(r: Run, tries: int = 6) -> bool:
    """回到选卡页：有提示先点掉，在菜单页点「一覧に戻る」，每次点完等画面变化。q12 第 19 天：提示比「回到菜单」判定晚出现，
    「一覧に戻る」被吞，提示一直挂着，之后每次定制都报「不在选卡页」空转。"""
    for _ in range(tries):
        img = r.shoot()
        boxes = r.ocr(img)
        if on_grid(boxes) and not has_toast(boxes):
            return True
        if has_toast(boxes):
            r.snap(img, "toast")
            r.tap(TOAST_TAP)
        elif on_page(boxes):
            r.tap(BACK_TAP)
        else:
            r.snap(img, "to-grid-lost")
            return False
        r.sleep(1.2)
    return False


def menu_items(boxes) -> list[dict]:
    """定制菜单页的色块（从左到右）：[{item_index, name, price, left, maxed, center}]。读不到的项为 None。"""
    out = []
    for i, x in enumerate(MENU_COLS):
        col = [(t.replace(" ", ""), (b[1] + b[3]) // 2) for t, _, b in boxes if abs((b[0] + b[2]) // 2 - x) <= 95]
        name = next((t for t, y in col if 815 <= y <= 860 and not t.isdigit() and t not in ("+", "P")), None)
        price = next((int(t) for t, y in col if 870 <= y <= 900 and t.isdigit()), None)
        left = next((int(m.group(1)) for t, y in col if 785 <= y <= 812 and (m := re.search(r"あと(\d+)回", t))), None)
        maxed = any("上限" in t for t, y in col if 895 <= y <= 920)
        out.append(
            {"item_index": i, "name": name, "price": price, "left": left, "maxed": maxed, "center": [x, MENU_BLOCK_Y]}
        )
    return out


# 支援事件效果的说明框：「サポートイベント効果 / 効果による影響がないため、イベント効果は発揮されませんでした。」只有「OK」。
# 11-19 Windows MuMu 选拔第 2 场后的特別指導：点「カスタマイズ」后弹出来盖住页面，进不了菜单、也找不到「終了」，停机。
INFO_POPUP_TEXT = ("発揮されま", "サポートイベント効果")
INFO_POPUP_OK = ("OK", "0K", "ОK")
INFO_POPUP_OK_REGION = (180, 1100, 540, 1220)


def dismiss_info_popup(r: Run, boxes) -> bool:
    """画面上是只有「OK」的支援事件效果说明框就点 OK（没有选项，不改变任何结果）。返回是否点了。"""
    if find_text(boxes, INFO_POPUP_TEXT) is None:
        return False
    ok = find_text(boxes, INFO_POPUP_OK, region=INFO_POPUP_OK_REGION, exact=True)
    if ok is None:
        return False
    logger.info("特別指導：关掉支援事件效果说明框（OK）")
    r.tap(ok)
    return True


def _wait(r: Run, check, timeout=STEP_TIMEOUT):
    """轮询 OCR 直到 check(boxes, img) 为真；途中弹出支援事件效果说明框就点 OK 继续等。返回 (结果, 最后一帧, boxes)。"""
    got = {}

    def ok(im):
        got["b"] = r.ocr(im)
        if dismiss_info_popup(r, got["b"]):
            return False
        return check(got["b"], im)

    res, img = r.until(ok, timeout)
    return res, img, got.get("b", [])


_DASHES = str.maketrans({"一": "ー", "－": "ー", "-": "ー", "―": "ー", "ｰ": "ー"})


MENU_NAME_REGION = (150, 150, 720, 520)  # 菜单页上方选中卡的卡名
MENU_NAME_WAIT_S = 2.0  # 菜单页刚出来卡名可能还没画出来：读不到就再等这么久、至少再看 MENU_NAME_CHECKS 帧
MENU_NAME_CHECKS = 3


def _menu_name_ok(r: Run, img, boxes, name: str) -> bool:
    """菜单页上方的卡名是不是 name（「+」不比）。N255（12-06 Windows 第 35 张）：一览页两种 OCR 都读对「願いの力+」，
    进菜单页只核对一次就判「不是」退回一览——多半是卡名还没画出来。读不到就再看几帧；最后还不对就把菜单页这帧存下来再判失败。"""
    want = name.rstrip("+")
    if _name_in(boxes, want, MENU_NAME_REGION):
        return True
    got: dict = {}

    def check(im):
        got["img"], got["b"] = im, r.ocr(im)
        return _name_in(got["b"], want, MENU_NAME_REGION)

    ok, _ = r.until(check, MENU_NAME_WAIT_S, min_checks=MENU_NAME_CHECKS)
    if ok:
        logger.info("特別指導：菜单页卡名「%s」第一次没读到，再看几帧后对上了", want)
        return True
    last_img, last_b = got.get("img", img), got.get("b", boxes)
    read = [t for t, _, (x1, y1, x2, y2) in last_b
            if MENU_NAME_REGION[0] <= (x1 + x2) // 2 <= MENU_NAME_REGION[2]
            and MENU_NAME_REGION[1] <= (y1 + y2) // 2 <= MENU_NAME_REGION[3]]  # fmt: skip
    logger.warning("特別指導：菜单页卡名对不上「%s」，读到 %s", want, read[:6])
    r.keep(last_img, "menu-name-mismatch")
    return False


def _name_in(boxes, name: str, region) -> bool:
    """卡名在不在区域里：长音符号统一、全角半角统一（NFKC）后再比。RapidOCR 常把「ー」读成「一」（DMM dmm2 第 19 天「えいえいおー+」
    对不上，退回一览）；N241（12-06 Windows 第 26 张）：主数据卡名「届いて！」是全角「！」，SIMD / RapidOCR 都读成半角「届いて!+」，
    两次定制都在菜单页核对失败退回一览。"""
    import unicodedata

    def norm(s: str) -> str:
        return unicodedata.normalize("NFKC", s).replace(" ", "").translate(_DASHES)

    want = norm(name)
    for text, _, (x1, y1, x2, y2) in boxes:
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        if region[0] <= cx <= region[2] and region[1] <= cy <= region[3] and want in norm(text):
            return True
    return False


LEAVE_RETAP_S = 1.5  # 点了「終了」这么久还在定制页、按钮还在：重新找位置再点（最多 LEAVE_RETAPS 次）
LEAVE_RETAPS = 3
LEAVE_FIND_S = (
    5.0  # 找不到「終了」时等它滑进来的上限（N178，12-03 Windows：刚进选卡页底部两个键还没出来，读一次就判失败停机）
)


def _leave(r: Run) -> bool:
    """点「終了」（菜单页 (653,977) / 选卡页 (653,1083)，按 OCR 找），有「特別指導終了確認」就点「終了する」，直到离开定制页。"""
    from hiro.produce.ops import find_text as ft

    img = r.shoot()
    boxes = r.ocr(img)
    if not on_page(boxes):
        return True
    for _ in range(4):  # 提示挡住菜单页的「終了」，先点掉
        if not has_toast(boxes):
            break
        r.tap(TOAST_TAP)
        r.sleep(1.2)
        img = r.shoot()
        boxes = r.ocr(img)
    end = ft(boxes, ("終了",), region=(560, 940, 720, 1120))
    deadline = r.clock() + LEAVE_FIND_S
    while end is None and r.clock() < deadline:  # 按钮还在滑进来：等一会儿再读
        r.sleep(0.5)
        img = r.shoot()
        boxes = r.ocr(img)
        if not on_page(boxes):
            return True
        end = ft(boxes, ("終了",), region=(560, 940, 720, 1120))
    if end is None:
        r.snap(img, "leave-no-button")
        return False
    r.tap(end)
    last = [r.clock()]
    retaps = [0]

    def gone(bx, im):
        if (c := ft(bx, ("終了する",), region=BOTTOM_RIGHT)) is not None and r.clock() - last[0] >= 0.8:
            r.snap(im, "leave-confirm")
            r.tap(c)
            last[0] = r.clock()
            return False
        if has_toast(bx) and r.clock() - last[0] >= 1.0:
            r.tap(TOAST_TAP)
            last[0] = r.clock()
            return False
        if (  # noqa: SIM102
            on_page(bx)
            and ft(bx, ("終了確認",)) is None
            and r.clock() - last[0] >= LEAVE_RETAP_S
            and retaps[0] < LEAVE_RETAPS
        ):
            # 点的时候画面还在切（菜单页「一覧に戻る」后立刻找「終了」，拿到的是菜单页位置 (653,977)，切回一览后那里是卡格，
            # DMM dmm2 点成了选中一张卡）：按当前画面重新找「終了」再点
            if (e := ft(bx, ("終了",), region=(560, 940, 720, 1120))) is not None:
                r.tap(e)
                last[0] = r.clock()
                retaps[0] += 1
                return False
        return not on_page(bx) and ft(bx, ("終了確認",)) is None

    ok, img, _ = _wait(r, gone, DONE_TIMEOUT)
    r.snap(img, "leave")
    return ok


def leave(
    *,
    shoot: Callable[[], np.ndarray] | None = None,
    click: Callable[[int, int], None] | None = None,
    clock: Callable[[], float] = _clock,
    sleep: Callable[[float], None] = _sleep,
    ocr=None,
    calib: bool = True,
) -> ExecutionResult:
    """离开特別指導（不定制或定制完）。"""
    r = _runner(Action(ActionKind.SHOP_END), shoot, click, clock, sleep, ocr, calib)
    ok = _leave(r)
    return r.result(
        ok, None if ok else "没能离开特別指導（没找到「終了」或点了没反应）", page_after=None if ok else PAGE
    )


MENU_HEADER_Y = 771  # 菜单页「カスタマイズメニュー」标题的 y（12-24 实机帧），定制项的位置按它算


def selected_item(img) -> int | None:
    """菜单页上选中的是第几个定制项（四角橙色角框）；都没选中给 None。"""
    from hiro.vision import customize as vc

    import cv2

    orange = vc._orange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV))
    px = [vc._corner_px(orange, x1 + 8, MENU_HEADER_Y + 22, x2 - 8, MENU_HEADER_Y + 140) for x1, x2 in vc.MENU_COLS]
    best = max(range(len(px)), key=lambda i: px[i])
    return best if px[best] >= 400 else None


CONFIRM_TAPS = 2  # 「実行する」最多点几次（第一下没落上、框还在就再点）
CONFIRM_GONE_S = 3.0  # 点完等确认框消失 / 出提示的时间，过了框还在（按钮也还读得到）才再点
# 点「実行する」后等确认框出现 / 停稳的时间。第 2 级起上一级扣 P 的数字动画还在播，框要 3 s 多才弹出（12-13 Windows 第 88 张
# job 20261213-210643-af5c：等 STEP_TIMEOUT 3 s 没看到就判没出框退出，框弹出后没人点 → 180 s 停机）
CONFIRM_APPEAR_S = 8.0
# 只读到「〜をカスタマイズ」（漏了「しました」）时，连着这么久都没有确认框就算提示（确认框滑入到停稳约 1 s）
LOOSE_TOAST_S = 2.0


def _exec_confirm(r: Run, level: int) -> bool:
    """「カスタマイズ実行確認」：等框停稳（标题 + 底部右侧「実行する」都读到）再点「実行する」；点完框还在就再点（最多 CONFIRM_TAPS 次）。
    N186（12-03 Windows）：框还在滑入时就读到标题，按钮还没进底部区域，原来用兜底坐标点在框体上，框停稳后没人点 → 180s 停机。
    一直只读到标题（按钮 OCR 漏读）时沿用兜底坐标。
    也有不弹确认框、直接定制的（12-08 起本机 14 次都是；原因没查清，12-13 另有一局弹过）：看到完成提示就返回 True，不点。
    CONFIRM_APPEAR_S 内两样都没出现返回 False（不点）。"""

    loose_since: list[float | None] = [None]

    def settled(b, im):
        if not executed(b, TOAST):
            loose_since[0] = None
        elif loose_since[0] is None:
            loose_since[0] = r.clock()
        held = loose_since[0] is not None and r.clock() - loose_since[0] >= LOOSE_TOAST_S
        confirm = (
            find_text(b, ("実行確認",)) is not None and find_text(b, ("実行する",), region=BOTTOM_RIGHT) is not None
        )
        return confirm or executed(b) or held

    ok, img, b = _wait(r, settled, CONFIRM_APPEAR_S)
    r.snap(img, f"exec-confirm-{level}")
    if executed(b, TOAST):  # 有确认框时 executed 一定是 False
        if not executed(b):
            x1, y1, x2, y2 = TOAST_REGION
            read = [t for t, _, q in b if x1 <= (q[0] + q[2]) // 2 <= x2 and y1 <= (q[1] + q[3]) // 2 <= y2]
            logger.info("特別指導：提示没读到「しました」，持续出现按已定制处理，读到 %s", read[:6])
            r.keep(img, f"toast-loose-{level}")
        logger.info("特別指導：没弹确认框，已直接定制")
        return True
    if not ok and find_text(b, ("実行確認",)) is None:
        return False
    for n in range(CONFIRM_TAPS):
        btn = find_text(b, ("実行する",), region=BOTTOM_RIGHT)
        if n and btn is None:
            # 补点只在「実行する」按钮还读得到时做：只剩标题时可能是第一下已被接受、框正在关，再点有定制两次的风险（CodeRabbit #335）
            logger.warning("特別指導：确认框还在但读不到「実行する」，不补点，交给后面的步骤判断")
            break
        r.tap(btn or EXEC_CONFIRM_TAP)
        gone, img, b = _wait(
            r,  # 标题可能漏读：底部「実行する」也没了才算框关了
            lambda b, im: (
                find_text(b, ("実行確認",)) is None and find_text(b, ("実行する",), region=BOTTOM_RIGHT) is None
            ),
            CONFIRM_GONE_S,
        )
        if gone:
            return True
        r.snap(img, f"exec-confirm-still-{level}-{n}")
        logger.warning("特別指導：点「実行する」后 %.0fs 确认框还在（第 %d 下）", CONFIRM_GONE_S, n + 1)
    return True  # 后面等提示 / 回菜单的步骤会再判成没做成


def customize(
    card_index: int,
    item_index: int,
    *,
    levels: int = 1,
    items: list[dict] | None = None,
    cards: list[dict] | None = None,
    card_name: str | None = None,
    shoot: Callable[[], np.ndarray] | None = None,
    click: Callable[[int, int], None] | None = None,
    clock: Callable[[], float] = _clock,
    sleep: Callable[[float], None] = _sleep,
    ocr=None,
    calib: bool = True,
) -> ExecutionResult:
    """特別指導：选第 card_index 张 →「カスタマイズ」→ 第 item_index 个色块（从左到右）做 levels 级 →「一覧に戻る」。

    items：同一张卡要做几项时给 [{item_index, levels}]，按顺序在同一个菜单里做完再退出（退回一览后不一定还能再进），
      这时 item_index / levels 不用。某一项做满了 / 点不亮就接着做下一项；换一项时先核对选中的是它再点「実行する」。

    cards：识别 SPECIAL_GUIDANCE 的 cards[{index, card_id, name, center, ...}]：带 center 就点它，否则按未滚动的网格位置。
    card_name：给了（或 cards 里有 name）就核对菜单页上的卡名。某级之前色块已「カスタマイズ上限」/ 没次数就停在已做的级数。
    ok=True 表示 levels 级全做完；部分完成时 ok=False，error 写做了几级。结束时回到选卡页（可继续下一张或 leave）。
    点过卡之后，结果的 action.args["customize"] 带 done（实际做成几级，记账用）和 on_grid（是否在选卡页，没做成也能接着做别的卡）；
    done_items = [[item_index, 做成几级]]，maxed = 画面上已做满的项，spent = 做成的几级在菜单上的价格合计（有一级没读到就是 None），
    uncertain = [item_index, 价格]：点过「実行する」但没看到结果的那一级（可能已经生效，不能直接重做；没有就是 None）。
    """
    steps = [(int(it["item_index"]), int(it.get("levels") or 1)) for it in items or []] or [(item_index, levels)]
    item_index, levels = steps[0][0], sum(n for _, n in steps)
    act = Action(
        ActionKind.CONTINUE, {"customize": {"card_index": card_index, "item_index": item_index, "levels": levels}}
    )
    r = _runner(act, shoot, click, clock, sleep, ocr, calib)
    img = r.shoot()
    boxes = r.ocr(img)
    r.snap(img, "grid")
    if dismiss_info_popup(r, boxes):
        r.sleep(1.0)
        img = r.shoot()
        boxes = r.ocr(img)
    if not on_grid(boxes) or has_toast(boxes):
        if not on_page(boxes):
            return r.result(False, "不在特別指導选卡页", page_after=None)
        if not _to_grid(r):
            return r.result(False, "不在特別指導选卡页（菜单页 / 提示退不回一览）", page_after=PAGE)
        img = r.shoot()
        boxes = r.ocr(img)
    entry = next((c for c in cards or [] if c.get("index") == card_index), None)
    pos = tuple(entry["center"]) if entry and entry.get("center") else sg_grid_center(card_index)
    name = card_name or (entry or {}).get("name")

    def not_started(error: str) -> ExecutionResult:
        act.args["customize"].update(done=0, done_items=[], maxed=[], on_grid=_to_grid(r))
        return r.result(False, error)

    base_val = button_sv(img, CUSTOMIZE_BTN_ROI)[1]
    r.tap(pos)
    ok, img = r.until(lambda im: orange_lit(im, CUSTOMIZE_BTN_ROI, base_val), STEP_TIMEOUT)
    r.snap(img, "card-picked")
    if not ok:
        return not_started(f"点第 {card_index} 张卡 {pos} 后「カスタマイズ」没亮（卡已定制满 / 没点中）")
    r.tap(CUSTOMIZE_TAP)
    ok, img, boxes = _wait(r, lambda b, im: on_menu(b))
    r.snap(img, "menu")
    if not ok:
        return not_started("点「カスタマイズ」后没进定制菜单")
    if name and not _menu_name_ok(r, img, boxes, name):
        return not_started(f"菜单页的卡不是「{name}」，退回一览")
    done, tapped = 0, None  # tapped：上一次点的是第几项（它可能还选中着）
    done_items: dict[int, int] = {}
    prices: list[int | None] = []
    uncertain: list | None = None
    maxed: list[int] = []
    skip: set[int] = set()
    for level, item_index in enumerate(i for i, n in steps for _ in range(n)):
        if item_index in skip:
            continue
        menu = menu_items(boxes)
        if not 0 <= item_index < len(menu):
            skip.add(item_index)
            continue
        it = menu[item_index]
        if it["maxed"] or it["left"] == 0:
            logger.info(
                "特別指導：第 %d 项「%s」已做满（做了 %d 级）", item_index, it["name"], done_items.get(item_index, 0)
            )
            maxed.append(item_index)
            skip.add(item_index)
            continue
        # 换了一项：上一项可能还选中、「実行する」还亮着，没点中就按会给上一项再花一次 P，所以要看到选中的是这一项
        switched = tapped is not None and tapped != item_index

        def ready(im, want=item_index, check=switched):
            return orange_lit(im, EXEC_BTN_ROI) and (not check or selected_item(im) == want)

        for _ in range(2 if switched else 1):
            r.tap(it["center"])
            tapped = item_index
            ok, img = r.until(ready, STEP_TIMEOUT)
            if ok:
                break
        r.snap(img, f"item-{level}")
        if not ok:
            logger.warning("特別指導：第 %d 项「%s」点了没选中 / 「実行する」没亮，跳过", item_index, it["name"])
            skip.add(item_index)
            continue
        r.tap(EXEC_TAP)
        uncertain = [item_index, it["price"]]
        if not _exec_confirm(r, level):
            break
        # 先等提示真的出现（q12：确认框关掉后有一段菜单帧，提示还没出来就判「回到菜单」，之后的「一覧に戻る」被吞）
        toast, img, _ = _wait(r, lambda b, im: executed(b, TOAST), DONE_TIMEOUT)
        r.snap(img, f"after-{level}")
        if toast:  # 出了提示就已经生效：之后弹获得演出、回不到菜单也要算上
            done += 1
        else:
            logger.warning("特別指導：实行后 %.0fs 没看到「カスタマイズしました」", DONE_TIMEOUT)
        last = [r.clock() - 1.0]
        got = {}

        def dismiss(im):  # 「〜をカスタマイズしました」还在就每秒点一下
            if r.clock() - last[0] >= 1.0 and has_toast(r.ocr(im)):  # noqa: B023
                r.tap(TOAST_TAP)
                last[0] = r.clock()  # noqa: B023

        def menu_back(im):
            got["b"] = r.ocr(im)  # noqa: B023
            return on_menu(got["b"]) and not has_toast(got["b"])  # noqa: B023

        ok, img = r.until(menu_back, DONE_TIMEOUT, tick=dismiss)
        boxes = got.get("b", [])
        if not ok and not toast:
            break
        if not toast:  # 提示没看到，但正常回到了菜单
            done += 1
        done_items[item_index] = done_items.get(item_index, 0) + 1
        prices.append(it["price"])
        uncertain = None
        if not ok:
            break
        logger.info(
            "特別指導：「%s」第 %d 项「%s」第 %d 级", name or card_index, item_index, it["name"], done_items[item_index]
        )
    back = _to_grid(r)
    known = [x for x in prices if x is not None]
    act.args["customize"].update(
        done=done,
        done_items=[list(x) for x in done_items.items()],
        maxed=maxed,
        on_grid=back,
        spent=sum(known) if len(known) == len(prices) else None,
        uncertain=uncertain,
    )
    r.snap(r.shoot(), "back-to-grid" if back else "not-back")
    if done < levels:
        return r.result(False, f"定制只做了 {done}/{levels} 级" + ("" if back else "；没回到一览"), page_after=PAGE)
    return r.result(True, page_after=PAGE)
