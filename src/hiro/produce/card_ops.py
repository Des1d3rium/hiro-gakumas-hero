"""授業换卡（两阶段）、删卡 / 强化页（全屏选卡）、P 道具背包三选一的执行器（原在 hiro.loop.kaa_patches，去 KAA 第 5/6 步搬出来）。

设备、睡眠走 hiro.devices.active（KAA 主循环下就是 kotonebot，新主循环下是 runtime 的带拦截设备）。
kaa_patches.apply 仍把 change_stage1 / change_stage2 / pitem_commit 挂到 KAA 的上下文上（旧主循环用）。
部分逻辑改写自 KAA（kotones-auto-assistant，GPL-3.0）的同名流程。
"""

import logging
import time
from collections.abc import Callable
from functools import partial

from hiro import imgio
from hiro.devices.active import device
from hiro.devices.active import sleep as _sleep
from hiro.vision.ocr import screen_texts  # noqa: F401

logger = logging.getLogger(__name__)

# 授業换卡
CHANGE_LETTERS_BOX = (40, 860, 640, 160)  # (x, y, w, h)； 候选卡行的角标带；KAA 参考图上下平移 ±30px 都能找到 3 张
CHANGE_STAGE_TIMEOUT = 15.0  # 单个阶段最多等多久（含入场动画）
CHANGE_POLL = 0.5
CHANGE_LETTER_THRESHOLD = 0.65  # 与 KAA 阶段 1 相同
CHANGE2_CARD_AREA = (66, 623, 641, 1106)  # KAA DialogCardChange2.BoxCardArea（x1, y1, x2, y2）
# 外出等事件里的换卡（11-29 Mac N.I.A おでかけ）：没有「+ ▶ 换入卡」那一排、也没有「キャンセル」，详情框在顶部（同相談删卡），
# 卡格从 y≈398 起。用上面的区域只读到第 3 行以后，第一行要换的「可愛い仕草」读不到 → 点空白当取消 → 同一决策连转 3 次停机。
CHANGE2_EVENT_CARD_AREA = (66, 380, 641, 1106)
CHANGE2_EVENT_ROW_Y = 600  # 卡格第一行类别字母的 y：事件样式 498、KAA 样式 738
CHANGE2_MARK_XS = (
    132,
    279,
    425,
    572,
)  # 卡格 4 列类别字母的 x（两种样式相同）；授業样式选中卡后详情框缩略图的字母在 x 101 / 125，不算
CHANGE2_MARK_X_TOL = 8
CHANGE2_BUTTON_ROW = (
    0,
    1100,
    720,
    150,
)  # 底部按钮行（x, y, w, h）：事件样式只有居中的「チェンジ」，模板固定位置（授業样式右下）找不到
CHANGE_CANCEL_TAP = (211, 1160)  # 阶段 2 左下「キャンセル」（KAA 参考图 dialog_card_change_2.png）
CHANGE1_PITCH = 139  # 阶段 1 候选列距
# 候选整排居中，CHANGE1_MID_X 是中线上的角标 x。3 张 213 / 352 / 491（参考图实测）；4 张（多一张「イベント」）
# 左移半列 144 / 283 / 421 / 560（12-09 job 2cf0 实机帧）。原来只认 3 张的位置，第 0 列找不到，空等 187s 停机
CHANGE1_MID_X = 352
CHANGE1_MAX_CARDS = 4  # 实机见过 3 / 4 张；5 张和 3 张列位置重合，边上一个误检就会错判、按序号点错位（复审 #2）
CHANGE1_COL_TOL = 40
CHANGE1_ROW_TOL = 20  # 同一排角标的高度差上限
CHANGE1_MARK_TO_CENTER = 9  # 卡面中心（识别 candidates 的 center）在角标左上角右侧约 9px

# 删卡 / 强化页（全屏选卡）
CARD_OP_REGION = {
    "remove": (0, 380, 720, 1110),
    "enhance": (0, 690, 720, 1115),
}  # 同识别 deck.REMOVAL_GRID / ENHANCE_GRID  # 强化页上方两格详情栏里也有卡面，卡格从 y≈700 起
CARD_OP_BUTTON = {"remove": ("削除",), "enhance": ("強化",)}
CARD_OP_BUTTON_TAP = {"remove": (360, 1158), "enhance": (364, 1160)}  # 没有取消键时底部居中的唯一按钮（参考图）
CARD_OP_BUTTON_TAP_WITH_CANCEL = (520, 1161)  # 相談删卡页：左「キャンセル」右「削除」
CARD_OP_CONFIRM = {
    "remove": ("削除する", "削除", "決定", "はい", "OK"),
    "enhance": ("強化する", "強化", "決定", "はい", "OK"),
}  # 相談删卡确认框的按钮就叫「削除」
CARD_OP_DONE = {"remove": ("削除しました",), "enhance": ("強化しました",)}
CARD_OP_LABEL = {"remove": "删除", "enhance": "强化"}
CARD_OP_TIMEOUT = 5.0  # 等卡格出现 / 选中
CARD_OP_SCROLL_PX = 160  # 卡格内一次滑约 1 行多（行距 147）：露 3 行时相邻两屏重叠 2 行。
# 以前滑 294（2 行），第十六、十七局轮间强化都滑过了头，「第 2 屏和上一屏没有重叠的行」→ 拼接不可信
CARD_OP_BACK_PX = 80  # 滑过了头时往回滑的距离：约半行
CARD_OP_SWIPE_DURATION, CARD_OP_SCROLL_SETTLE, CARD_OP_MAX_SCREENS = 1.0, 0.8, 10
CARD_OP_DONE_TIMEOUT = 10.0
# 卡图延迟加载（DMM 版 2026-11-10 dmm1m 相談删 眠気：对话框刚打开 / 刚滑出来的几行卡面还是白色占位，认不出 →
# 相邻两屏对不上「没有重叠的行」、拼出 38 张；第 3 次卡图已缓存才拼对）。有格子认不出就隔一会儿重读，直到全认出或不再变好
GAP_FILL_MAX = 4  # 漏读的格子最多补这么多（一行）
CARD_ART_WAIT_S, CARD_ART_POLL, CARD_ART_STALL = 4.0, 0.4, 3
CARD_SETTLE_READS = 5  # 等列表停稳最多再读几次（回弹约 0.5–1 秒）
# 点卡后先等选中框 / 上方详情切过去再核对，且至少看 3 帧（第二十三局录像时读一次卡格数秒：5 秒里只看了点完立刻截的一帧，
# 读到的总是上一张选中的卡，连续 3 次「选中不符」停机——画面上其实已经选中了目标）
CARD_OP_PICK_SETTLE, CARD_OP_PICK_CHECKS = 0.6, 3

# H.I.F P 道具背包三选一
PITEM_CENTERS = (
    (125, 870),
    (341, 870),
    (557, 870),
)  # 720x1280；r2 实机帧按红 / 黄 / 绿内框测得（框宽 146），误差约 ±3px
PITEM_ACQUIRE_BTN = (240, 1045, 240, 70)  # 「受け取る」按钮区（x, y, w, h）
PITEM_LIT_TIMEOUT = 4.0  # 点包后等按钮变亮
PITEM_ACQUIRE_TIMEOUT = 5.0  # 点「受け取る」后等按钮消失
PITEM_TRIES = 2


def read_loaded(
    shoot,
    region,
    sleep=_sleep,
    img=None,
    *,
    clock=time.monotonic,
    timeout: float = CARD_ART_WAIT_S,
    geometry: str | None = None,
    gaps: bool = False,
) -> tuple:
    """read_card_dialog，但有格子认不出（卡图还在加载）时隔 CARD_ART_POLL 秒重截重读：全认出、连续 CARD_ART_STALL 次
    没变好（真认不出的卡）或到 timeout 就停，返回认得最全的那一次 (img, dialog)。geometry 同 read_card_dialog。
    gaps=True：排列上看得出漏了格（deck.grid_gaps：点击光圈盖住类别字母等）也照样等、重读，最后还缺的补成「认不出」的占位
    （缺得比一行还多就不补：多半是被弹窗盖着，不是整齐的卡格）；读全了也要再读一次、两次一样才算
    （12-24 换卡页滑动中，被切掉一半的卡认成了别的卡，看起来「全认出」）。
    只给「从牌组里选一张」的整齐卡格用。"""
    from hiro.vision.deck import fill_grid_gaps, grid_gaps, read_card_dialog

    read = partial(read_card_dialog, geometry=geometry) if geometry else read_card_dialog

    img = shoot() if img is None else img
    d = read(img, region)

    def unknown(dd):
        return sum(c.get("card_id") is None for c in dd["cards"])

    def missing(dd):
        return len(grid_gaps(dd["cards"])) if gaps else 0

    def better(new, old):
        if not gaps:
            return unknown(new) < unknown(old) or len(new["cards"]) > len(old["cards"])
        # 先比认出几张：丢了整行的帧看起来没有缺口，不能当成更好
        return (len(new["cards"]) - unknown(new), -missing(new)) > (len(old["cards"]) - unknown(old), -missing(old))

    def same(a, b):
        def key(dd):
            return [
                (c.get("row"), c["col"], c.get("card_id"), c.get("upgrade"), c.get("customized")) for c in dd["cards"]
            ]

        ya, yb = ([c["rect"][1] for c in dd["cards"] if c.get("rect")] for dd in (a, b))
        return key(a) == key(b) and all(abs(p - q) <= 3 for p, q in zip(ya, yb, strict=False))

    def agrees(a, b):
        """a 里认出的卡在 b 里都还在原位、还是同一张（b 可以多认出几张：卡图一张张加载）。"""

        def at(dd):
            return {
                (c["col"], c["rect"][1] // 8 if c.get("rect") else c.get("row")): c.get("card_id") for c in dd["cards"]
            }

        now = at(b)
        for (col, y), cid in at(a).items():
            if cid is not None and cid not in (now.get((col, y)), now.get((col, y - 1)), now.get((col, y + 1))):
                return False
        return True

    t0, stall, waited = clock(), 0, False
    if gaps and d["cards"]:
        for _ in range(CARD_SETTLE_READS):  # 先等列表停稳：连着两次一样
            sleep(CARD_ART_POLL / 2)
            im2 = shoot()
            d2 = read(im2, region)
            settled = same(d, d2)
            if settled or not better(d, d2):  # 停稳了用新的；没停稳时，新的不比旧的差才换
                img, d = im2, d2
            if settled:
                break
        else:
            logger.info("卡格连读 %d 次都不一样，先按最后一次", CARD_SETTLE_READS + 1)
    while (unknown(d) or missing(d)) and stall < CARD_ART_STALL and clock() - t0 < timeout:
        sleep(CARD_ART_POLL)
        waited = True
        im2 = shoot()
        d2 = read(im2, region)
        ok = better(d2, d)
        if ok and gaps:  # 看起来更好的一帧也要再看一次：回弹中认错的卡也会显得「认出更多」
            sleep(CARD_ART_POLL / 2)
            im3 = shoot()
            d3 = read(im3, region)
            ok, im2, d2 = agrees(d2, d3), im3, d3
        if ok:
            img, d, stall = im2, d2, 0
        else:
            stall += 1
    if waited:
        logger.info("卡格等卡图加载 %.1fs：还有 %d 格认不出%s", clock() - t0, unknown(d),
                    f"、漏了 {grid_gaps(d['cards'])}（行, 列）" if missing(d) else "")  # fmt: skip
    if 0 < missing(d) <= GAP_FILL_MAX:
        cards = fill_grid_gaps(d["cards"])
        sel = d.get("selected")
        if sel is not None:  # 选中的还是原来那一格，序号跟着补位往后挪
            at = (d["cards"][sel]["col"], d["cards"][sel].get("rect"))
            sel = next((c["index"] for c in cards if (c["col"], c.get("rect")) == at and c["card_id"]), None)
        d = {**d, "cards": cards, "selected": sel}
    return img, d


def find_card_marks(img, region, threshold: float | None = None) -> list:
    """在 img 的 region（x, y, w, h）内找技能卡角标 A / M，按行（40px 内算同一行）再按 x 排序。threshold=None 用模板缺省阈值。"""
    from hiro.vision.ui_templates import tpl

    found = [
        m
        for name in ("InProduce.A", "InProduce.M")
        for m in tpl(name).find_all(img, region=region, threshold=threshold)
    ]
    return sorted(found, key=lambda m: (m.rect.y1 // 40, m.rect.x1))


def _poll(check, timeout: float):
    """截图后调用 check(img)，直到返回真值或超时；返回最后一次结果。"""
    deadline = time.monotonic() + timeout
    while True:
        result = check(device.screenshot())
        if result or time.monotonic() >= deadline:
            return result
        _sleep(CHANGE_POLL)


def change1_mark_x(n: int) -> list[float]:
    """n 张候选居中排开时各列角标的 x。"""
    return [CHANGE1_MID_X + (i - (n - 1) / 2) * CHANGE1_PITCH for i in range(n)]


def _change1_row(marks: list) -> list:
    """候选那一排的角标（从左到右）：去掉和大多数不在同一高度的误检（实机帧：卡面图案在 y≈886 / 923 上也会匹配到角标）。"""
    if not marks:
        return []
    ys = sorted(m.rect.y1 for m in marks)
    mid = ys[len(ys) // 2]
    return sorted((m for m in marks if abs(m.rect.y1 - mid) <= CHANGE1_ROW_TOL), key=lambda m: m.rect.x1)


def _change1_cols(row: list) -> list[float] | None:
    """按这一排的角标定候选几张：对上列位置的角标最多的张数（一样多取少的）。张数奇偶不同时列位置差半列（69px > 容差），
    漏检一两个也分得清是 3 张还是 4 张；混进一个对不上的误检也不影响。一个都对不上返回 None。"""
    best: tuple[int, list[float]] | None = None
    for n in range(3, CHANGE1_MAX_CARDS + 1):
        cols = change1_mark_x(n)
        hit = sum(any(abs(m.rect.x1 - c) <= CHANGE1_COL_TOL for c in cols) for m in row)
        if hit and (best is None or hit > best[0]):
            best = (hit, cols)
    return best[1] if best else None


def _stage1_mark(marks: list, index: int, x: float | None = None):
    """阶段 1 要点的候选角标；找不到返回 None（等下一帧）。
    x（识别给的卡面中心）：点离它最近、相差不到半列的那个角标——识别多读一张时序号和列对不上，按位置不按序号。
    没有 x：第 index 列（从左到右）。角标漏检时不能直接按列表序号取（会错位），按这一排的列位置找。"""
    row = _change1_row(marks)
    if not row:
        return None
    if x is not None:
        m = min(row, key=lambda m: abs(m.rect.x1 + CHANGE1_MARK_TO_CENTER - x))
        return m if abs(m.rect.x1 + CHANGE1_MARK_TO_CENTER - x) <= CHANGE1_PITCH / 2 else None
    cols = _change1_cols(row)
    if cols is None or not 0 <= index < len(cols):
        return None
    m = min(row, key=lambda m: abs(m.rect.x1 - cols[index]))
    return m if abs(m.rect.x1 - cols[index]) <= CHANGE1_COL_TOL else None


def change_stage1(self, index: int = 0, cancel: bool = False, x: float | None = None) -> bool:
    """换卡阶段 1：点候选新卡（给了 x 按卡面中心位置找，否则第 index 张、从左到右）→ 次へ，直到出现阶段 2。返回是否到了阶段 2。

    阶段 1 没有「キャンセル」：KAA 参考图 dialog_card_change_1.png 底部只有「カード除去 / 次へ / 再抽選」（授業的セレクトチェンジ
    选定档位后就进了换卡流程）。所以 cancel=True 时照常选候选进入阶段 2，由 change_stage2(cancel=True) 在阶段 2 点「キャンセル」。
    """
    from hiro.vision.ui_templates import find_enabled, tpl

    if cancel:
        logger.info(  # 不算降级：正常流程（阶段 2 才有取消键）
            "换卡阶段 1：决策不换，但阶段 1 没有取消键——照常进入阶段 2，在阶段 2 取消"
        )
    deadline = time.monotonic() + CHANGE_STAGE_TIMEOUT
    while time.monotonic() < deadline:
        img = device.screenshot()
        if tpl("InProduce.DialogCardChange2.Title").exists(img):
            return True
        if (nxt := find_enabled("InProduce.DialogCardChange1.ButtonNext", img)) is not None:
            device.click(*nxt.center)
            logger.info("换卡阶段 1：已点「次へ」")
            _sleep(CHANGE_POLL)
            continue
        marks = find_card_marks(img, CHANGE_LETTERS_BOX, CHANGE_LETTER_THRESHOLD)
        target = _stage1_mark(marks, index, x) if marks else None
        if target is not None:
            _change_run().snap(img, "stage1")
            device.click(*target.center)
            logger.info(
                "换卡阶段 1：换入第 %d 张候选「%s」（角标 x=%d%s，找到 %d 个角标）",
                index,
                _mark_card_name(img, target),
                target.rect.x1,
                f"，按卡面中心 x={x:.0f}" if x is not None else "",
                len(marks),
            )
        elif marks:
            logger.info(
                "换卡阶段 1：第 %d 张%s的候选角标没找到（找到 %d 个，位置 %s），等下一帧",
                index,
                f"（卡面中心 x={x:.0f}）" if x is not None else "",
                len(marks),
                [m.rect.x1 for m in sorted(marks, key=lambda m: m.rect.x1)],
            )
        else:
            logger.info("换卡阶段 1：候选卡还没出现，等入场动画")
        _sleep(CHANGE_POLL)
    logger.warning("换卡阶段 1：%.0fs 内没进入阶段 2，交回主循环", CHANGE_STAGE_TIMEOUT)
    return False


PROTECTED_PROVIDER: Callable[[], set[str]] | None = (
    None  # 策略层注入的保护名单（set_protected_provider）；None = 用 knowledge 的
)


def set_protected_provider(fn: Callable[[], set[str]] | None) -> None:
    """策略层注入「不能被换掉 / 删掉的卡」名单的来源（每次换卡时调用，返回卡 ID 集合）；传 None 恢复默认（hiro.state.knowledge）。"""
    global PROTECTED_PROVIDER
    PROTECTED_PROVIDER = fn


def protected_card_ids() -> set[str]:
    """不能被换掉 / 删掉的卡：注入的名单优先；默认取 knowledge 里的必拿、末段循环、S / A 级、记忆想带的卡（不在这里写死名单）。"""
    if PROTECTED_PROVIDER is not None:
        return set(PROTECTED_PROVIDER())
    from hiro.state.knowledge import protected_card_ids as from_knowledge

    return from_knowledge()  # 决策-07：名单由 knowledge 维护（含 protect 标记的 がむしゃら 与 CORE_CARDS）


COPY_UNSURE = 1


def copy_rank(c: dict, upgrade: int | None) -> int:
    """同名卡里有多像决策要换的那张，越小越像：0 = 强化次数对得上，COPY_UNSURE = 「+」没认准，再大 = 明确不符（强化越多越大）。
    upgrade 为 None（决策没说 / 没读清）时按没强化的找：换掉强化过的更亏。"""
    up = c.get("upgrade")
    if up == (upgrade or 0):
        return 0
    return COPY_UNSURE if up is None else COPY_UNSURE + 1 + up


def pick_change_target(cards: list[dict], index: int = 0, card_id: str | None = None, protected: set[str] | None = None,
                       remove_index: int | None = None, remove_upgrade: int | None = None):  # fmt: skip
    """阶段 2 卡格里选要换掉的卡。返回 (卡, 说明)；不该换 / 认不出时卡为 None。
    同一 card_id 有多张（强化次数不同）时按决策的 remove_index（read_card_dialog 的格子序号）/ remove_upgrade 选：
    第十九局 R1 牌组里 えいえいおー +1 / 0 / 0，决策要换第三张没强化的（index 10、upgrade 0），只按 card_id 点到了 +1 那张。"""
    protected = protected_card_ids() if protected is None else protected
    if card_id:
        same = [c for c in cards if c.get("card_id") == card_id]
        if not same:
            return None, f"卡格里没找到决策要换的 {card_id}"
        same = [c for c in same if not c.get("customized")]  # 决策不换定制过的：只剩定制过的就是没找到
        if not same:
            return None, f"卡格里的 {card_id} 是定制过的，不是要换的那张"
        hit = next((c for c in same if remove_index is not None and c.get("index") == remove_index
                    and (remove_upgrade is None or c.get("upgrade") in (remove_upgrade, None))), None)  # fmt: skip
        if hit is not None:
            return hit, f"按决策 card_id + 格子 {remove_index}"
        best = min(same, key=lambda c: copy_rank(c, remove_upgrade))
        rank = copy_rank(best, remove_upgrade)
        if rank == 0:
            return best, "按决策 card_id" + ("" if remove_upgrade is None else f" + 强化 {remove_upgrade}")
        # 强化次数认不准（None：「+」位置的红色像素在阈值之间）的那张也是候选：其余几张都明确认出了别的强化次数。
        # DMM dmm1m：4 张 ゆるふわおしゃべり 实为 +1 / +1 / +1 / 0，没强化那张卡面橙色描边在「+」区域里有零星红色，
        # 原图读成 None（存下的 JPEG 读成 0）；整副扫描过、不按格子号找时，以前只认强化恰好 0 的，取消后绕回阶段 1 十几分钟
        if rank == COPY_UNSURE:
            return best, f"按决策 card_id，强化 {remove_upgrade} 没有明确认出，取强化认不准的那张"
        if remove_upgrade is None:  # 决策没说（或没读清）强化几次：取强化最低的
            return best, "按决策 card_id，取强化最低的"
        return None, f"{card_id} 有 {len(same)} 张，没有强化 {remove_upgrade} 的那张"
    known = [c for c in cards if c.get("card_id")]
    if not known:
        return None, "卡格一张都认不出"
    start = max(0, min(index, len(cards) - 1))
    for c in cards[start:] + cards[:start]:
        if c.get("card_id") and c["card_id"] not in protected and not c.get("customized"):
            return c, "跳过保护卡后的第一张" if c is not cards[start] else "默认位置"
    return None, "可见的卡全是保护卡"


def scan_dialog_deck(region: tuple[int, int, int, int], *, expected: int | None = None, shoot=None, swipe=None,
                     sleep=_sleep, max_screens: int | None = None) -> dict:  # fmt: skip
    """选卡对话框（换卡阶段 2 / 删卡 / 强化）往下滑着读整副牌组，拼完滑回顶部。
    返回 {cards（整副，index = 牌组序号 deck_index）, complete, screens, problems}；一屏放得下时 screens=1、cards 就是这一屏。
    complete=False（拼接对不上 / 张数与记账差太多）时 cards 仍是拼出来的结果，调用方不要当整副用。"""
    from hiro.vision.deck import dialog_scroll

    shoot = shoot or device.screenshot
    swipe = swipe or (lambda x1, y1, x2, y2: device.swipe(x1, y1, x2, y2, duration=CARD_OP_SWIPE_DURATION))
    img, d0 = read_loaded(shoot, region, sleep, gaps=True)
    first = d0["cards"]
    if not first or not dialog_scroll(img, region)["scrollable"]:
        return {"cards": first, "complete": bool(first), "screens": 1, "problems": [] if first else ["卡格没读到"]}

    def move(down: bool, px: int):
        _dialog_swipe(region, down, swipe, px)
        sleep(CARD_OP_SCROLL_SETTLE)

    def read():
        im, d = read_loaded(shoot, region, sleep, gaps=True)
        return im, d["cards"]

    merged, frames = scan_screens((img, first), move, read, expected=expected, max_screens=max_screens)
    for _ in range(len(frames)):  # 滑回顶部（点卡时按内容找，不依赖精确位置）
        if dialog_scroll(shoot(), region).get("at_top"):
            break
        move(False, CARD_OP_SCROLL_PX)
    cards = [{**c, "index": c["deck_index"]} for c in merged["cards"]]
    return {"cards": cards, "complete": merged["complete"], "screens": len(frames), "problems": merged["problems"]}


def _save_scan_frames(frames, problems) -> None:
    """整副拼接不可信时把每一屏存下来（Windows 第三局：MuMu 上换卡阶段 2 每局都「没有重叠的行」，要离线复现）。只观察，失败不影响流程。"""
    try:
        from hiro.produce.ops import CALIB_DIR

        import cv2  # noqa: F401

        d = CALIB_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-牌组拼接"
        d.mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(frames):
            imgio.imwrite(
                str(d / f"screen{i:02d}.png"), f
            )  # PNG：JPEG 压缩后卡图识别结果会变（实机认出的卡离线成了「?」），复现不了
        (d / "problems.txt").write_text("\n".join(map(str, problems)), encoding="utf-8")
        logger.info("牌组拼接不可信，%d 屏存到 %s", len(frames), d)
    except Exception as e:  # noqa: BLE001
        logger.warning("牌组拼接存帧失败：%s", e)


def scan_screens(
    first: tuple, move, read, *, expected: int | None = None, max_screens: int | None = None
) -> tuple[dict, list]:
    """从最上面往下一屏屏读到底，拼成整副 → (merge_dialog_screens 的结果, 每屏的截图)。最后停在最下面。

    first：已经读好的当前屏 (截图, cards)；move(down, px)：滑动并等停稳；read() -> (截图, cards)。
    - 两屏没有重叠（滑动带惯性，滑过了头）：往回滑半行再读，用新读的顶替这一屏；
    - 没有新行 = 到底，但滑动可能丢了：张数和记账对不上时再滑一次确认；
    - 拼出来还是不可信（有格子漏读、一开始不在最上面）：滑回最上面整副重扫一次。
    最上面 = 往上滑了画面不变，不看滚动条：实机首屏在最上面也会读成不在（12-24）。没有记账张数时先确认在最上面，不然后半副会当成整副。"""
    from hiro.vision.deck import merge_dialog_screens

    max_screens = max_screens or CARD_OP_MAX_SCREENS

    def to_top(cur: tuple) -> tuple:
        def places(cards):
            return [(c["row"], c["col"], c.get("card_id")) for c in cards], [
                c["rect"][1] for c in cards if c.get("rect")
            ]

        same = 0
        for _ in range(max_screens):
            move(False, CARD_OP_SCROLL_PX)
            prev, cur = cur, read()
            (now, ys), (was, before) = places(cur[1]), places(prev[1])
            still = bool(now) and now == was and all(abs(a - b) <= 3 for a, b in zip(ys, before, strict=False))
            same = same + 1 if still else 0
            if same >= 2:  # 只看一次的话，滑动丢了也会当成到顶
                break
        return cur

    merged, frames, screens, why = {}, [first[0]], [first[1]], ""
    for attempt in range(2):
        if attempt:
            why = f"第一次：{merged['problems']}；"
            logger.warning("牌组拼接不可信（%d 张，%s），滑回最上面重扫一次", len(merged["cards"]), merged["problems"])
            first = to_top((frames[-1], screens[-1]))
        elif expected is None:
            first = to_top(first)
        frames, screens, still = [first[0]], [first[1]], 0
        for _ in range(max_screens):
            move(True, CARD_OP_SCROLL_PX)
            im, cards = read()
            if not cards:  # 弹了东西 / 过渡帧：不是到底，不知道漏了什么
                merged = merge_dialog_screens(screens, expected=expected)
                merged = {**merged, "complete": False, "problems": [f"第 {len(screens) + 1} 屏一格都没读到", *merged["problems"]]}  # fmt: skip
                frames.append(im)
                break
            merged = merge_dialog_screens([*screens, cards], expected=expected)
            back = not merged["overlap"]
            if back:
                move(False, CARD_OP_BACK_PX)
                im, cards = read()
                merged = merge_dialog_screens([*screens, cards], expected=expected)
                logger.info("第 %d 屏和上一屏接不上，往回滑半行再读：%s", len(screens) + 1, "接上了" if merged["overlap"] else "还是接不上")  # fmt: skip
            frames.append(im)
            screens.append(cards)
            if merged["new_rows"][-1] or back:  # 往回滑过的不算到底：可能只是退回了原处
                still = 0
                continue
            still += 1
            if still >= 2 or len(merged["cards"]) == expected:
                break
        if merged["complete"]:
            break
    if not merged["complete"]:
        merged = {**merged, "problems": [f"重扫后仍不可信（{why}这次如下）", *merged["problems"]]}
        _save_scan_frames(frames, merged["problems"])
    return merged, frames


def _dialog_swipe(region, down: bool, swipe, px: int | None = None) -> None:
    """卡格内滑 px（缺省 CARD_OP_SCROLL_PX；down=True 往下看）。"""
    px = CARD_OP_SCROLL_PX if px is None else px
    y = region[3] - 60 if down else region[1] + 60
    swipe(360, y, 360, y - px if down else y + px)


def _change_run():
    from hiro.contracts import Action, ActionKind
    from hiro.produce.ops import Run

    if getattr(_change_run, "run", None) is None or time.monotonic() - _change_run.t > 60:
        _change_run.run = Run(Action(ActionKind.CONTINUE, {"skill_card_change": True}), "SKILL_CARD_CHANGE", device.screenshot,
                              device.click, time.monotonic, _sleep, label="换卡", calib=True)  # fmt: skip
    _change_run.t = time.monotonic()
    return _change_run.run


def change2_layout(img) -> dict:
    """换卡阶段 2 是哪种样式 → {event, area, detail_box}。event=True：外出等事件里的换卡（详情框在顶部、卡格从 y≈398 起、
    没有「キャンセル」）；否则是授業セレクトチェンジ的样式（KAA 参考图：顶部「+ ▶ 换入卡」，卡格从 y≈640 起）。
    按卡格第一行类别字母的位置判断（KAA 样式 y≈380–600 之间是详情框和提示字，没有卡格）。"""
    from hiro.vision.deck import CHANGE2_DETAIL_BOX, DETAIL_BOX, _marks

    # 要 y < 600 处有一行至少 2 个、x 对得上卡格列的字母：授業样式选中一张卡后，详情框里那张卡的缩略图也带字母（y≈395 / 527），
    # 只有 1 个、x 不在卡格列上（mainz3-hinata-picked、m20-after-change-tap、m20-late-confirm），不能据此判成事件样式
    grid = [
        (x, y)
        for x, y in _marks(img, CHANGE2_EVENT_CARD_AREA)
        if y < CHANGE2_EVENT_ROW_Y and any(abs(x - cx) <= CHANGE2_MARK_X_TOL for cx in CHANGE2_MARK_XS)
    ]
    if len(grid) >= 2:
        return {"event": True, "area": CHANGE2_EVENT_CARD_AREA, "detail_box": DETAIL_BOX}
    return {"event": False, "area": CHANGE2_CARD_AREA, "detail_box": CHANGE2_DETAIL_BOX}


def _tap_change2_confirm(img, event: bool) -> bool:
    """点阶段 2 的「チェンジ」。授業样式按模板固定位置（右下）找；事件样式在底部整行找（居中，x≈248 处的图标）。返回是否点了。"""
    from hiro.vision.ui_templates import tap, tpl

    if not event:
        return tap("InProduce.DialogCardChange2.ButtonConfirm", img, device.click)
    hits = tpl("InProduce.DialogCardChange2.ButtonConfirm").find_all(img, region=CHANGE2_BUTTON_ROW)
    if not hits:
        return False
    device.click(*max(hits, key=lambda m: m.score).center)
    return True


def _mark_card_name(img, mark) -> str:
    """阶段 1 候选：角标在卡格左下，往上取卡面认名字（只用于日志）。"""
    from hiro import master
    from hiro.vision import card_db

    x, y = int(mark.rect.x1), int(mark.rect.y1)
    asset = card_db.match(
        img[max(0, y - 95) : y + 25, max(0, x - 5) : x + 115]
    )  # 卡格缩略图：卡面图库（卡面相关在这类小图上认不准）
    card = master.card_by_asset(asset) if asset else None
    return card.name if card else "?"


STAGE2_MAX_CANCELS = 2
SETTLE_TRIES, SETTLE_STILL_PX = 3, 12  # 翻屏找到目标后最多再看几帧等列表停稳；两帧目标位置差不到这么多像素算停稳


def twin_of(cards: list[dict], chosen: str | None, selected: int | None, tapped: int | None) -> dict | None:
    """点了一格、详情栏说选中的是 chosen：同屏另一格（不是选中的 / 点的那格）卡图也认作 chosen，返回它（多半两格认反了）。"""
    if not chosen:
        return None
    return next((c for c in cards if c.get("card_id") == chosen and c.get("center") and c.get("index") not in (selected, tapped)),
                None)  # fmt: skip


ART_RETRY_MAX = 2  # 选错后除了「认反的那格」，再按卡图像要换的那张排，最多再试这么多格


def rank_by_target_art(img, cards: list[dict], card_id: str, exclude: set) -> list[dict]:
    """同屏格子按「卡图像 card_id 的程度」从高到低排（排除 exclude 里的格子；分数低于 CHANGE_GUESS_ART_MIN 的不要）。
    只在选错之后用来挑下一格试，点了还要详情栏核对。"""
    from hiro import master
    from hiro.vision.deck import grid_art_scores

    out = []
    for c in cards:
        if c.get("index") in exclude or not c.get("rect") or not c.get("center"):
            continue
        x, y, w, h = c["rect"]
        for asset, score in grid_art_scores(img[y : y + h, x : x + w]) or []:
            card = master.card_by_asset(asset)
            if card is not None and card._id == card_id:
                if score >= CHANGE_GUESS_ART_MIN:
                    out.append({**c, "art": round(score, 3)})
                break
    return sorted(out, key=lambda c: -c["art"])


UNREAD_PROBE_MAX = 3  # 卡图也认不出要换的那张时，认不出的格子最多点这么多格看详情栏


def unread_cells(cards: list[dict], exclude: set, near=None) -> list[dict]:
    """认不出（card_id 为 None）的格子，离 near（点过的那格中心）近的在前；没有 near 按格子顺序。排除 exclude 里的格子。
    12-08 Windows DMM 0cfd：気合十分！ 那格卡图认不出、相似度也够不上 CHANGE_GUESS_ART_MIN，只能点了看详情栏。"""
    out = [c for c in cards if c.get("card_id") is None and c.get("center") and c.get("index") not in exclude]
    if near is not None:
        out.sort(key=lambda c: abs(c["center"][0] - near[0]) + abs(c["center"][1] - near[1]))
    return out


def _settle_target(area, target: dict, read_card_dialog) -> dict:
    """翻屏找到目标后先等列表停稳再点（12-08 Windows DMM H.I.F：要换 気合十分！，翻屏那帧找到就点，列表到底回弹）。
    再看最多 SETTLE_TRIES 帧：同 card_id（和强化，知道时）的卡离上一帧位置不到 SETTLE_STILL_PX 就用它。
    一直没停稳时不放弃（12-08 第三次续跑：卡图识别时有时无，返回 None 让四次都在点之前就取消，#465 / #466 的改点重试一次没跑到），
    用最后一次看到它的位置（没再看到过就用找到时的位置）：点了以后照样有详情栏核对和改点重试兜底。"""
    prev, last = target, target
    for _ in range(SETTLE_TRIES):
        _sleep(CARD_OP_SCROLL_SETTLE)
        cards = read_card_dialog(device.screenshot(), area)["cards"]
        same = [c for c in cards if c.get("card_id") == target.get("card_id") and c.get("center")
                and (target.get("upgrade") is None or c.get("upgrade") in (None, target.get("upgrade")))
                and bool(c.get("customized")) == bool(target.get("customized"))]  # fmt: skip
        if not same:
            prev = None
            continue
        pc = (prev or last)["center"]
        cur = min(same, key=lambda c: abs(c["center"][0] - pc[0]) + abs(c["center"][1] - pc[1]))
        if prev is not None and abs(cur["center"][0] - pc[0]) + abs(cur["center"][1] - pc[1]) <= SETTLE_STILL_PX:
            return {**target, **cur}
        prev = last = {**target, **cur}
    logger.info("换卡阶段 2：翻屏找到的 %s 等 %d 帧没停稳 / 时有时无，按最后看到的位置 %s 点，点后详情栏核对", target.get("card_id"),
                SETTLE_TRIES, last["center"])  # fmt: skip
    return last


PICK_CELL = 118  # 对话框卡格边长：没读到那一格时按点的位置裁图


def _picked_cell(dialog: dict, center) -> dict | None:
    """点过以后选中的那一格；没认出选中框就取点的位置上的格子。那格没读到（光圈盖住字母）返回 None，不拿旁边的顶替。"""
    cards, at = dialog.get("cards") or [], dialog.get("selected")
    cell = next((c for c in cards if at is not None and c.get("index") == at), None)
    if cell is None:
        near = [c for c in cards if c.get("center") and max(abs(c["center"][0] - center[0]), abs(c["center"][1] - center[1])) < PICK_CELL / 2]  # fmt: skip
        cell = near[0] if near else None
    return cell


def _read_picked(read, center):
    """点了一格以后读选中的卡：光圈还盖着那一格（读数里没有它）时隔一会儿重读。返回 (截图, 读数)。"""
    for n in range(PICK_REREADS + 1):
        _sleep(CHANGE_POLL)
        img = device.screenshot()
        got = read(img)
        if n >= PICK_REREADS or not got.get("cards") or _picked_cell(got, center) is not None:
            return img, got
    raise AssertionError("不会走到")


PICK_REREADS = 3


def picked_customized(img, dialog: dict, center) -> bool:
    """点过以后选中的那一格是不是定制过的卡。卡名没认出 / 那格没读到时直接看那块图上的定制标记。"""
    from hiro.vision.deck import _customized

    cell = _picked_cell(dialog, center)
    if cell is None:
        x, y = int(center[0]) - PICK_CELL // 2, int(center[1]) - PICK_CELL // 2
        cell = {"customized": None, "rect": (max(x, 0), max(y, 0), PICK_CELL, PICK_CELL)}
    if cell.get("customized") is None and cell.get("rect") and hasattr(img, "shape"):
        x, y, w, h = cell["rect"]
        return _customized(img[y : y + h, x : x + w])
    return bool(cell.get("customized"))


# 同一次换卡里点过、详情栏看清了强化次数的格子：(card_id, 列, {列: 这一行的卡}, 强化次数)
_STAGE2_SEEN_UP: list[tuple] = []


def forget_stage2() -> None:
    """换成了 / 到了另一次换卡：取消次数、详情栏看清过的强化次数都重新算。"""
    _STAGE2_CANCELS.clear()
    _STAGE2_SEEN_UP.clear()


def _row_of(cards: list[dict], c: dict) -> dict:
    return {x.get("col"): x.get("card_id") for x in cards if x.get("row") == c.get("row")}


def _seen_upgrade(cards: list[dict], c: dict) -> int | None:
    """这一格的强化次数在这次换卡里看清过吗。翻屏后格子号会变，用列和同一行的卡认；邻格漏读、认不出的不算不同。"""
    row = _row_of(cards, c)
    for card_id, col, then, up in reversed(_STAGE2_SEEN_UP):
        if (card_id, col) == (c.get("card_id"), c.get("col")) and all(
            cid is None or then.get(k) in (None, cid) for k, cid in row.items()
        ):
            return up
    return None


def _with_seen_upgrades(dialog: dict) -> dict:
    """卡格的「+」会漏读：这次换卡里详情栏看清过的格子按详情栏的强化次数算。"""
    cards = dialog["cards"]
    seen = [_seen_upgrade(cards, c) for c in cards] if _STAGE2_SEEN_UP else []
    if not any(up is not None for up in seen):
        return dialog
    return {**dialog, "cards": [c if up is None else {**c, "upgrade": up} for c, up in zip(cards, seen, strict=True)]}


_STAGE2_CANCELS: dict = {}  # (card_id, remove_upgrade) → 本进程里阶段 2 因找不到那张而取消的次数


LAST_CHANGED: dict | None = (
    None  # 最近一次阶段 2 实际换出的卡 {card_id, upgrade}（成功时写，开始时清空）：给记账取实际强化次数
)
UNCONFIRMED: dict | None = (
    None  # 点了「チェンジ」但没等到换完的那张 {card_id, upgrade}（开始时清空）：确认框晚弹出、由调用方点「決定」时按它记账
)
LAST_MISSING: str | None = (
    None  # 最近一次阶段 2 因「卡格里找不到 / 详情栏核对不是它」取消的 card_id（开始时清空）：调用方据此不再选它
)
CHANGE_GUESS_ART_MIN = (
    0.40  # 同 deck.GRID_AGREE_MIN：已知要找哪张卡时，卡图相关第一是它、分数够就当候选（还要详情栏卡名核对）
)


def guess_unread_target(img, cards: list[dict], card_id: str, remove_upgrade: int | None = None) -> dict | None:
    """阶段 2 要换的卡没在卡格里认出来时，在认不出的格子里按目标卡核对：卡图相关第一正是 card_id、分数 ≥ CHANGE_GUESS_ART_MIN，
    强化次数不冲突，且只有一格符合 → 返回这一格（guessed=True，点了以后要详情栏卡名确认才换）；否则 None。
    mainz3（11-18 03:47，DMM 559x993）：ひなたぼっこ 左侧两个角标盖住卡面，票数 2:2 并列、卡图 0.494 只领先 0.086，
    通用识别认不出；账本挑出它，执行侧找不到就点キャンセル，绕回换卡页死循环。平票时通用门槛不放宽（12-04 起票数唯一最高 + 卡图第一同一张的已由
    deck.match_grid_card 认出），只在知道找哪张时核对。"""
    from hiro import master
    from hiro.vision.deck import _plus, grid_art_scores

    hits = []
    for c in cards:
        if c.get("card_id") is not None or not c.get("rect"):
            continue
        x, y, w, h = c["rect"]
        crop = img[y : y + h, x : x + w]
        art = grid_art_scores(crop)
        if not art or art[0][1] < CHANGE_GUESS_ART_MIN:
            continue
        card = master.card_by_asset(art[0][0])
        if card is None or card._id != card_id:
            continue
        up = _plus(crop)
        if remove_upgrade is not None and up is not None and up != remove_upgrade:
            continue
        hits.append(
            {**c, "card_id": card_id, "name": card.name, "upgrade": up, "guessed": True, "art": round(art[0][1], 3)}
        )
    return hits[0] if len(hits) == 1 else None


def change_stage2(self, index: int = 0, card_id: str | None = None, cancel: bool = False, remove_index: int | None = None,
                  remove_upgrade: int | None = None) -> bool:  # fmt: skip
    """换卡阶段 2：选被换掉的原卡 → チェンジ → 确认。认不出 / 只剩保护卡时点キャンセル，返回 False；画面不在阶段 2 也返回 False。

    阶段 2 点「キャンセル」之后去哪：没有实机帧，[推断] 回到阶段 1（换入候选的选择页）。理由：阶段 1 没有取消键，セレクトチェンジ
    是选定授業档位时就决定的，游戏不会让这次换卡作废；KAA 参考图 dialog_card_change_2 的「キャンセル」与相談删卡页同款，
    相談里它只退回上一层。所以 cancel=True 可能让主循环在「阶段 1 → 阶段 2 取消」之间打转：调用方需要限次，超过后改为按决策
    换一张非保护卡（或停下报警）。calib 帧 stage2-cancel 会记录取消后的第一帧，用来确认。
    """
    from hiro.vision.deck import read_card_dialog
    from hiro.vision.ui_templates import tpl

    global LAST_CHANGED, LAST_MISSING, UNCONFIRMED
    LAST_CHANGED = LAST_MISSING = UNCONFIRMED = None
    if not _poll(lambda img: tpl("InProduce.DialogCardChange2.Title").exists(img), CHANGE_STAGE_TIMEOUT):
        logger.warning("换卡阶段 2：画面不在阶段 2（阶段 1 未完成？），交回主循环")
        return False
    run = _change_run()
    deadline = time.monotonic() + CHANGE_STAGE_TIMEOUT
    img, dialog = device.screenshot(), {"cards": []}
    layout = {"event": False, "area": CHANGE2_CARD_AREA}
    while time.monotonic() < deadline:
        img = device.screenshot()
        layout = change2_layout(img)
        dialog = read_card_dialog(img, layout["area"])
        if dialog["cards"]:
            break
        _sleep(CHANGE_POLL)
    area = layout["area"]
    if dialog["cards"]:  # 阶段 1 那一下的光圈盖住的格子、还在加载的卡图：等它们出来
        img, dialog = read_loaded(device.screenshot, area, _sleep, img, gaps=True)
    dialog = _with_seen_upgrades(dialog)
    run.snap(img, "stage2-deck")
    target, why = (None, "决策判定不换") if cancel else pick_change_target(dialog["cards"], index, card_id, remove_index=remove_index,
                                                                         remove_upgrade=remove_upgrade)  # fmt: skip

    from hiro.vision.deck import dialog_scroll

    key = (card_id, remove_upgrade)
    # 阶段 1 没有取消键，阶段 2 取消只会回到阶段 1 再选同一张：同一张卡已取消 STAGE2_MAX_CANCELS 次，
    # 改换这张卡强化次数最低的那份（DMM 版 2026-11-10 dmm1m：4 张 ゆるふわおしゃべり 都认成已强化，转了十几分钟）
    loose = remove_upgrade is None or _STAGE2_CANCELS.get(key, 0) >= STAGE2_MAX_CANCELS

    def best_copy(cards) -> tuple[int, dict] | None:
        """这一屏里最像决策要换的那张（没定制过的）：(copy_rank, 卡)。"""
        same = [(copy_rank(c, remove_upgrade), k) for k, c in enumerate(cards)
                if c.get("card_id") == card_id and not c.get("customized")]  # fmt: skip
        return (min(same)[0], cards[min(same)[1]]) if same else None

    seen_rank: int | None = None  # 翻过的几屏里最像的那张的 copy_rank；None = 没见过没定制过的同名卡
    if not cancel and card_id:
        first = best_copy(dialog["cards"])
        seen_rank = first[0] if first else None
        by_index = target is not None and remove_index is not None and target.get("index") == remove_index
        if not by_index and seen_rank != 0 and dialog_scroll(img, area)["scrollable"]:
            # 牌组一屏放不下、完全对得上的那张不在这一屏（决策按整副选的）：先往下翻到底，只认完全对得上的（这一屏的同名卡可能是
            # 强化 / 定制过的），顺便记下见过的最像的；再往上翻，整副都没有完全对得上的，就在路过时取最像的那张
            swipe = lambda x1, y1, x2, y2: device.swipe(x1, y1, x2, y2, duration=CARD_OP_SWIPE_DURATION)  # noqa: E731
            target = None
            for down in (True, False):
                before, still = None, 0
                for n in range(CARD_OP_MAX_SCREENS + 1):
                    if down or n:  # 掉头往上时先看最底下这一屏
                        _dialog_swipe(area, down, swipe)
                        _sleep(CARD_OP_SCROLL_SETTLE)
                        img, dialog = read_loaded(device.screenshot, area, _sleep, gaps=True)
                        dialog = _with_seen_upgrades(dialog)
                    here = best_copy(dialog["cards"])
                    if here is not None:
                        seen_rank = here[0] if seen_rank is None else min(seen_rank, here[0])
                        good = here[0] <= COPY_UNSURE or loose
                        if here[0] == 0 or (not down and good and here[0] <= seen_rank):
                            target, why = here[1], f"按决策 card_id，强化 {here[1].get('upgrade')}（翻屏找到）"
                            break
                    ids = [(c.get("card_id"), c.get("upgrade")) for c in dialog["cards"]]
                    still = still + 1 if ids == before else 0
                    if still >= 2 or (not down and dialog_scroll(img, area).get("at_top")):
                        break  # 到底（连着两次没变：只看一次的话，滑动丢了也像到底）/ 到顶
                    before = ids
                if target is not None:
                    break
            run.snap(img, "stage2-scrolled")
            if target is not None:
                settled = _settle_target(area, target, read_card_dialog)
                if settled["center"] != target["center"]:
                    why += f"（停稳后位置 {target['center']} → {settled['center']}）"
                target = settled
        elif target is None and first is not None and loose:
            target = first[1]
        if target is not None and copy_rank(target, remove_upgrade) > COPY_UNSURE and _STAGE2_CANCELS.get(key):
            why = f"{why}；已取消 {_STAGE2_CANCELS[key]} 次，改换强化最低的那张（{target.get('upgrade')}）"
    from hiro.vision.deck import CHANGE2_DETAIL_BOX

    def read_picked(im, **kw):
        return read_card_dialog(im, area, detail_box=layout.get("detail_box", CHANGE2_DETAIL_BOX), **kw)

    if target is None and not cancel and card_id:
        guess = guess_unread_target(img, dialog["cards"], card_id, remove_upgrade)
        if guess is not None:
            target, why = (
                guess,
                f"{why}；认不出的格子 {guess['index']} 卡图最像它（{guess['art']}），点后按详情栏卡名核对",
            )
    if target is None and not cancel and card_id:
        # 12-08 0cfd：卡图猜也猜不出（相似度不够）。认不出的格子挨个点，详情栏核对是要换的那张才往下（点格子只是选中）
        for c in unread_cells(dialog["cards"], exclude=set())[:UNREAD_PROBE_MAX]:
            device.click(*c["center"])
            shot, got = _read_picked(read_picked, c["center"])
            sel = got.get("selected_card") or {}
            if got.get("agree") is False:
                sel = got.get("detail") or {}
            cid, up = sel.get("card_id"), sel.get("upgrade")
            if picked_customized(shot, got, c["center"]):
                continue
            logger.info(
                "换卡阶段 2：卡格里没认出要换的 %s，点认不出的格子 %s，详情栏读到 %s", card_id, c.get("index"), cid
            )
            if cid == card_id and (remove_upgrade is None or up is None or up == remove_upgrade):
                target = {**c, "card_id": cid, "upgrade": up, "name": sel.get("name") or c.get("name")}
                why = f"{why}；认不出的格子 {c.get('index')} 点了看详情栏就是它"
                break
    if target is None:
        if card_id and not cancel:
            _STAGE2_CANCELS[key] = _STAGE2_CANCELS.get(key, 0) + 1
            if seen_rank is None:
                # 整副翻过都没有这张（或只剩定制过的）才记：同名卡在、只是强化次数对不上的，留给上面「改换强化最低的那张」兜底（12-08 review）
                LAST_MISSING = card_id
        if layout["event"]:
            # 事件样式没有「キャンセル」：点那里是空白，只会绕回同一个决策（11-29 N.I.A 连转 3 次停机）。不点，写清楚交回主循环
            logger.warning(
                "换卡阶段 2（外出等事件的换卡，没有「キャンセル」）：%s，不换（卡格 %s）",
                why,
                [c.get("name") for c in dialog["cards"]],
            )
            run.snap(device.screenshot(), "stage2-event-unresolved")
            return False
        logger.warning(
            "换卡阶段 2：%s，不换，点「キャンセル」（卡格 %s）", why, [c.get("name") for c in dialog["cards"]]
        )
        device.click(*CHANGE_CANCEL_TAP)
        _sleep(CHANGE_POLL)
        run.snap(device.screenshot(), "stage2-cancel")
        return False
    device.click(*target["center"])
    expect = target["card_id"] if target.get("guessed") else None
    shot, picked = _read_picked(partial(read_picked, expect=expect), target["center"])
    run.snap(shot, "stage2-picked")
    sel = picked.get("selected_card") or {}
    if picked.get("agree") is False:
        # 卡格和详情栏对不上时 selected_card 是 None，下面两道核对会都跳过、直接点「チェンジ」（CodeRabbit #236）：
        # 以详情栏为准（read_card_dialog 的约定），和目标不一致就不换
        sel = picked.get("detail") or {"card_id": "?"}
    chosen, chosen_up = sel.get("card_id"), sel.get("upgrade")
    if target.get("guessed") and chosen != target["card_id"]:
        LAST_MISSING = target["card_id"]
        logger.warning(
            "换卡阶段 2：猜的格子 %s 详情栏读到 %s，不是要换的 %s，点「キャンセル」",
            target["index"],
            chosen,
            target["card_id"],
        )
        if not layout["event"]:
            device.click(*CHANGE_CANCEL_TAP)
        return False

    want_id, want_up = target["card_id"], target.get("upgrade")
    if want_up is None and _STAGE2_CANCELS.get(key, 0) < STAGE2_MAX_CANCELS:
        want_up = remove_upgrade  # 卡格「+」没认准：详情栏写清楚了就按决策要的强化次数核对
    customized = picked_customized(shot, picked, target["center"])

    def _learn(dialog_now: dict, center, cid, up) -> None:
        """卡名对、强化次数不符：记住这一格的实际强化次数，下次不再选它。"""
        hit = _picked_cell(dialog_now, center)
        if hit is not None and cid == want_id == hit.get("card_id") and up is not None and _wrong(cid, up):
            _STAGE2_SEEN_UP.append((card_id, hit.get("col"), _row_of(dialog_now["cards"], hit), up))

    def _wrong(cid, up) -> bool:
        return bool(cid) and (cid != want_id or (want_up is not None and up is not None and up != want_up))

    _learn(picked, target["center"], chosen, chosen_up)
    if _wrong(chosen, chosen_up) and not target.get("guessed"):
        # 12-08 Windows DMM H.I.F：同屏两张卡面一样的精神系卡（落ち着きの基本+ / 気合十分！）卡图认反了，点「要换的」那格
        # 详情栏是另一张，连着 3 次绕回阶段 1、看门狗停机。同屏另一格被认成了详情栏这张时，多半就是认反的那格：改点它，
        # 详情栏核对是要换的才往下换，不是照旧取消
        cards_now = _with_seen_upgrades(picked)["cards"] if picked.get("cards") else dialog["cards"]
        twin = twin_of(cards_now, chosen, picked.get("selected"), target.get("index"))
        # 12-08 第二次续跑：同屏没有另一格认作详情栏那张（真正要换的那格认成了别的 / 认不出）。再按卡图和要换的那张最像的
        # 格子排，最多再试 ART_RETRY_MAX 格；每格都按详情栏核对，对了才往下换（阶段 2 点格子只是选中，「チェンジ」前不生效）
        tries = [twin] if twin is not None else []
        tried = {target.get("index"), picked.get("selected")}
        # 卡名对、只是详情栏的强化次数不符：同屏「+」没认准的同名卡接着试
        tries += [c for c in cards_now if c.get("card_id") == want_id and not c.get("customized") and c.get("center")
                  and copy_rank(c, want_up) <= COPY_UNSURE and c.get("index") not in tried | {t.get("index") for t in tries}]  # fmt: skip
        for c in rank_by_target_art(
            device.screenshot(), cards_now, want_id, exclude=tried | {t.get("index") for t in tries}
        ):
            if len(tries) >= ART_RETRY_MAX:
                break
            tries.append(c)
        # 12-08 0cfd：卡图也排不出格子（要换的那格认不出、相似度够不上）。认不出的格子按离点过那格的远近再试几格
        tried |= {t.get("index") for t in tries}
        tries += unread_cells(cards_now, exclude=tried, near=target.get("center"))[:UNREAD_PROBE_MAX]
        for alt in tries:
            device.click(*alt["center"])
            shot, again = _read_picked(read_picked, alt["center"])
            sel2 = again.get("selected_card") or {}
            if again.get("agree") is False:
                sel2 = again.get("detail") or {"card_id": "?"}
            logger.info("换卡阶段 2：选中 %s 不是要换的，改点格子 %s（%s），详情栏读到 %s", chosen, alt.get("index"),
                        "卡图认作详情栏那张" if alt is twin else f"卡图像要换的 {alt.get('art')}" if alt.get("art") else "认不出的格子", sel2.get("card_id"))  # fmt: skip
            _learn(again, alt["center"], sel2.get("card_id"), sel2.get("upgrade"))
            if sel2.get("card_id") and not _wrong(sel2.get("card_id"), sel2.get("upgrade")):
                if picked_customized(shot, again, alt["center"]):
                    continue
                why = f"{why}；格子 {target.get('index')} 认错了，改点 {alt.get('index')} 核对是要换的"
                target = {**target, "center": alt["center"], "index": alt.get("index")}
                target["upgrade"] = sel2.get("upgrade") if target.get("upgrade") is None else target["upgrade"]
                chosen, chosen_up, customized = sel2.get("card_id"), sel2.get("upgrade"), False
                break
    if _wrong(chosen, chosen_up):
        logger.warning("换卡阶段 2：选中的是 %s（强化 %s），不是要换的 %s（强化 %s），点「キャンセル」", chosen, chosen_up, target["card_id"],
                       target.get("upgrade"))  # fmt: skip
        if (
            card_id and not cancel
        ):  # 选错也算一次取消：同一张连着选错就走上面「改换强化最低的那张」的兜底，不无限绕（12-08 H.I.F）
            _STAGE2_CANCELS[key] = _STAGE2_CANCELS.get(key, 0) + 1
            # 卡名都不对才记找不到；只差强化次数的走强化最低兜底（12-08 review）。放宽以后还是强化不符（格子对不上号）：
            # 也记找不到，让调用方改换别的卡，不能一直取消
            if chosen != want_id or _STAGE2_CANCELS[key] > STAGE2_MAX_CANCELS:
                LAST_MISSING = card_id
        if not layout["event"]:
            device.click(*CHANGE_CANCEL_TAP)
        return False
    if customized:
        # 详情栏看不出定制：选中的是定制过的同名卡，换掉就没了。记成找不到，调用方改换别的卡，不绕回同一个决策
        logger.warning("换卡阶段 2：选中的 %s 是定制过的，不是要换的那张，点「キャンセル」", target.get("name"))
        _STAGE2_CANCELS[key] = _STAGE2_CANCELS.get(key, 0) + 1
        LAST_MISSING = card_id
        if not layout["event"]:
            device.click(*CHANGE_CANCEL_TAP)
        return False
    logger.info(
        "换卡阶段 2：换出「%s」（%s，强化 %s，%s）", target.get("name"), target["card_id"], target.get("upgrade"), why
    )
    up = target.get("upgrade")
    leaving = {"card_id": target["card_id"], "upgrade": chosen_up if up is None else up}
    deadline = time.monotonic() + CHANGE_STAGE_TIMEOUT
    gone = 0
    while time.monotonic() < deadline:
        _sleep(CHANGE_POLL)
        img = device.screenshot()
        if confirm_change_dialog(img, run):
            gone = 0
        elif _tap_change2_confirm(img, layout["event"]):
            logger.info("换卡阶段 2：已点「チェンジ」")
            gone = 0
        elif tpl("InProduce.DialogCardChange2.Title").exists(img):
            gone = 0  # 还在阶段 2、确认框还没弹出来：接着等（第二十局 03:21：这里曾被当成完成，确认框晚弹出没人点）
        else:
            gone += 1
            if gone >= 2:  # 连续两帧阶段 2 标题和确认框都不在：换完了
                run.snap(img, "stage2-done")
                LAST_CHANGED = leaving
                forget_stage2()
                return True
    UNCONFIRMED = leaving
    logger.warning("换卡阶段 2：%.0fs 内确认框没有关闭", CHANGE_STAGE_TIMEOUT)
    return False


CHANGE_CONFIRM_TITLE = ("チェンジ確認",)  # 「スキルカードチェンジ確認」（第二十局 calib 20261103-032052/05）
CHANGE_CONFIRM_OK = ("決定", "はい", "OK")
CHANGE_CONFIRM_TAP = (520, 1160)  # 确认框右下「決定」


def confirm_change_dialog(img, run=None) -> bool:
    """画面上是换卡确认框（「スキルカードチェンジ確認」）就点「決定」，返回是否点了。先试 KAA 模板，认不出再用橙色标题条 + 局部 OCR。
    换出哪张在点「チェンジ」之前已按决策选好，确认框只是确认这一步。"""
    from hiro.vision.ui_templates import tpl

    shot = img if img is not None else device.screenshot()
    if tpl("InProduce.DialogCardChangeConfirm.TItle").exists(shot):
        if run is not None:
            run.snap(shot, "stage2-confirm")
        btn = tpl("InProduce.DialogCardChangeConfirm.ButtonConfirm").find(shot)
        if btn:
            device.click(*btn.center)
            logger.info("换卡阶段 2：已确认")
            return True
    if img is None:
        return False
    try:
        from hiro.produce.ops import find_text, ocr_boxes
        from hiro.vision.pages import dialog_header

        band = dialog_header(img)
        if band is None:
            return False
        y0 = max(0, band[0] - 10)
        boxes = [(t, c, (x1, y1 + y0, x2, y2 + y0)) for t, c, (x1, y1, x2, y2) in ocr_boxes(img[y0:1240])]
        if find_text(boxes, CHANGE_CONFIRM_TITLE) is None:
            return False
        if run is not None:
            run.snap(img, "stage2-confirm-ocr")
        btn = find_text(boxes, CHANGE_CONFIRM_OK, region=(300, 1080, 720, 1240))
        device.click(*(btn or CHANGE_CONFIRM_TAP))
        logger.info("换卡阶段 2：确认框（OCR）点「決定」%s", btn or CHANGE_CONFIRM_TAP)
        return True
    except Exception:
        logger.debug("换卡确认框 OCR 判断失败", exc_info=True)
        return False


SKIP_CONFIRM = ("選択せず次へ",)  # 强化 / 删卡页点「キャンセル」后的「スキップ確認：選択せずスキップしますか？」
SKIP_CONFIRM_WAIT = 3.0
RETAP_HINT = ("再タップで選択", "再タップ")  # 这种强化页第一下点卡只是预览，卡上出现这几个字，要再点一下才算选中


def confirm_skip_after_cancel(*, shoot=None, click=None, sleep=_sleep, clock=time.monotonic, ocr=None) -> bool:
    """点了强化 / 删卡页的「キャンセル」之后：游戏弹「スキップ確認：選択せずスキップしますか？」（対象選択画面に戻る /
    選択せず次へ）时点「選択せず次へ」（= 不选、继续，正是取消的本意）。11-24 mao4：认不出这个框，回到选卡页再来，
    同一页转了 25 分钟。没弹框（相談的删卡页取消就是回相談）返回 False。"""
    from hiro.produce.ops import find_text

    shoot = shoot or device.screenshot
    click = click or (lambda x, y: device.click(x, y))
    ocr = ocr or (lambda im: [(t.text, 1.0, tuple(int(v) for v in t.rect)) for t in screen_texts(im)])
    end = clock() + SKIP_CONFIRM_WAIT
    while clock() < end:
        sleep(0.5)
        b = find_text(ocr(shoot()), SKIP_CONFIRM)
        if b is not None:
            click(*b)
            logger.info("取消后弹出「スキップ確認」：点「選択せず次へ」（不选，继续）")
            return True
    return False


def _card_op(
    kind: str,
    card_id: str | None,
    *,
    shoot=None,
    click=None,
    clock=time.monotonic,
    sleep=_sleep,
    ocr=None,
    calib: bool = True,
    choose=None,
    pick: dict | None = None,
    swipe=None,
    expected_size: int | None = None,
) -> bool:
    """全屏选卡页（删卡 / 强化）：read_card_dialog 定位 card_id → 点卡 → 核对选中 → 点「削除 / 強化」→（确认框）→ 页面关闭。

    取消键：只有相談里点「削除」进的删卡页有「キャンセル」（数据集 20261029-224103 第 141–148 帧）；
    事件 / 授業给的删卡页（KAA screenshot_remove_skill_card.png）和强化页（screenshot_skill_card_enhance_dialog*.png）
    底部只有一个按钮，没有取消。card_id 为 None、找不到、或点了没选中时：有取消键就点取消，没有就不点任何卡，返回 False。
    choose(cards) -> 选中的那张（cards 里的一项）/ card_id / None：card_id 没给时，读出卡格后交给它（决策 enhance_card / remove_card）选。
    pick：card_id 已经给了时，决策选中的是哪一张（强化 / 定制）。
    同名卡只点和选中的那张一样的，分不清就取消（删错收不回）；没说是哪一张时，删卡不点定制过的，强化不点强化过的。
    卡格区按版式定：上方有两格「スキルカードが選択されていません」= 强化版式（卡格 y≥690），一格 = 删卡版式（y≥380）——
    相談的强化页没有样本，靠这个判断自适应。
    牌组一屏放不下（右侧有滚动条，强化对话框只露约 3 行）时：先往下滑着把整副读完（deck.merge_dialog_screens 拼接，
    某屏没有新行 = 到底），整副交给 choose；再往回滑到含目标卡的那一屏点它。swipe(x1, y1, x2, y2) 可注入。
    """
    from hiro.contracts import Action, ActionKind
    from hiro.produce import shop
    from hiro.produce.ops import Run, find_text
    from hiro.vision.deck import read_card_dialog

    label = CARD_OP_LABEL[kind]
    run = Run(Action(ActionKind.CONTINUE, {f"card_{kind}": card_id}), f"SKILL_CARD_{'REMOVAL' if kind == 'remove' else 'ENHANCE'}",
              shoot or device.screenshot, click or (lambda x, y: device.click(x, y)), clock, sleep, label=label, ocr=ocr, calib=calib)  # fmt: skip
    region = CARD_OP_REGION[kind]
    got = {}

    def has_cards(im):
        nonlocal region
        empty_boxes = sum("選択されていません" in t for t, _, b in run.ocr(im) if (b[1] + b[3]) // 2 < 690)
        if empty_boxes:
            region = CARD_OP_REGION["enhance" if empty_boxes >= 2 else "remove"]
        got["d"] = read_card_dialog(im, region)
        return bool(got["d"]["cards"])

    ok, img = run.until(has_cards, CARD_OP_TIMEOUT)
    if ok:
        # 卡图还在加载的格子等它出来；点「削除」的光圈盖住的格子等光圈散掉
        img, got["d"] = read_loaded(run.shoot, region, sleep, img, gaps=True)
    run.snap(img, "deck")
    cards = got.get("d", {}).get("cards") or []
    can_cancel = shop.cancel_visible(img)

    def give_up(why: str) -> bool:
        if can_cancel:
            run.tap(find_text(run.ocr(img), ("キャンセル",), region=(0, 1100, 360, 1220)) or shop.CANCEL_TAP)
            run.snap(run.shoot(), "cancel")
            logger.warning("%s：%s，点「キャンセル」", label, why)
            confirm_skip_after_cancel(shoot=run.shoot, click=run.tap, sleep=sleep, clock=clock, ocr=run.ocr)
        else:
            logger.warning("%s：%s；这一页没有取消键，不点任何卡，交回主循环", label, why)
        return False

    if not ok:
        return give_up(f"{CARD_OP_TIMEOUT:.0f}s 内卡格没出现")
    from hiro.vision.deck import dialog_scroll, merge_dialog_screens

    swipe = swipe or (lambda x1, y1, x2, y2: device.swipe(x1, y1, x2, y2, duration=CARD_OP_SWIPE_DURATION))
    scrollable = dialog_scroll(img, region)["scrollable"]

    def scroll(up: bool):
        """卡格内滑约 1 行（up=True 往下看），等停稳后读这一屏。"""
        move(up, CARD_OP_SCROLL_PX)
        return read()

    def move(down: bool, px: int):
        _dialog_swipe(region, down, swipe, px)
        sleep(CARD_OP_SCROLL_SETTLE)

    def read():
        im, d = read_loaded(run.shoot, region, sleep, gaps=True)
        return im, d["cards"]

    deck_cards, pick = cards, pick or {}
    need_deck = not card_id and choose is not None  # 决策要在整副牌里挑：先读完整副，拼接可信才交给它
    if scrollable and need_deck:
        merged, frames = scan_screens((img, cards), move, read, expected=expected_size)
        run.snap(frames[-1], "deck-bottom")
        deck_cards = [{**c, "index": c["deck_index"]} for c in merged["cards"]]
        if merged["problems"]:
            logger.warning("%s：牌组拼接有问题 %s", label, merged["problems"])
        if not merged["complete"]:
            return give_up(
                f"牌组拼接不可信（{len(deck_cards)} 张，{merged['problems']}），不交决策"
            )  # 第十四局拼成 36 张
        logger.info("%s：牌组 %d 屏共 %d 张", label, len(frames), len(deck_cards))
    if not card_id and choose is not None:
        got_pick = choose(deck_cards)
        pick = got_pick if isinstance(got_pick, dict) else {}
        card_id = got_pick.get("card_id") if isinstance(got_pick, dict) else got_pick
        run.action.args[f"card_{kind}"] = card_id
    if not card_id:
        return give_up("决策没有给 card_id")

    def form(c):
        return c.get("upgrade"), c.get("customized")

    copies = [c for c in deck_cards if c.get("card_id") == card_id]
    twins = len({form(c) for c in copies}) > 1  # 读到了几张不一样的同名卡
    if twins and pick and None in form(pick):
        return give_up(f"牌组里有几张不一样的「{pick.get('name')}」，分不清要哪一张")
    if kind == "remove" and pick and pick.get("upgrade") is None and any(not c.get("card_id") for c in deck_cards):
        return give_up(f"「{pick.get('name')}」的「+」没读清，牌组里还有没认出的卡，怕删错同名卡")
    if pick:
        want, custom = pick.get("upgrade"), pick.get("customized", False)
    elif kind == "enhance":
        want, custom = 0, None
    else:
        plain = [c["upgrade"] for c in copies if c.get("customized") is False and c.get("upgrade") is not None]
        want, custom = min(plain, default=None), False

    def same_card(c) -> bool:
        """是不是要操作的那张。扫描时没认出的格子可能就是另一张同名卡，所以不管读到几张都要核对强化和定制。"""
        if c.get("card_id") != card_id:
            return False
        if custom is not None and c.get("customized", False) != custom:
            return False
        return (
            want is None or c.get("upgrade") == want or (c.get("upgrade") is None and kind == "enhance" and not twins)
        )

    def find(cs):
        return next((c for c in cs if same_card(c)), None)

    if not scrollable:
        target = find(cards)
    elif need_deck:
        # 已滑到底：从当前屏往回滑找目标所在的那一屏
        target = find(read()[1])
        for _ in range(CARD_OP_MAX_SCREENS if target is None else 0):
            _, screen_cards = scroll(False)
            target = find(screen_cards)
            if target is not None:
                break
    else:
        # 决策已给 card_id（轮间 / 相談强化）：不需要整副牌，在当前屏找，找不到再一屏屏往下找，到底（没有新行）还没有再往回找。
        # 第十六、十七局本战轮间：目标就在第一屏，却因为整副拼接「滑过了头」被判不可信、直接取消，强化没做成
        target, seen = find(cards), [cards]
        if target is None and not dialog_scroll(img, region).get("at_top", True):
            # 不在顶部（前面整副扫描没滑回顶 / 回弹）：先往上找到顶，再往下（第二十三局目标在第 1 行，却先往下滑满 10 屏）
            for _ in range(CARD_OP_MAX_SCREENS):
                im, more = scroll(False)
                target, seen = find(more), [more]  # 往下找时从这一屏开始拼
                if target is not None or dialog_scroll(im, region).get("at_top", True):
                    break
        for _ in range(CARD_OP_MAX_SCREENS if target is None else 0):
            _, more = scroll(True)
            seen.append(more)
            target = find(more)
            if target is not None or merge_dialog_screens(seen)["new_rows"][-1] == 0:
                break
        for _ in range(CARD_OP_MAX_SCREENS if target is None else 0):
            _, more = scroll(False)
            target = find(more)
            if target is not None:
                break
    if target is None:
        return give_up(f"卡格里没找到 {card_id}（牌组 {[c.get('name') for c in deck_cards]}）")
    run.tap(target["center"])
    sleep(CARD_OP_PICK_SETTLE)
    if find_text(run.ocr(run.shoot()), RETAP_HINT) is not None:
        # 「再タップで選択」：第一下只是预览（11-24 mao4 强化 0/2 页：没再点，按钮一直 0/2，点了不动，判「页面没关」）
        logger.info("%s：卡上是「再タップで選択」，再点一下「%s」选中", label, target.get("name"))
        run.tap(target["center"])

    def picked(im):
        d = read_card_dialog(im, region)
        got["sel"] = d
        sel = (d.get("selected_card") or {}).get("card_id")
        cell = d["cards"][d["selected"]] if d.get("selected") is not None else {}
        detail = d.get("detail") or {}
        if (
            kind == "remove"
            and want is not None
            and detail.get("card_id") == card_id
            and (detail.get("upgrade") or 0) > want
        ):
            return False  # 卡格上的「+」会漏读；详情栏写着强化过，就不是要删的那张（反过来不拦：详情栏的「+」也常漏读）
        if cell.get("card_id"):  # 详情栏看不出定制：选中的那一格认得出时按它核对
            return same_card(cell) and sel in (card_id, None)
        return sel == card_id and not (twins and kind == "remove")

    sleep(CARD_OP_PICK_SETTLE)
    ok, img = run.until(picked, CARD_OP_TIMEOUT, min_checks=CARD_OP_PICK_CHECKS)
    if not ok:
        # 还是没选中目标：在当前画面里重新找目标再点一次（选中别的卡不要紧，这一页再点就换选中，不会执行）
        again = find(read_card_dialog(img, region)["cards"])
        if again is not None:
            logger.info("%s：点了「%s」核对没过，再点一次", label, target.get("name"))
            run.tap(again["center"])
            sleep(CARD_OP_PICK_SETTLE)
            ok, img = run.until(picked, CARD_OP_TIMEOUT, min_checks=CARD_OP_PICK_CHECKS)
    run.snap(img, "picked")
    if not ok:
        sel = (got.get("sel", {}).get("selected_card") or {}).get("name")
        return give_up(f"点了「{target.get('name')}」但选中的是 {sel}")
    btn = find_text(run.ocr(img), CARD_OP_BUTTON[kind], region=(240 if can_cancel else 0, 1100, 720, 1220), exact=True)
    run.tap(btn or (CARD_OP_BUTTON_TAP_WITH_CANCEL if can_cancel else CARD_OP_BUTTON_TAP[kind]))
    last = [run.clock() - 1.0]

    def done(im):
        boxes = run.ocr(im)
        if find_text(boxes, CARD_OP_DONE[kind]) is not None:
            return True
        if run.clock() - last[0] >= 1.0 and (
            b := find_text(boxes, CARD_OP_CONFIRM[kind], region=(360, 1080, 720, 1240))
        ):
            run.snap(im, "confirm")
            run.tap(b)
            last[0] = run.clock()
            return False
        return not read_card_dialog(im, region)["cards"] and not shop.cancel_visible(im)

    ok, img = run.until(done, CARD_OP_DONE_TIMEOUT)
    run.snap(img, "done" if ok else "not-done")
    if not ok:
        logger.warning("%s「%s」：点了按钮后 %.0fs 页面没关", label, target.get("name"), CARD_OP_DONE_TIMEOUT)
        return False
    logger.info("%s「%s」（%s，按决策 card_id）", label, target.get("name"), card_id)
    return True


def remove_card(ctx, card_id: str | None, **kw) -> bool:
    """删卡页（SKILL_CARD_REMOVAL）按决策删 card_id。取消键与失败处理见 _card_op。"""
    return _card_op("remove", card_id, **kw)


def enhance_card(ctx, card_id: str | None, **kw) -> bool:
    """强化页（SKILL_CARD_ENHANCE）按决策强化 card_id。强化页没有取消键：读不出就不点、返回 False。"""
    return _card_op("enhance", card_id, **kw)


def _button_sv(img) -> tuple[float, float]:
    from hiro.produce.ops import button_sv

    return button_sv(img, PITEM_ACQUIRE_BTN)


def acquire_lit(img, base_val: float | None = None) -> bool:
    """「受け取る」是否已变亮（选中了某个包）。阈值见 ops.orange_lit。"""
    from hiro.produce.ops import orange_lit

    return orange_lit(img, PITEM_ACQUIRE_BTN, base_val)


def pitem_commit(self, index: int, *, shoot=None, click=None, clock=time.monotonic, sleep=_sleep) -> bool:
    """H.I.F P 道具三选一：点第 index 个背包 → 等「受け取る」变亮 → 点它 → 等按钮消失。成功返回 True，点不动返回 False。"""
    from hiro.produce.ops import wait_change

    if not 0 <= index < len(PITEM_CENTERS):
        raise ValueError(f"Invalid PItem index: {index}")
    shoot = shoot or device.screenshot
    click = click or device.click
    kw = {"shoot": shoot, "clock": clock, "sleep": sleep, "use_signature": False}
    x, y = PITEM_CENTERS[index]
    img = shoot()
    base_val = _button_sv(img)[1]
    for attempt in range(PITEM_TRIES):
        if not acquire_lit(img, base_val):
            click(x, y)
            w = wait_change(img, done=lambda im: acquire_lit(im, base_val), timeout=PITEM_LIT_TIMEOUT, **kw)
            img = w.img
            if not w.changed:
                logger.info(
                    "P 道具：点第 %d 个背包 (%d, %d) 后 %.1fs「受け取る」没变亮（第 %d 次）",
                    index,
                    x,
                    y,
                    w.waited_s,
                    attempt + 1,
                )
                continue
        bx, by, bw, bh = PITEM_ACQUIRE_BTN
        click(bx + bw // 2, by + bh // 2)
        w = wait_change(img, roi=PITEM_ACQUIRE_BTN, timeout=PITEM_ACQUIRE_TIMEOUT, **kw)  # 按钮区变了 = 按钮消失 / 换页
        img = w.img
        if w.changed:
            logger.info("P 道具：已拿第 %d 个背包（%.1fs）", index, w.waited_s)
            return True
        logger.info("P 道具：点「受け取る」后 %.1fs 按钮没消失（第 %d 次）", w.waited_s, attempt + 1)
    logger.warning("P 道具：%d 次都没拿到第 %d 个背包，交回主循环", PITEM_TRIES, index)
    return False


# ---------------------------------------------------------------- 选饮料（差し入れ / 活動支給 等三选一，替换 KAA DrinkSelectContext）
DRINK_SELECT_BOXES = (
    (157, 820, 285, 948),
    (296, 820, 424, 948),
    (435, 820, 563, 948),
)  # 三瓶的位置（同 KAA POSTIONS，x1 y1 x2 y2）
DRINK_SELECT_MAX_TRIES = 8  # KAA 的提交循环没有上限；这里点这么多轮还是灰的「受け取る」就交回主循环


def drink_select_can_skip(img) -> bool:
    """有没有「受け取らない」（可以不拿）。同 KAA fetch_select_drink 的 can_skip。"""
    from hiro.vision.ui_templates import tpl

    return tpl("InProduce.TextDontClaim").exists(img)


def drink_select_commit(index: int | None, *, sleep=None) -> bool:
    """选第 index 瓶并「受け取る」；index=None 不拿（点「受け取らない」再点按钮）。同 KAA DrinkSelectContext.commit。返回是否做完。"""
    from hiro.vision.ocr import Box
    from hiro.vision.ui_templates import tpl

    sleep = sleep or _sleep
    if index is None:
        img = device.screenshot()
        skip = tpl("InProduce.TextDontClaim").find(img)
        if skip is None:
            # N192：点过「受け取らない」后「報酬スキップ」确认框盖上来，背景仍判成选饮料页又进来一次；原来抛异常（算进连续 10 次停机）。
            # 认不出就交回主循环按画面重新判（确认框由 on_pdrink_max_confirm 处理）
            logger.info("选饮料：不拿，但画面上没有「受け取らない」（多半是確認框盖住了），交回主循环")
            return False
        device.click(*skip.center)
        sleep(0.5)
        img = device.screenshot()
        btn = tpl("InProduce.ButtonDontClaim").find(img) or tpl("InProduce.AcquireBtnDisabled").find(img)
        if btn is not None:
            device.click(*btn.center)
        logger.debug("选饮料：不拿")
        return True
    if not 0 <= index < len(DRINK_SELECT_BOXES):
        raise ValueError(f"饮料下标 {index} 不对")
    target = Box(*DRINK_SELECT_BOXES[index])
    for _ in range(DRINK_SELECT_MAX_TRIES):
        device.click(*target.center)
        btn = tpl("InProduce.AcquireBtnDisabled").find(device.screenshot())
        if btn is None:
            return True
        sleep(0.5)
        device.click(*btn.center)
        sleep(2)
    logger.warning("选饮料：点第 %d 瓶 %d 轮「受け取る」还是灰的，交回主循环", index, DRINK_SELECT_MAX_TRIES)
    return False


# ---------------------------------------------------------------- 三选一选卡的提交（替换 KAA CardSelectContext.commit）
CARD_SELECT_MAX_TRIES = 8  # KAA 的循环没有上限


def card_select_commit(rect, *, sleep=None) -> bool:
    """点卡（字母框中心），「受け取る」还灰就点它再等 2 秒，直到按钮不再是灰的（同 KAA CardSelectContext.commit）。返回是否做完。"""
    from hiro.vision.ui_templates import tpl

    sleep = sleep or _sleep
    for _ in range(CARD_SELECT_MAX_TRIES):
        device.click(*rect.center)
        btn = tpl("InProduce.AcquireBtnDisabled").find(device.screenshot())
        if btn is None:
            return True
        sleep(0.5)
        device.click(*btn.center)
        sleep(2)
    logger.warning("选卡：点卡 %d 轮「受け取る」还是灰的，交回主循环", CARD_SELECT_MAX_TRIES)
    return False
