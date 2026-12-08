"""游戏资源下载页（「データダウンロード中 12.53%」+ 右下 NOW LOADING）上等它下完（N288，12-08 MuMu 新装实机）。

新装的模拟器 / 客户端下完基础数据后，第一次进アイドル、编成等菜单游戏还要再下资源，期间整屏是这一页。
扫偶像卡、编成菜单原来只等几秒，就报「没进到偶像详情页」「游戏不在首页」。这里给这些导航等待用：
看到下载页就隔 POLL_S 秒再看，百分比在动就一直等；不动 STALL_POLLS 次（约 3 分钟）或总共 MAX_POLLS 次（约 30 分钟）
就不再等，交回调用方照原来的样子处理（报原来的错），不会卡死。下载页上什么都不点。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable

logger = logging.getLogger(__name__)

DOWNLOAD_WORDS = ("ダウンロード中",)  # 同 hiro.runtime.loop.DOWNLOAD_WORDS
POLL_S = 3.0
STALL_POLLS = 60  # 百分比不动这么多次（约 3 分钟）就不等了
MAX_POLLS = 600  # 总共最多等这么多次（约 30 分钟）


def is_download(texts: Iterable[str]) -> bool:
    return any(w in t.replace(" ", "") for t in texts for w in DOWNLOAD_WORDS)


def percent(texts: Iterable[str]) -> float | None:
    """下载页上的「12.53%」；不是下载页 / 读不到返回 None。"""
    texts = [t.replace(" ", "") for t in texts]
    if not is_download(texts):
        return None
    for t in texts:
        m = re.fullmatch(r"(\d{1,3})(?:[.,](\d{1,2}))?%", t)
        if m and float(f"{m.group(1)}.{m.group(2) or 0}") <= 100:
            return float(f"{m.group(1)}.{m.group(2) or 0}")
        # 游戏写成两位小数（12.53%）；OCR 常把小数点读丢（12-08 MuMu 实机帧读成「1253%」）：按最后两位是小数
        m = re.fullmatch(r"(\d{3,5})%", t)
        if m and (v := int(m.group(1)) / 100) <= 100:
            return v
    return None


def wait_out(shoot: Callable[[], object], read: Callable[[object], list[str]], sleep: Callable[[float], None],
             img=None, texts: list[str] | None = None) -> tuple[object, list[str]]:  # fmt: skip
    """当前画面是下载页就等到不是（或等不动 / 等太久）；返回最后一帧和它的字。不是下载页原样返回。"""
    if img is None:
        img = shoot()
    if texts is None:
        texts = read(img)
    if not is_download(texts):
        return img, texts
    last, stall = percent(texts), 0
    logger.info("游戏在下载资源（%s%%），等它下完", last if last is not None else "?")
    for _ in range(MAX_POLLS):
        sleep(POLL_S)
        img = shoot()
        texts = read(img)
        if not is_download(texts):
            logger.info("资源下载完了，接着走")
            return img, texts
        p = percent(texts)
        if p is not None and p != last:
            last, stall = p, 0
        else:
            stall += 1
            if stall >= STALL_POLLS:
                logger.warning("资源下载百分比 %s 次没动（%s%%），不再等", stall, last)
                return img, texts
    logger.warning("资源下载等了 %d 次还没完，不再等", MAX_POLLS)
    return img, texts


def wait_marks(shoot: Callable[[], object], ocr: Callable[[object], list], marks: tuple[str, ...], *,
               sleep: Callable[[float], None], tries: int = 8, gap: float = 0.8,
               seen: Callable[[object], bool] | None = None) -> bool:  # fmt: skip
    """等画面上出现 marks 里的字（扫偶像卡进详情页 / 一览用）：下载页的帧先 wait_out 等完、不占 tries。
    seen(img) 给了就用它判（带放大读一块的那种），否则看整屏 OCR 里有没有 marks。"""

    def read(img):
        return [t for t, *_ in ocr(img)]

    for _ in range(tries):
        img, texts = wait_out(shoot, read, sleep)
        if seen(img) if seen is not None else any(m in t for t in texts for m in marks):
            return True
        sleep(gap)
    return False
