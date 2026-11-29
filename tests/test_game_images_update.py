"""公开游戏图只补新卡（hiro.game_images_update）：只写本地没有的、md5 对上的；一天查一次；补图目录排在原目录后。"""

import hashlib
import io
import json
import zipfile

from hiro import game_images_update as gu

import pytest

pytestmark = pytest.mark.synthetic


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


@pytest.fixture
def env(tmp_path, monkeypatch):
    base = tmp_path / "game_data"
    (base / "idol_cards").mkdir(parents=True)
    (base / "idol_cards" / "old_0.png").write_bytes(b"pinned")
    monkeypatch.setenv("HIRO_KAA_GAME_DATA", str(base))
    monkeypatch.delenv("HIRO_GAME_DATA_EXTRA", raising=False)
    return base


def _fake_get(files, md5s, calls):
    rel = [
        {"tag_name": "data-old", "published_at": "2026-11-16T00:00:00Z", "assets": []},
        {
            "tag_name": "data-new",
            "published_at": "2026-11-27T00:00:00Z",
            "assets": [
                {"name": "manifest.json", "browser_download_url": "M"},
                {"name": "idol_cards.zip", "browser_download_url": "Z"},
            ],
        },
    ]
    manifest = {"files": {f"idol_cards/{n}": {"md5": m} for n, m in md5s.items()}}

    def get(url, timeout=60):
        calls.append(url)
        return {gu.API: json.dumps(rel).encode(), "M": json.dumps(manifest).encode(), "Z": _zip(files)}[url]

    return get


def test_adds_only_missing_and_verified(env):
    files = {"idol_cards/old_0.png": b"NEW EXPORT", "new_0.png": b"new card", "bad_0.png": b"tampered"}
    md5s = {
        "old_0.png": hashlib.md5(b"NEW EXPORT").hexdigest(),
        "new_0.png": hashlib.md5(b"new card").hexdigest(),
        "bad_0.png": hashlib.md5(b"original").hexdigest(),
    }
    calls = []
    res = gu.update(get=_fake_get(files, md5s, calls), now=lambda: 1e9)
    extra = env.parent / "game_data_extra" / "idol_cards"
    assert res["tag"] == "data-new" and res["added"] == {"idol_cards": ["new_0.png"]}
    assert (extra / "new_0.png").read_bytes() == b"new card"
    assert not (extra / "bad_0.png").exists()  # md5 对不上不写
    assert (env / "idol_cards" / "old_0.png").read_bytes() == b"pinned"  # 钉住的旧图不动
    # 一天内不再查；有没补上的（bad_0 md5 不对）：过了一天同一版本也再下一次
    calls.clear()
    assert gu.update(get=_fake_get(files, md5s, calls), now=lambda: 1e9 + 100)["checked"] is False and calls == []
    gu.update(get=_fake_get(files, md5s, calls), now=lambda: 1e9 + gu.CHECK_EVERY_S + 1)
    assert calls == [gu.API, "M", "Z"]
    # 都补上了（上游改好了）：之后同一版本不再下包
    md5s["bad_0.png"] = hashlib.md5(b"tampered").hexdigest()
    calls.clear()
    gu.update(get=_fake_get(files, md5s, calls), now=lambda: 1e9 + 2 * gu.CHECK_EVERY_S + 2)
    assert (extra / "bad_0.png").exists() and calls == [gu.API, "M", "Z"]
    calls.clear()
    gu.update(get=_fake_get(files, md5s, calls), now=lambda: 1e9 + 3 * gu.CHECK_EVERY_S + 3)
    assert calls == [gu.API]


def test_overlay_merges_extra_after_pinned(env, monkeypatch):
    """识别读合并目录：原图在前、同名用原图，只多出补来的新卡；没有补图时原样给原目录；原图变了合并目录重建。"""
    import os

    from hiro.defaults import assets as da
    from hiro.defaults.assets import PublicAssetSource

    monkeypatch.setattr(da, "_OVERLAYS", {})
    (env / "idol_cards" / "a_0.png").write_bytes(b"pinned a")
    src = PublicAssetSource(kaa_game_data=env, bundled_assets="0")
    assert src.game_data("idol_cards") == env / "idol_cards"  # 还没补图
    extra = env.parent / "game_data_extra" / "idol_cards"
    extra.mkdir(parents=True)
    (extra / "a_0.png").write_bytes(b"upstream a")
    (extra / "b_0.png").write_bytes(b"new b")
    d = src.game_data("idol_cards")
    assert d != env / "idol_cards" and sorted(p.name for p in d.glob("*.png")) == ["a_0.png", "b_0.png", "old_0.png"]
    assert (d / "a_0.png").read_bytes() == b"pinned a" and (d / "b_0.png").read_bytes() == b"new b"
    (env / "idol_cards" / "c_0.png").write_bytes(b"pinned c")
    os.utime(env / "idol_cards" / "c_0.png", (2e9, 2e9))
    monkeypatch.setattr(da, "_OVERLAYS", {})  # 新进程
    assert (src.game_data("idol_cards") / "c_0.png").read_bytes() == b"pinned c"


def test_missing_zip_is_retried_next_day(env):
    """manifest 列了缺图、但这次发布还没有对应压缩包：不记这个版本，次日再试（CodeRabbit #212）。"""
    md5s = {"new_0.png": hashlib.md5(b"new card").hexdigest()}
    calls = []
    get = _fake_get({}, md5s, calls)

    def no_zip(url, timeout=60):
        body = get(url, timeout)
        if url == gu.API:
            rel = json.loads(body)
            rel[1]["assets"] = [a for a in rel[1]["assets"] if a["name"] != "idol_cards.zip"]
            return json.dumps(rel).encode()
        return body

    gu.update(get=no_zip, now=lambda: 1e9)
    state = json.loads((env.parent / "game_data_extra" / gu.STATE).read_text(encoding="utf-8"))
    assert state["tag"] is None


def test_overlay_picks_up_new_extra_in_same_process(env, monkeypatch):
    """服务后台补了新图：同一进程过了 OVERLAY_RECHECK_S 再取，合并目录里就有（CodeRabbit #212）。"""
    from hiro.defaults import assets as da
    from hiro.defaults.assets import PublicAssetSource

    monkeypatch.setattr(da, "_OVERLAYS", {})
    monkeypatch.setattr(da, "OVERLAY_RECHECK_S", 0.0)
    extra = env.parent / "game_data_extra" / "idol_cards"
    extra.mkdir(parents=True)
    (extra / "b_0.png").write_bytes(b"new b")
    src = PublicAssetSource(kaa_game_data=env, bundled_assets="0")
    assert not (src.game_data("idol_cards") / "c_0.png").exists()
    (extra / "c_0.png").write_bytes(b"new c")
    assert (src.game_data("idol_cards") / "c_0.png").read_bytes() == b"new c"


# ---- #212 review ----


def test_failed_download_backs_off_a_day(env):
    """下载失败（没网、限流、补图目录写不进）也记下查过：一天内不再重下整包。"""
    calls = []

    def boom(url, timeout=60):
        calls.append(url)
        raise OSError("没网")

    with pytest.raises(OSError):
        gu.update(get=boom, now=lambda: 1e9)
    calls.clear()
    assert gu.update(get=boom, now=lambda: 1e9 + 3600)["checked"] is False and calls == []


def test_no_pinned_base_no_extra(env):
    """钉住版本的原图还没装好：这一类不补（不拉整套上游最新的图）。"""
    for p in (env / "idol_cards").iterdir():
        p.unlink()
    files = {"new_0.png": b"new card"}
    md5s = {"new_0.png": hashlib.md5(b"new card").hexdigest()}
    res = gu.update(get=_fake_get(files, md5s, []), now=lambda: 1e9)
    assert res["added"] == {} and not (env.parent / "game_data_extra" / "idol_cards" / "new_0.png").exists()


def test_missing_md5_or_wrong_size_not_written(env, tmp_path):
    """manifest 里没有 md5 的不写；大小对不上的不读进内存、不写。"""
    manifest = {"files": {"idol_cards/a.png": {"md5": ""}, "idol_cards/b.png": {"md5": "x", "size": 999},
                          "idol_cards/c.png": {"md5": hashlib.md5(b"c").hexdigest(), "size": 1}}}  # fmt: skip
    want = gu.missing(manifest, "idol_cards", set())
    assert set(want) == {"b.png", "c.png"}
    wrote = gu.extract(_zip({"a.png": b"a", "b.png": b"b", "c.png": b"c"}), want, tmp_path / "out")
    assert wrote == ["c.png"]
