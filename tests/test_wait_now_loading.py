"""N293（12-09 Mac 账号 2 一键全收集 5d09）：扫完偶像卡点首页，游戏在普通读取页（NOW LOADING，没有下载百分比），
扫支援卡进编成菜单只等约 6 秒就「游戏不在首页，也没能自己退回首页」。N288 只等「データダウンロード中」；现在读取页也等
（共用同一份额度；没有百分比时不动 STALL_POLLS 次就放弃，交回原来的报错）。"""

from pathlib import Path

from hiro.produce import download_wait as dw
from hiro.produce import formation_menu as fm

import pytest

FIX = Path(__file__).with_name("fixtures")
LOADING = [("NoW LOAdING..", (540, 1215, 700, 1245))]
MENU = [("MENU", (0, 0, 10, 10))]


def test_now_loading_is_loading_not_download():
    texts = [t for t, _ in LOADING]
    assert dw.is_loading(texts) and not dw.is_download(texts)
    assert dw.is_loading(["データダウンロード中", "12.53%"])
    assert not dw.is_loading(["ホーム", "コンテスト"])


def test_real_now_loading_frame():
    p = FIX / "pages" / "now-loading-after-idol-scan-mac-20261209.jpg"
    if not p.exists():
        pytest.skip(f"没有 {p.name}")
    from hiro.vision.ocr import screen_texts

    import cv2

    texts = [t.text for t in screen_texts(cv2.imread(str(p)))]
    assert dw.is_loading(texts)


class Dev:
    def __init__(self, screens):
        self.screens, self.i, self.clicks, self.sleeps = screens, -1, [], []

    def shoot(self):
        self.i = min(self.i + 1, len(self.screens) - 1)
        return self.i

    def ocr(self, img):
        return [(t, 1.0, b) for t, b in self.screens[img]]

    def click(self, x, y):
        self.clicks.append((x, y))

    def sleep(self, s):
        self.sleeps.append(s)

    def snap(self, img, tag):
        pass


def test_menu_waits_through_now_loading(monkeypatch):
    monkeypatch.setattr(
        fm, "read_menu", lambda img, texts: {"mode": "hif"} if any(t == "MENU" for t, _ in texts) else None
    )
    dev = Dev([LOADING] * 8 + [MENU])  # 8 拍读取页（约 24 秒）后到编成页
    assert fm.Menu(dev).open() == {"mode": "hif"}
    assert dev.clicks == []


def test_now_loading_forever_gives_up(monkeypatch):
    monkeypatch.setattr(fm, "read_menu", lambda img, texts: None)
    monkeypatch.setattr(dw, "STALL_POLLS", 4)
    dev = Dev([LOADING])
    with pytest.raises(fm.FormationWriteError, match="首页"):
        fm.Menu(dev).open()
    assert dev.sleeps.count(dw.POLL_S) == 4
