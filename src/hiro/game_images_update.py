"""公开游戏图的「只补新卡」更新：从 kotonebot/kaa-game-data 最新的数据发布里，把本地钉住的 b9577da 版没有的图补进旁边的目录。

为什么只补不换：识别一直按 b9577da 调，上游新版是重新导出的图，像素有细微差别，整套换掉时换卡对话框里有帧会认错
（2026-11-25 实测 edc305a，见 tools/assets/game_images.py）。新卡在旧版里根本没有图（11-28：用户 100 张偶像卡里 11 张没有，
含【標】有村麻央，开局选不到），补进来只多了候选、不动已有的图。

- 补到 <HIRO_KAA_GAME_DATA 的上一层>/game_data_extra/<类>/（HIRO_GAME_DATA_EXTRA 改位置）；识别读的是原图 + 补图的合并目录
  （hiro.defaults.assets._overlay，硬链接），同名用原图。
- 补 idol_cards（选偶像，包约 33 MB）和 skill_cards（认卡，包约 120 MB，第一次下完之后上游不换版本就不再下）。
  技能卡只补新卡、不换旧图，换卡识别按旧图调的阈值不受影响（11-28：【標】有村麻央的专属卡「受け止める光」原来没有图，
  牌组读不全、考试里认不出这张卡）。
- 每个文件按上游 manifest.json 的 md5 校验，对不上的不写。
- 一天最多查一次（记在补图目录的 update.json）；HIRO_GAME_IMAGES_UPDATE=0 关掉。服务开着时后台每天查一次（hiro.cli.service）。

    python -m hiro.game_images_update [--force]
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

UPSTREAM = "kotonebot/kaa-game-data"
API = f"https://api.github.com/repos/{UPSTREAM}/releases?per_page=10"
CATEGORIES = ("idol_cards", "skill_cards")
CHECK_EVERY_S = 24 * 3600
STATE = "update.json"
UA = "hiro-gakumas-hero game-images-update"


def enabled() -> bool:
    return os.environ.get("HIRO_GAME_IMAGES_UPDATE", "1").strip().lower() not in ("0", "off", "no", "false")


def base_dir() -> Path:
    return Path(os.environ.get("HIRO_KAA_GAME_DATA") or "resources/game_data")


def extra_dir() -> Path:
    raw = os.environ.get("HIRO_GAME_DATA_EXTRA")
    return Path(raw) if raw else base_dir().parent / "game_data_extra"


def _get(url: str, timeout: float = 60) -> bytes:
    req = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": "application/octet-stream, application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310  固定的 https 地址
        return r.read()


def latest_release(releases: list[dict]) -> dict | None:
    """数据发布（data-<提交>）里发布时间最新的一个；上游没标 Latest，列表顺序也不按时间。"""
    data = [r for r in releases if str(r.get("tag_name", "")).startswith("data-") and not r.get("draft")]
    return max(data, key=lambda r: r.get("published_at") or "", default=None)


def _asset(rel: dict, name: str) -> str | None:
    return next((a["browser_download_url"] for a in rel.get("assets", []) if a.get("name") == name), None)


def missing(manifest: dict, category: str, have: set[str]) -> dict[str, tuple[str, int | None]]:
    """manifest 里这一类、本地（原目录 + 补图目录）没有的：{文件名: (md5, 大小)}。没有 md5 的不收（没法校验，#212 review）。"""
    out = {}
    for key, meta in (manifest.get("files") or {}).items():
        cat, _, name = key.partition("/")
        if cat == category and name and "/" not in name and name not in have and (md5 := meta.get("md5")):
            size = meta.get("size")
            out[name] = (str(md5), int(size) if isinstance(size, int) else None)
    return out


def extract(data: bytes, want: dict[str, tuple[str, int | None]], dest: Path) -> list[str]:
    """zip 里 want 列出的文件（按文件名，不管包里的目录），大小和 md5 对得上才写进 dest。返回写了哪些。"""
    dest.mkdir(parents=True, exist_ok=True)
    wrote = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = Path(info.filename).name  # 只取文件名：防止解压到目录外
            if info.is_dir() or name not in want:
                continue
            md5, size = want[name]
            if (
                size is not None and info.file_size != size
            ):  # 先比大小再读：坏包 / 异常大的文件不读进内存（#212 review）
                logger.warning("补图 %s 大小对不上（%d ≠ %d），跳过", name, info.file_size, size)
                continue
            blob = z.read(info)
            if hashlib.md5(blob).hexdigest() != md5:  # noqa: S324  上游 manifest 用的就是 md5
                logger.warning("补图 %s md5 对不上，跳过", name)
                continue
            tmp = dest / (name + ".part")
            tmp.write_bytes(blob)
            tmp.replace(dest / name)
            wrote.append(name)
    return sorted(wrote)


def _state(extra: Path) -> dict:
    try:
        return json.loads((extra / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def update(*, force: bool = False, get=_get, now=time.time) -> dict:
    """查一次上游，补缺的图。返回 {checked, tag, added: {类: [文件名]}, skipped: 原因}。"""
    extra = extra_dir()
    st = _state(extra)
    if not force and now() - float(st.get("checked_at") or 0) < CHECK_EVERY_S:
        return {"checked": False, "skipped": "一天内查过", "tag": st.get("tag")}
    # 先记下「查过了」（版本照旧）：下载失败、补图目录写不进、上游限流时也一天才再试一次，不每小时重下整包（#212 review）
    try:
        extra.mkdir(parents=True, exist_ok=True)
        (extra / STATE).write_text(json.dumps({**st, "checked_at": now()}, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        return {"checked": False, "skipped": f"补图目录写不进：{e}", "tag": st.get("tag")}
    rel = latest_release(json.loads(get(API)))
    if rel is None:
        return {"checked": True, "skipped": "上游没有数据发布", "tag": None}
    tag = rel["tag_name"]
    added: dict[str, list[str]] = {}
    short = False
    if force or tag != st.get("tag"):
        man_url = _asset(rel, "manifest.json")
        if man_url is None:
            return {"checked": True, "skipped": f"{tag} 没有 manifest.json", "tag": tag}
        manifest = json.loads(get(man_url))
        for cat in CATEGORIES:
            base = base_dir() / cat
            if not (base.is_dir() and any(base.iterdir())):
                # 钉住版本的原图还没装好：不补（不然整套拉上游最新、没回归过的图，#212 review），等装好以后再补
                logger.info("公开游戏图：%s 原图还没装好，这次不补", cat)
                continue
            have = {p.name for d in (base, extra / cat) if d.is_dir() for p in d.iterdir()}
            want = missing(manifest, cat, have)
            if not want:
                continue
            if (zip_url := _asset(rel, f"{cat}.zip")) is None:
                short = True  # 这次没有压缩包：不记版本，上游补上以后次日再试（CodeRabbit #212）
                continue
            logger.info("公开游戏图：%s 缺 %d 张，从 %s 补", cat, len(want), tag)
            added[cat] = extract(get(zip_url, timeout=600), want, extra / cat)
            short = short or len(added[cat]) < len(want)
    extra.mkdir(parents=True, exist_ok=True)
    # 有没补上的（md5 不对等）：不记这个版本，下次（一天后）再试（11-28 review：原来记了就不再查）
    (extra / STATE).write_text(
        json.dumps({"tag": None if short else tag, "checked_at": now(), "added": added}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"checked": True, "tag": tag, "added": added}


def update_quietly() -> None:
    """服务后台用：关着 / 出错都只记日志。"""
    if not enabled():
        return
    try:
        res = update()
        if any(res.get("added", {}).values()):
            logger.info("公开游戏图补了：%s", {k: len(v) for k, v in res["added"].items()})
    except Exception as e:  # noqa: BLE001  没网之类：下次再查
        logger.info("公开游戏图没查成：%s", e)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from hiro.cli import paths
    from hiro.cli.home import hiro_home

    paths.apply_to_process(hiro_home())  # 游戏图路径和服务 / 任务一致（不随当前目录走，CodeRabbit #212）
    res = update(force="--force" in sys.argv)
    added = res.get("added") or {}
    if res.get("skipped"):
        print(f"没补：{res['skipped']}（上游 {res.get('tag')}）")
    elif not any(added.values()):
        print(f"已是最新：上游 {res['tag']}，本地不缺图")
    else:
        for cat, names in added.items():
            print(f"{cat} 补了 {len(names)} 张（上游 {res['tag']}）→ {extra_dir() / cat}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
