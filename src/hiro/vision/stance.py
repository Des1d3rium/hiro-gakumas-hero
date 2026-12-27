"""考试画面的架势（指針）、段数、全力値（只有 アノマリー 有）。

状态栏第一格固定是架势：強気（橙）/ 温存、のんびり（青）/ 全力（紫）/ 没有架势（半透明，「指針解除」的箭头图标）；
段数写在菱形右下角（全力 只有一段，不写）；菱形右边是全力値那一条（灰星 + 数字，数字后面的饼图是到 10 的进度）。
状态栏的读法（status.py）只认蓝底 / 红底的图标，強気 会落到卡面比对里认成卡牌效果，所以架势单独读：
- 图标：只在五个图标里选。用三个通道的最小值（白字高、任何底色都低）做相关，白色背景上也分得开；
- 数字：整串和游戏字体渲染的 0–99 比。饼图的边、圆角和数字贴在一起，按连通域切字会切坏。
11-30 到 12-22 的 2937 张考试帧：架势图标 ≥ 0.70、领先 ≥ 0.24；别的流派的第一格 ≤ 0.61、领先 ≤ 0.22。
"""

from functools import lru_cache

from hiro.vision import assets
from hiro.vision.status import ICON_PREFIX, SLOT_HALF, SLOT_X, SLOT_Y0

import cv2
import numpy as np
from cv2.typing import MatLike

# 图标键 → 架势名（和 UIObs / 引擎的 ExamIdolStatusType 一致；没有架势是 None）
STANCE_KEYS = {
    "examconcentration": "Concentration",
    "exampreservation": "Preservation",
    "examoverpreservation": "OverPreservation",
    "examfullpower": "FullPower",
    "examstancereset": None,
}
STEPPED = ("Concentration", "Preservation")  # 画面上写段数的架势；其余固定一段
EFFECT_TYPE = {
    "examconcentration": ("ProduceExamEffectType_ExamConcentration", "強気"),
    "exampreservation": ("ProduceExamEffectType_ExamPreservation", "温存"),
    "examoverpreservation": ("ProduceExamEffectType_ExamOverPreservation", "のんびり"),
    "examfullpower": ("ProduceExamEffectType_ExamFullPower", "全力"),
    "examstancereset": ("ProduceExamEffectType_ExamStanceReset", "指針解除"),
}
ICON_SIZES = (34, 36, 38, 40, 42)
STAR_SIZES = (26, 28, 30, 32, 34)
# 只凭图标就认；有全力値那一条时图标的要求低一点（背景发白、特效半遮）
ICON_MIN, ICON_MARGIN = 0.66, 0.23
ICON_MIN_BAR, ICON_MARGIN_BAR = 0.6, 0.15
BAR_MIN = 0.75  # 灰星：真的 0.76 以上（动画盖住时更低，这时靠图标），别的流派的背景 ≤ 0.71

STAR_BOX = (79, 240, 123, 283)  # x1, y1, x2, y2（720 宽）
POINT_BOX = (119, 246, 164, 277)
POINT_CENTER = (141, 261)
POINT_JITTER = 3
POINT_HEIGHTS = (14, 15, 16, 17, 18)  # 数字变化时会放大一下
POINT_SPACING = 0.04  # 游戏里两位数的字距比字体缺省的宽（占字号的比例）；不加时 34 和 54 分不开
POINT_MIN, POINT_MARGIN = 0.8, 0.02
STEP_BOX = (56, 262, 84, 294)
STEP_HEIGHTS = (13, 14, 15, 16)
STEP_MIN, STEP_MARGIN = 0.6, 0.12
REGION = (8, 225, 170, 305)  # 上面这些框的外框，区域缓存用


def _box(img: MatLike, box: tuple[int, int, int, int]) -> MatLike:
    x1, y1, x2, y2 = box
    return img[y1:y2, x1:x2]


@lru_cache(maxsize=1)
def _icons() -> tuple[dict[str, list[np.ndarray]], list[np.ndarray]]:
    """(架势图标键 → 多尺度模板, 灰星模板)。缺任何一个图标都返回空：少一个候选会认成别的架势。"""
    folder = assets.icon_dir("status")
    if folder is None:
        return {}, []

    def load(key: str, sizes: tuple[int, ...]) -> list[np.ndarray]:
        path = folder / f"{ICON_PREFIX}{key}.png"
        icon = cv2.imread(str(path), cv2.IMREAD_UNCHANGED) if path.is_file() else None
        if icon is None or icon.ndim != 3 or icon.shape[2] != 4:
            return []
        return [cv2.resize(icon[:, :, 3], (s, s), interpolation=cv2.INTER_AREA).astype(np.float32) for s in sizes]

    icons = {k: load(k, ICON_SIZES) for k in STANCE_KEYS}
    star = load("examfullpowerpoint", STAR_SIZES)
    return (icons, star) if star and all(icons.values()) else ({}, [])


def _render(text: str, height: int) -> np.ndarray:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore[import-not-found]  # 渲染模板时才用，同 digits._templates

    size, pad = 200, 3
    font = ImageFont.truetype(str(assets.font_path()), size)
    im = Image.new("L", (600, 300), 0)
    draw, x = ImageDraw.Draw(im), 60.0
    for ch in text:
        draw.text((x, 30), ch, font=font, fill=255)
        x += font.getlength(ch) + POINT_SPACING * size
    a = np.array(im)
    ys, xs = np.where(a > 127)
    a = a[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    a = cv2.resize(a, (max(1, round(a.shape[1] * height / a.shape[0])), height), interpolation=cv2.INTER_AREA)
    return np.pad(a, pad).astype(np.float32)


@lru_cache(maxsize=1)
def _point_templates() -> list[tuple[int, np.ndarray]]:
    return [(n, _render(str(n), h)) for n in range(100) for h in POINT_HEIGHTS]


@lru_cache(maxsize=1)
def _step_templates() -> list[tuple[int, np.ndarray, np.ndarray]]:
    """(段数, 字形, 只比字和描边的掩码)：段数直接压在背景上，描边以外的不比。"""
    out = []
    for n in (1, 2):
        for h in STEP_HEIGHTS:
            t = _render(str(n), h)
            out.append((n, t, cv2.dilate((t > 60).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)))
    return out


def _peak(area: np.ndarray, templates: list[np.ndarray]) -> float:
    return max(float(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED).max()) for t in templates)


def _pick(scores: dict, low: float, margin: float):
    """分数够、又比第二名高出 margin 的那一个；否则 None（没把握不猜）。"""
    (best, key), (second, _) = sorted(((s, k) for k, s in scores.items()), reverse=True)[:2]
    return key if best >= low and best - second >= margin else None


def _read_points(img: MatLike) -> int | None:
    area = np.clip((_box(img, POINT_BOX).min(2).astype(np.float32) - 150) * (255 / 80), 0, 255)
    cx, cy = POINT_CENTER[0] - POINT_BOX[0], POINT_CENTER[1] - POINT_BOX[1]
    scores: dict[int, float] = {}
    for n, t in _point_templates():
        x, y = round(cx - t.shape[1] / 2), round(cy - t.shape[0] / 2)
        near = area[
            max(0, y - POINT_JITTER) : y + t.shape[0] + POINT_JITTER,
            max(0, x - POINT_JITTER) : x + t.shape[1] + POINT_JITTER,
        ]
        if near.shape[0] >= t.shape[0] and near.shape[1] >= t.shape[1]:
            scores[n] = max(scores.get(n, -1.0), _peak(near, [t]))
    return _pick(scores, POINT_MIN, POINT_MARGIN)


def _read_step(img: MatLike) -> int | None:
    area = cv2.cvtColor(_box(img, STEP_BOX), cv2.COLOR_BGR2GRAY).astype(np.float32)
    scores: dict[int, float] = {}
    for n, t, mask in _step_templates():
        r = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED, mask=mask)
        r = r[np.isfinite(r)]  # 纯色背景上分母为 0
        if r.size:
            scores[n] = max(scores.get(n, -1.0), float(r.max()))
    return _pick(scores, STEP_MIN, STEP_MARGIN) if len(scores) == 2 else None


def read_stance(img: MatLike) -> dict | None:
    """{type, step, full_power_point, key, score}；不是 アノマリー（没有全力値那一条、第一格也不是架势图标）返回 None。
    没有架势是 type=None、step=0；有全力値那一条但架势没读到是 type=None、step=None。段数 / 全力値没把握时给 None，不猜。"""
    icons, star = _icons()
    if not icons or img.shape[0] < REGION[3] or img.shape[1] < REGION[2]:
        return None
    gray = cv2.cvtColor(_box(img, STAR_BOX), cv2.COLOR_BGR2GRAY).astype(np.float32)
    bar = _peak(gray, star) >= BAR_MIN
    r = SLOT_HALF - 3
    patch = img[SLOT_Y0 - r : SLOT_Y0 + r, SLOT_X - r : SLOT_X + r].min(2).astype(np.float32)
    scores = {k: _peak(patch, ts) for k, ts in icons.items()}
    key = _pick(scores, *((ICON_MIN_BAR, ICON_MARGIN_BAR) if bar else (ICON_MIN, ICON_MARGIN)))
    if key is None and not bar:
        return None
    has_font = assets.font_path() is not None
    name = STANCE_KEYS[key] if key else None
    if key is None:
        step = None
    elif name is None:
        step = 0
    elif name in STEPPED:
        step = _read_step(img) if has_font else None
    else:
        step = 1
    return {
        "type": name,
        "step": step,
        "full_power_point": _read_points(img) if has_font else None,
        "key": key,
        "score": round(scores[key], 3) if key else None,
    }


def merge_slot(statuses: list[dict], stance: dict | None) -> list[dict]:
    """状态栏第一格换成架势的读数（状态栏自己把 強気 认成卡牌效果、全力 的数值读成 0）。不是 アノマリー 时原样返回；
    是 アノマリー 但图标没读到时去掉这一格：留着状态栏配的卡牌效果会被当成持续效果记上。"""
    if stance is None:
        return statuses
    rest = [e for e in statuses if e.get("slot") != 0]
    if stance["key"] is None:
        return rest
    etype, name = EFFECT_TYPE[stance["key"]]
    entry = {"slot": 0, "kind": "status", "key": stance["key"], "type": etype, "name": name,
             "score": stance["score"], "value": stance["step"], "unit": None}  # fmt: skip
    if stance["type"] is None:
        entry["inactive"] = True
    return [entry, *rest]
