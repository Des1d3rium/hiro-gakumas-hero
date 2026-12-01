"""N149（12-02 Mac 探索第 16 张）：04:00 日切换回标题再进，「学マ水曜日」活动登录奖励送「学マ水曜日ガシャチケット」，
券名里的「ガシャ」命中购买字样，回首页流程一直「不点，等閉じる」，这页没有閉じる，240 s 后停机。
送的扭蛋券名（…ガシャチケット，OCR 常读成「…ガシャチケッ」）不算购买字样；「引く」「購入」「円」照旧拦。"""

from pathlib import Path

from hiro.vision import quick

import cv2
import pytest

FIX = Path(__file__).parent / "fixtures"
WED_TICKET = "quick/login-bonus-gakumas-wed-ticket-mac-20261202.png"
TEXTS = [
    "学マス",
    "毎週水曜日は学マスの日",
    "曜日叩",
    "開催期間:2026/12/0904:59まで",
    "学マ水曜日ガシャチケッ",
]  # rapidocr 实读


def test_gacha_ticket_name_is_not_a_purchase_word():
    assert not quick.has_purchase_words(TEXTS)
    assert not quick.has_purchase_words(["学マ水曜日ガシャチケット", "1"])
    assert quick.has_purchase_words(["ガシャチケットで10回引く"])  # 扭蛋页按钮照拦
    assert quick.has_purchase_words(["ガシャ", "1回"])
    assert quick.has_purchase_words(["ガシャチケット", "¥160円"])


def test_recover_to_home_taps_through_wed_ticket_bonus():
    f = FIX / WED_TICKET
    if not f.exists():
        pytest.skip(f"需要实机截图 {f}")
    from hiro.loop import date_change as dc

    img = cv2.imread(str(f))
    clicks, t = [], {"now": 0.0}
    boxes = [(s, 0.95, (100, 200 + 60 * i, 600, 240 + 60 * i)) for i, s in enumerate(TEXTS)]
    dc.recover_to_home(lambda: img, lambda x, y: clicks.append((x, y)), lambda im: boxes, lambda im: bool(clicks),
                       clock=lambda: t["now"], sleep=lambda s: t.__setitem__("now", t["now"] + s), timeout=10)  # fmt: skip
    assert clicks[:1] == [quick.LOGIN_BONUS_TAP]
