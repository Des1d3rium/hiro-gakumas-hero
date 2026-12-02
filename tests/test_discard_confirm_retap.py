"""N155（12-02 Windows 花海咲季 job 20261202-171120-439c）：饮料满要丢一瓶，点「廃棄確認」的「はい」后 3 秒框没关——DMM 第一下
点击没被接收；没配真实鼠标时 tap_confirmed 不再点，直接报「先丢再领没完成」停机。现在框和「はい」都还在就补点，最多
CONFIRM_RETAPS 次；框已经变了就不补点。"""

from hiro.contracts.action import Action
from hiro.produce import drink_swap
from hiro.produce.ops import Run

import numpy as np

YES = (521, 1161)


class Game:
    """bar → detail（捨てる）→ confirm（はい）→ closed；ignore 次数内点「はい」不生效。"""

    def __init__(self, ignore=1):
        self.state, self.ignore, self.taps, self.t = "bar", ignore, [], 0.0

    def shoot(self):
        return np.zeros((1280, 720, 3), np.uint8)

    def click(self, x, y):
        self.taps.append((x, y))
        if self.state == "bar":
            self.state = "detail"
        elif self.state == "detail" and (x, y) == (606, 890):
            self.state = "confirm"
        elif self.state == "confirm" and (x, y) == YES:
            if self.ignore:
                self.ignore -= 1
            else:
                self.state = "closed"

    def ocr(self, img):
        b = lambda t, x, y: (t, 1.0, (x - 30, y - 15, x + 30, y + 15))  # noqa: E731
        return {"detail": [b("Pドリンク詳細", 150, 560), b("捨てる", 606, 890)],
                "confirm": [b("Pドリンク詳細", 150, 560), b("廃棄確認", 120, 970), b("いいえ", 240, 1161), b("はい", *YES)],
                }.get(self.state, [])  # fmt: skip

    def clock(self):
        self.t += 0.5
        return self.t


def _run(g, monkeypatch):
    monkeypatch.setattr(drink_swap, "slot_empty", lambda img, c: False)
    monkeypatch.setattr(drink_swap, "occupied", lambda img, slots=None: 3 if g.state == "closed" else 4)
    monkeypatch.setattr(drink_swap, "bar_center", lambda i, slots=None: (100, 1200))
    return Run(
        Action.activate_effect(1),
        "SELECT_DRINK",
        g.shoot,
        g.click,
        g.clock,
        lambda s: None,
        label="饮料替换",
        ocr=g.ocr,
    )


def test_first_yes_ignored_retaps_and_succeeds(monkeypatch):
    g = Game(ignore=1)
    assert drink_swap.discard_owned(_run(g, monkeypatch), 0) is None
    assert g.taps.count(YES) == 2 and g.state == "closed"


def test_gives_up_after_retap_limit(monkeypatch):
    g = Game(ignore=99)
    err = drink_swap.discard_owned(_run(g, monkeypatch), 0)
    assert err and "弹窗没关" in err and f"补点 {drink_swap.CONFIRM_RETAPS} 次" in err
    assert g.taps.count(YES) == 1 + drink_swap.CONFIRM_RETAPS
