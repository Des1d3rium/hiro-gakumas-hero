# 部分逻辑基于 KAA（kotones-auto-assistant，GPL-3.0）的识别接口、主数据与界面模板
"""技能卡身份补全。

KAA 用卡面插图比对出卡牌 id，但插图与强化次数无关，返回的总是未强化版本。
强化卡的图标右上角有红色「+」，按红色像素数判断是否强化，再按 (id, upgradeCount) 查数据库得到正确的名称和效果。
"""

import json
import re
from functools import lru_cache
from pathlib import Path

from hiro import master
from hiro.vision.ocr import Box as Rect  # 框：x1 y1 x2 y2 / w / h（OCR 文字框、模板命中、字母框同一种）

import cv2
import numpy as np
from cv2.typing import MatLike

UPGRADE_RED_MIN = 20  # 实测：强化 55–62，未强化 0–1
# 红色占满检测框的比例上限：「+」只占一小块（选卡框 52–97 / 3300 px）；卡面本身偏红（DMM dmm1m 本战 ノートの端の決意 的肤色手，
# 921 px、28%）时红色是插图不是「+」，改看高饱和红（「+」S≥150 有 40–54 px，肤色 0），至少 UPGRADE_RED_MIN 个才算强化
UPGRADE_RED_MAX_FRAC = 0.25
UPGRADE_PLUS_SAT = 150
# 选卡弹窗里的「+」（红黄十字带白边）小图，透明处不比（那里是卡面，什么颜色都有）；和它左上角相对类别字母框（中心 x、上边 y）的位置，
# 单位 720x1280 的像素
PLUS_TEMPLATE = Path(__file__).with_name("templates") / "card_plus.png"
PLUS_AT = (32, -61)
PLUS_ROWS = 20  # 只比上面这些行：下面那一截有时被效果图标盖住
PLUS_SLACK = 5  # 图标弹跳 / 字母框差几个像素：四周多找这么多
# 相似度下限（归一化，整体压暗 / 发白不影响）。本机选卡截图和连拍实测：真「+」145 张最低 0.87（缩到 547 宽再放大 0.86、JPEG 50 0.74），
# 贴到全部 2286 张卡面上最低 0.89；没有「+」的 219 张和全部卡面最高 0.46
PLUS_MIN_SCORE = 0.6


def red_mask(img: MatLike) -> np.ndarray:
    """「+」标记的红色。饱和度/亮度下限放宽到 60/90，压暗的不可用卡上的「+」也能检出
    （实测：亮卡 strict 117–124 / loose 146–154，灰卡 strict 0 / loose 149，未强化 0 / 0）。"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (0, 60, 90), (10, 255, 255)) | cv2.inRange(hsv, (170, 60, 90), (180, 255, 255))


def dialog_card_upgraded(img: MatLike, letter: Rect) -> tuple[bool, int]:
    """选卡弹窗中的卡：letter 为卡图标底部的类型字母框（KAA fetch_cards 返回的 rect）。返回 (是否强化, 检测框里的红色像素数)。

    按「+」的样子认，红色像素数只留着看日志：数红色时，粉色 / 红色的卡面会误判成强化（全部卡面约三分之一，
    12-25 选拔 始まりの笑顔 的粉色嘴 307 px）。"""
    cx, top = letter.x1 + letter.w // 2, letter.y1
    red = int(np.count_nonzero(red_mask(img[top - 110 : top - 50, cx + 2 : cx + 57]))) if top >= 110 else 0
    tpl, mask = _plus_template()
    h, w = tpl.shape[:2]
    x, y = cx + PLUS_AT[0] - PLUS_SLACK, top + PLUS_AT[1] - PLUS_SLACK
    around = img[max(0, y) : max(0, y + h + 2 * PLUS_SLACK), max(0, x) : max(0, x + w + 2 * PLUS_SLACK)]
    if around.shape[0] < h or around.shape[1] < w:
        return False, red  # 字母框认在画面边上：不是卡
    score = cv2.matchTemplate(around.astype(np.float32), tpl, cv2.TM_CCOEFF_NORMED, mask=mask)
    # 一片纯色时归一化的分母是 0，会给出 inf / 超过 1 的数
    score = np.where(np.isfinite(score) & (np.abs(score) <= 1.01), score, 0)
    return bool(score.max() >= PLUS_MIN_SCORE), red


@lru_cache(maxsize=1)
def _plus_template() -> tuple[np.ndarray, np.ndarray]:
    """(「+」小图, 要比的像素)，都是 float32 三通道。"""
    img = cv2.imdecode(np.fromfile(str(PLUS_TEMPLATE), np.uint8), cv2.IMREAD_UNCHANGED)[:PLUS_ROWS].astype(np.float32)
    return img[..., :3].copy(), np.repeat((img[..., 3:] > 0).astype(np.float32), 3, axis=2)


def hand_card_upgraded(img: MatLike, letter: Rect) -> tuple[bool, int]:
    """出牌画面手牌：红色「+」位于费用心形上方，相对卡名首字母框 x+65..95、y-55..-28（720x1280）。"""
    cx, top = letter.x1 + letter.w // 2, letter.y1
    return _upgraded(img, (slice(top - 55, top - 28), slice(cx + 65, cx + 95)))


def _upgraded(img: MatLike, box: tuple[slice, slice]) -> tuple[bool, int]:
    """检测框里的红色「+」：红色像素够数、又没把框占满（占满 = 卡面插图偏红，改数高饱和红）。返回 (是否强化, 红色像素数)。"""
    roi = red_mask(img[box])
    pixels = int(np.count_nonzero(roi))
    if pixels < UPGRADE_RED_MIN:
        return False, pixels
    if pixels <= UPGRADE_RED_MAX_FRAC * roi.size:
        return True, pixels
    sat = cv2.cvtColor(img[box], cv2.COLOR_BGR2HSV)[..., 1]
    return int(np.count_nonzero((roi > 0) & (sat >= UPGRADE_PLUS_SAT))) >= UPGRADE_RED_MIN, pixels


@lru_cache(maxsize=512)
def card_version(card_id: str, upgrade_count: int) -> master.Card | None:
    return master.card(card_id, upgrade_count)


def full_text(card: master.Card) -> str:
    """卡牌完整描述（含使用条件、开局入手、レッスン中1回等），与游戏内卡牌详情一致。

    KAA 的 effect_display_text 只拼接各出牌效果的说明，会丢掉卡牌级的条件与属性。
    这里按 produce_descriptions 片段的来源效果 id 分行；只带触发 id 的片段（条件）并入其后的效果行。
    """
    try:
        parts = json.loads(card.produce_descriptions or "[]")
    except json.JSONDecodeError:
        return card.effect_display_text
    lines, buf, buf_effect, buf_plain = [], "", None, False

    def flush():
        nonlocal buf, buf_effect, buf_plain
        if buf:
            lines.append(buf)
        buf, buf_effect, buf_plain = "", None, False

    for item in parts:
        text = re.sub(r"</?nobr>", "", item.get("text") or "")
        effect = item.get("originProduceExamEffectId")
        trigger = item.get("originProduceExamTriggerId")
        if (
            item.get("produceDescriptionType") == "ProduceDescriptionType_ProduceDescription"
            and not effect
            and not trigger
        ):
            flush()  # 独立标签：重複不可、レッスン中1回
            lines.append(text)
            continue
        if effect and ((buf_effect and effect != buf_effect) or buf_plain):
            flush()  # 新效果开始；或前面是不挂效果的前缀（消耗、开局入手）
        if effect:
            buf_effect = effect
        elif not trigger and not buf_effect and text.strip():
            buf_plain = True
        if trigger and buf_plain:
            flush()  # 消耗前缀之后的条件另起一行
        if trigger:
            buf_plain = False  # 条件并入其后的效果行
        buf += text
        if trigger and buf.endswith("使用可"):
            flush()  # 出牌条件（〜の場合、使用可）单独一行
    if buf:
        lines.append(buf)
    return "\n".join(line.strip() for line in lines if line.strip()) or card.effect_display_text


def card_summary(card: master.Card | None, *, upgraded: bool | None = None) -> dict | None:
    """卡牌字段；upgraded=True 时换成 +1 版本（选卡/手牌里看不出 ++ 以上，按 +1 处理）。"""
    if card is None:
        return None
    if upgraded:
        card = card_version(card._id, 1) or card
    return {
        "name": card.name,
        "card_id": card._id,
        "upgrade": card.upgrade_count or 0,
        "plan": card.plan_type,
        "category": card.category,
        "rarity": card.rarity,
        "genki_cost": card.stamina or None,
        "hp_cost": card.force_stamina or None,
        "extra_cost": {"type": card.cost_type, "value": card.cost_value} if card.cost_value else None,
        "effect": full_text(card),
    }
