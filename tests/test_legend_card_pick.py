"""初 LEGEND 中間後「SELECT 獲得」（11-28 DMM）：几张 SSR 里按选卡决策选一张，核对选中再点「獲得」；对不上就停，不选第一个。"""

from types import SimpleNamespace as NS

from hiro.contracts import Action, ActionKind, Decision

import pytest

pytestmark = pytest.mark.synthetic

CARDS = [
    {
        "card_id": f"p_card-01-men-100_00{i}",
        "name": n,
        "upgrade": 0,
        "rect": (50 + 160 * (i % 4), 408 + 160 * (i // 4), 141, 141),
    }
    for i, n in enumerate(["完全無欠", "最高傑作", "王者の風格", "舞台の支配者", "天下無双"])
]


def _core(monkeypatch, pick: int, select_reads, stuck: bool = False):
    import hiro.produce.hif as hif
    import hiro.vision.deck as deck
    import hiro.vision.ocr as ocr

    clicks, recorded, stops = [], [], []
    reads = iter(select_reads)
    state = {"selected": None, "acquired": False}

    def read_card_dialog(img, *a, **k):
        cards = [{**c, "row": k // 4, "col": k % 4} for k, c in enumerate(CARDS)]
        return {"cards": cards, "selected_card": state["selected"]}

    def click(x, y):
        clicks.append((x, y))
        if y < 1100:  # 点卡：选中按 select_reads 给
            state["selected"] = next(reads, None)
        else:  # 点「獲得」：页面换掉（stuck 时没换）
            state["selected"] = None
            state["acquired"] = not stuck

    monkeypatch.setattr(deck, "read_card_dialog", read_card_dialog)
    button = [NS(text="SELECT 獲得", rect=NS(center=NS(x=380, y=1160)))]
    monkeypatch.setattr(ocr, "screen_texts", lambda img: [] if state["acquired"] else button)
    monkeypatch.setattr(hif, "device", NS(screenshot=lambda: None, click=click))
    monkeypatch.setattr(hif, "sleep", lambda s: None)
    core = hif.HifCore.__new__(hif.HifCore)
    core.s = NS(observe=lambda **k: "obs", state=NS(page_fields={"candidates": [1]}), recover=lambda *a: None,
                record=lambda *a, **k: recorded.append(k))  # fmt: skip
    core.deciders = NS(
        decide=lambda page, st, **kw: Decision(
            Action(ActionKind.ACTIVATE_EFFECT, {"pick_indexes": [pick]}), "选它", "rule", 0.9
        ),
        picked_musts=set(),
    )
    core.rec = NS(log=lambda *a, **k: None)
    core._note_fallback = lambda *a: None
    core._pick_index = lambda d, n, default: d.action.args["pick_indexes"][0]

    class Stop(Exception):
        pass

    def stop(*a, **k):
        stops.append(a)
        raise Stop(a)

    core._stop = stop
    return core, clicks, recorded, stops, Stop


def test_picks_decided_card_then_taps_acquire(monkeypatch):
    core, clicks, recorded, stops, _ = _core(monkeypatch, 4, [CARDS[4]])
    core.on_legend_card_pick()
    x, y, w, h = CARDS[4]["rect"]
    assert clicks == [(x + w // 2, y + h // 2), (380, 1160)] and not stops
    assert recorded and recorded[0]["execution"].ok
    assert core.deciders.picked_musts == {CARDS[4]["card_id"]}


def test_acquire_not_confirmed_when_button_still_there(monkeypatch):
    """点了「獲得」后选中卡读不到、但按钮还在：不算领到，不记进已有卡（CodeRabbit #211）。"""
    import hiro.produce.hif as hif

    monkeypatch.setattr(hif.HifCore, "LEGEND_PICK_WAIT", 0.05)
    core, _clicks, recorded, stops, _ = _core(monkeypatch, 4, [CARDS[4]], stuck=True)
    core.on_legend_card_pick()
    assert not stops and recorded and not recorded[0]["execution"].ok
    assert core.deciders.picked_musts == set()


def test_wrong_selection_stops_without_acquiring(monkeypatch):
    core, clicks, _recorded, stops, Stop = _core(monkeypatch, 4, [CARDS[0], CARDS[0]])
    with pytest.raises(Stop):
        core.on_legend_card_pick()
    assert stops and all(y < 1100 for _x, y in clicks)  # 没点「獲得」


def test_page_recognized_from_texts(monkeypatch):
    import hiro.vision.pages as pg

    import numpy as np

    boxes = [("SELECT 獲得", (7, 32, 125, 75)), ("選択されていません", (250, 220, 470, 260)), ("SELECT", (247, 1148, 294, 1169)),
             ("獲得", (352, 1143, 410, 1176))]  # fmt: skip
    monkeypatch.setattr(pg, "read_dialog", lambda img: None)
    monkeypatch.setattr(pg, "_texts", lambda img: boxes)
    monkeypatch.setattr("hiro.vision.tower.tower_page", lambda img, b: None)
    assert pg._classify_page(np.zeros((1280, 720, 3), np.uint8))[0] == "LEGEND_CARD_PICK"
