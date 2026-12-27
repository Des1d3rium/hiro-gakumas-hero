"""12-24 H.I.F 选拔（千奈，第 1 回合）：打出「レスポンスの基本+」弹「保留へ移動」选卡框，手牌只剩 1 张可选，考试停机。

- 标题气泡是半透明的，H.I.F 考试顶部的蓝 / 橙底色会透上来，标题又比「移動」长：原来的像素预检（整块里近白的占比 ≥ 0.7）
  只有 0.65，没去读字就判成不是移动页；
- 只有 1 张候选时量不出列距，卡格按「所持スキルカード」一览的尺寸算，那张卡被当成滚出视口丢掉，候选是空的；
- 停在这个框上续跑，不知道是哪张牌触发的，要按标题认目的地。"""

from types import SimpleNamespace as NS

import numpy as np
import pytest

pytest.importorskip("cv2")
pytest.importorskip("hiro.brain.battle")

import hiro.exec.exam as ex  # noqa: E402
from hiro.contracts import Action, ActionKind, Decision  # noqa: E402
from hiro.vision import card_move as cm  # noqa: E402
from hiro.vision import deck  # noqa: E402

SPEECH = "p_card-03-act-0_048"  # スピーチの基本
BLUE, ORANGE, BLACK = (255, 110, 0), (0, 110, 255), (0, 0, 0)  # BGR，考试顶部 HUD


def _exam(left=BLUE, right=ORANGE):
    img = np.full((1280, 720, 3), 90, np.uint8)
    img[:95, :222] = left
    img[:95, 222:345] = right
    return img


def _dialog(left=BLUE, right=ORANGE, text_x=(65, 200)):
    """半透明白气泡（约 84% 白，透色后饱和度约 40，和实机帧一致；y 28–83、右端 285）+ 标题笔画（y 43–70，隔 2 列一笔）。"""
    img = _exam(left, right)
    img[28:84, :280] = (img[28:84, :280] * 0.16 + 255 * 0.84).astype(np.uint8)
    for x in range(text_x[0], text_x[1], 5):
        img[43:70, x : x + 2] = 95
    return img


@pytest.mark.parametrize(("left", "right"), [(BLUE, ORANGE), (ORANGE, BLUE), (BLACK, BLACK)])
@pytest.mark.parametrize("text_x", [(65, 118), (65, 200)], ids=["移動", "保留へ移動"])
def test_translucent_title_bubble(left, right, text_x):
    assert cm.bubble(_dialog(left, right, text_x))


@pytest.mark.parametrize("img", [_exam(), _exam(ORANGE, BLUE), _exam((235, 200, 150), (150, 200, 235))])
def test_exam_hud_is_not_bubble(img):
    assert not cm.bubble(img)


def test_hold_move_title_is_read(monkeypatch):
    monkeypatch.setattr(cm, "_band_text", lambda img, band: "保留へ移動" if band == cm.TITLE_BAND else "移動")
    assert cm.is_card_move(_dialog())


ONE = [(132, 498)]  # 唯一候选的类别字母
BEHIND = (352, 1083)  # 框后面压暗的手牌字母（12-24 实机 0.776，离模板阈值 0.8 很近），误命中时两个 x 相差 220


def _one_card(monkeypatch, marks):
    monkeypatch.setattr(deck, "_marks", lambda img, region: marks)
    monkeypatch.setattr(deck, "match_grid_card", lambda crop: NS(_id=SPEECH, name="スピーチの基本"))
    monkeypatch.setattr(deck, "_plus", lambda look: 0)
    monkeypatch.setattr(deck, "_clamp_upgrade", lambda cid, up: up)
    monkeypatch.setattr(deck, "_customized", lambda look: False)


@pytest.mark.parametrize("marks", [ONE, [*ONE, BEHIND]], ids=["one", "with-hand-behind"])
def test_single_candidate_is_read(monkeypatch, marks):
    import hiro.vision.ocr as ocr

    _one_card(monkeypatch, marks)
    monkeypatch.setattr(ocr, "ocr_boxes", lambda img, *a, **k: [])
    img = np.full((1280, 720, 3), 220, np.uint8)
    cards = deck.read_card_dialog(img, deck.REMOVAL_GRID, geometry="dialog")["cards"]
    assert [(c["card_id"], c["rect"]) for c in cards] == [(SPEECH, (81, 398, 118, 118))]


HOLD = {"what": "レスポンスの基本+", "dest": "hold", "count": 1}


@pytest.mark.parametrize("marks", [ONE, [*ONE, BEHIND]], ids=["one", "with-hand-behind"])
@pytest.mark.parametrize("src", [HOLD, None], ids=["just-played", "resumed"])
def test_exam_loop_moves_single_card_to_hold(monkeypatch, src, marks):
    """整条路：认出「保留へ移動」→ 读到唯一的候选 → 点它、核对选中 → 点「移動」→ 框消失。
    停机后停在这个框上续跑时不知道是哪张牌触发的（move_src 空），目的地按标题认。"""
    import hiro.vision.ocr as ocr

    _one_card(monkeypatch, marks)
    none, sel, after = _dialog(), _dialog(), _exam()
    monkeypatch.setattr(cm, "_band_text", lambda img, band: "保留へ移動" if band == cm.TITLE_BAND else "移動")
    monkeypatch.setattr(ocr, "ocr_boxes", lambda img, *a, **k: [])
    monkeypatch.setattr(deck, "_cursor_px", lambda hsv, rect: 10**6 if clicks else 0)
    monkeypatch.setattr(ex, "_comm_error_dialog", lambda img: False)
    monkeypatch.setattr(ex, "_forced_title_dialog", lambda img: False)
    monkeypatch.setattr(ex, "_deck_list_open", lambda img: False)
    monkeypatch.setattr(ex, "tpl", lambda name: NS(exists=lambda img: name == "InProduce.IconTitleSkillCardMove"))
    monkeypatch.setattr(ex, "find_text", lambda *a, **k: NS(rect=NS(center=NS(x=360, y=1158))))
    monkeypatch.setattr(ex.ops, "wait_stable", lambda **kw: None)
    monkeypatch.setattr(ex, "sleep", lambda s: None)
    clicks, seen = [], []
    monkeypatch.setattr(
        ex,
        "device",
        NS(screenshot=lambda: (none, sel, after)[len(clicks)], click=lambda x, y: clicks.append((x, y))),
    )

    def decide(page, state):
        seen.append((page, state.page_fields["destination"], [c["card_id"] for c in state.page_fields["candidates"]]))
        return Decision(
            Action(ActionKind.ACTIVATE_EFFECT, {"pick_indexes": [0]}), "选", "rule", 0.8, decider="card_move"
        )

    monkeypatch.setattr(
        ex, "_RUN", {"session": None, "saved": set(), "deciders": NS(decide=decide), "brain": None, "move_src": src}
    )
    assert ex._handle_dialogs(none) is True
    assert seen == [("EXAM_CARD_MOVE", "hold", [SPEECH])]
    assert clicks == [(140, 457), (360, 1158)]


def test_plain_move_title_without_source_still_stops(monkeypatch):
    """标题只写「移動」、又不知道来源：目的地认不出，照旧停下，一下都不点。"""
    import hiro.vision.ocr as ocr

    _one_card(monkeypatch, ONE)
    monkeypatch.setattr(ocr, "ocr_boxes", lambda img, *a, **k: [])
    monkeypatch.setattr(cm, "_band_text", lambda img, band: "移動")
    clicks = []
    img = _dialog(text_x=(65, 118))
    monkeypatch.setattr(ex, "device", NS(screenshot=lambda: img, click=lambda x, y: clicks.append((x, y))))
    monkeypatch.setattr(
        ex, "_RUN", {"session": None, "saved": set(), "deciders": None, "brain": None, "move_src": None}
    )
    with pytest.raises(ex.ResumeBlocked, match="不知道移到哪里"):
        ex._card_move_page(img)
    assert clicks == []


@pytest.mark.parametrize(("footer", "count"), [("移動", 1), ("キャンセル0/2移動", 2)])
def test_resumed_hold_move_with_several_candidates(monkeypatch, footer, count):
    """来源丢了、候选不止 1 张：去处按标题，张数按底栏「k/N」，没有就是 1 张，交给决策。"""
    import hiro.vision.ocr as ocr

    _one_card(monkeypatch, [*ONE, (279, 498)])
    monkeypatch.setattr(ocr, "ocr_boxes", lambda img, *a, **k: [])
    monkeypatch.setattr(cm, "_band_text", lambda img, band: "保留へ移動" if band == cm.TITLE_BAND else footer)
    clicks, seen = [], []
    img = _dialog()
    monkeypatch.setattr(ex, "device", NS(screenshot=lambda: img, click=lambda x, y: clicks.append((x, y))))

    def decide(page, state):
        pf = state.page_fields
        seen.append((pf["destination"], pf["count"], len(pf["candidates"])))
        return Decision(Action.ui(ActionKind.WAIT, why="看到就够了"), "停", "fallback", 0.1, decider="card_move")

    monkeypatch.setattr(
        ex, "_RUN", {"session": None, "saved": set(), "deciders": NS(decide=decide), "brain": None, "move_src": None}
    )
    with pytest.raises(ex.ResumeBlocked, match="选不出来"):
        ex._card_move_page(img)
    assert seen == [("hold", count, 2)] and clicks == []
