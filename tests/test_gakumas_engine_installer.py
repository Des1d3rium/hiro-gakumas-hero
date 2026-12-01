"""tools/assets/gakumas_engine.py 下载校验、原子安装与路径安全测试。"""

from __future__ import annotations

import importlib.util
import stat
import tarfile
import zipfile
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_mod() -> Any:
    spec = importlib.util.spec_from_file_location(
        "gakumas_engine_asset", ROOT / "tools" / "assets" / "gakumas_engine.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_fake_binary(path: Path, is_win: bool) -> None:
    if is_win:
        path.write_text("@echo off\r\necho Usage: gakumas serve\r\n", encoding="utf-8")
    else:
        path.write_text("#!/bin/sh\necho 'Usage: gakumas serve'\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_source_hash_lf_deterministic(tmp_path: Path) -> None:
    mod = _load_mod()
    d1, d2 = tmp_path / "lf", tmp_path / "crlf"
    d1.mkdir()
    d2.mkdir()
    (d1 / "serve.patch").write_bytes(b"line1\nline2\n")
    (d2 / "serve.patch").write_bytes(b"line1\r\nline2\r\n")
    assert mod.source_hash(d1) == mod.source_hash(d2)
    assert len(mod.source_hash(d1)) == 12


def test_archive_platform_key() -> None:
    mod = _load_mod()
    assert mod.archive_platform_key("gakumas-engine-darwin-arm64.tar.gz") == "darwin-arm64"
    assert mod.archive_platform_key("gakumas-engine-win32-amd64.zip") == "win32-amd64"
    assert mod.archive_platform_key("gakumas-engine-linux-x86_64.tar.gz") == "linux-x86_64"
    assert mod.archive_platform_key("other.tar.gz") is None


def test_install_from_file_release_and_idempotency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load_mod()
    spec_dir = tmp_path / "spec"
    spec_dir.mkdir()
    (spec_dir / "serve.patch").write_text("patch-v1\n", encoding="utf-8")
    tag = mod.release_tag(spec_dir)
    plat = mod.platform_key()
    is_win = plat.startswith("win32")

    rel_dir = tmp_path / "release" / tag
    rel_dir.mkdir(parents=True)
    stage = tmp_path / "stage"
    stage.mkdir()
    bin_name = mod.binary_name()
    _make_fake_binary(stage / bin_name, is_win)
    (stage / "NOTICE.txt").write_text("MIT\n", encoding="utf-8")

    if is_win:
        arch = rel_dir / f"gakumas-engine-{plat}.zip"
        with zipfile.ZipFile(arch, "w") as zf:
            zf.write(stage / bin_name, bin_name)
            zf.write(stage / "NOTICE.txt", "NOTICE.txt")
    else:
        arch = rel_dir / f"gakumas-engine-{plat}.tar.gz"
        with tarfile.open(arch, "w:gz") as tf:
            tf.add(stage / bin_name, arcname=bin_name)
            tf.add(stage / "NOTICE.txt", arcname="NOTICE.txt")

    mod.write_manifest(rel_dir, spec_dir=spec_dir)
    deps = tmp_path / "deps"
    base_url = (tmp_path / "release").as_uri()
    monkeypatch.delenv("HIRO_GAKUMAS_ENGINE_BIN", raising=False)

    # 在 Windows 下 .exe 伪造脚本无法由 CreateProcess 直接执行，打桩 _verify_binary 测通全流程
    if is_win:
        monkeypatch.setattr(mod, "_verify_binary", lambda exe: (exe.is_file(), "ok"))

    ok, msg = mod.install(deps=deps, base=base_url, key=plat, spec_dir=spec_dir)
    assert ok, msg
    assert (deps / "gakumas-engine" / bin_name).is_file()
    assert (deps / "gakumas-engine" / "NOTICE.txt").is_file()

    # 第二次安装命中 stamp 直接跳过
    ok2, msg2 = mod.install(deps=deps, base=base_url, key=plat, spec_dir=spec_dir)
    assert ok2 and "跳过" in msg2

    # SHA256 篡改必须拒绝
    arch.write_bytes(arch.read_bytes() + b"corrupt")
    ok3, msg3 = mod.install(deps=deps, base=base_url, key=plat, force=True, spec_dir=spec_dir)
    assert not ok3 and "SHA256" in msg3


def test_rejects_zip_path_traversal(tmp_path: Path) -> None:
    mod = _load_mod()
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "evil")
    with pytest.raises(ValueError, match="越界"):
        mod._safe_extract_zip(bad_zip, tmp_path / "out")
