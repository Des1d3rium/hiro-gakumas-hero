"""hiro storage move-home：把整个数据目录搬到别处（设计稿 2026-12-07-data-dir-setting-design.md 2.2）。"""

from __future__ import annotations

import json
import shutil

from hiro.cli import home as home_mod
from hiro.cli import storage
from hiro.cli.registry import CliError

import pytest


@pytest.fixture
def old(tmp_path, monkeypatch):
    """一份像样的数据目录：设置、资料库、任务、运行环境里可编辑安装记着源码绝对路径。"""
    h = tmp_path / "Roaming" / "hiro-console"
    sp = h / "src" / ".venv" / "lib" / "python3.10" / "site-packages"
    sp.mkdir(parents=True)
    (h / "settings.json").write_text('{"shots": "off"}', encoding="utf-8")
    (h / "hiro.db").write_bytes(b"\x00" * 4096)
    (h / "jobs" / "20261207-1").mkdir(parents=True)
    (h / "jobs" / "20261207-1" / "job.json").write_text('{"state": "done", "kind": "hif"}', encoding="utf-8")
    (sp / "__editable__.hiro_gakumas-0.1.0.pth").write_text(str(h / "src" / "src") + "\n", encoding="utf-8")
    di = sp / "hiro_gakumas-0.1.0.dist-info"
    di.mkdir()
    (di / "direct_url.json").write_text(
        json.dumps({"url": (h / "src").as_uri(), "dir_info": {"editable": True}}), encoding="utf-8"
    )
    monkeypatch.setattr(home_mod, "system_dir", lambda: h)
    monkeypatch.delenv("HIRO_HOME", raising=False)
    return h


def _files(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def test_move_copies_everything_and_fixes_venv_paths(old, tmp_path):
    dest = tmp_path / "D" / "初星助手 数据"
    before = _files(old)
    out = storage.move_home(old, dest, write_pointer=True, delete_old=False)
    assert out["to"] == str(dest) and out["files"] == len(before)
    assert _files(dest) == before
    sp = dest / "src" / ".venv" / "lib" / "python3.10" / "site-packages"
    assert (sp / "__editable__.hiro_gakumas-0.1.0.pth").read_text(encoding="utf-8").strip() == str(dest / "src" / "src")
    url = json.loads((sp / "hiro_gakumas-0.1.0.dist-info" / "direct_url.json").read_text(encoding="utf-8"))["url"]
    assert url == (dest / "src").as_uri()
    assert home_mod.read_pointer() == dest
    assert (old / "hiro.db").exists()  # 缺省不删旧目录


def test_delete_old_keeps_pointer_file_in_system_dir(old, tmp_path):
    dest = tmp_path / "D" / "data"
    storage.move_home(old, dest, write_pointer=True, delete_old=True)
    assert not (old / "hiro.db").exists() and not (old / "src").exists()
    assert home_mod.pointer_path().exists()  # 旧目录就是系统目录：指向文件留着
    assert home_mod.hiro_home() == dest


def test_non_empty_folder_gets_subfolder(old, tmp_path):
    picked = tmp_path / "D" / "Games"
    picked.mkdir(parents=True)
    (picked / "other.txt").write_text("x", encoding="utf-8")
    out = storage.move_home(old, picked, write_pointer=False, delete_old=False)
    assert out["to"] == str(picked / storage.MOVE_SUBDIR)
    assert (picked / storage.MOVE_SUBDIR / "hiro.db").exists()
    assert home_mod.read_pointer() is None  # 没要求写指向文件（自定义 HIRO_HOME 的环境）


@pytest.mark.parametrize("case", ["inside", "same", "other_data", "running", "space"])
def test_refuses_without_touching_anything(old, tmp_path, monkeypatch, case):
    dest = tmp_path / "E" / "data"
    if case == "inside":
        dest = old / "jobs" / "new"
    elif case == "same":
        dest = old
    elif case == "other_data":
        sub = tmp_path / "E" / storage.MOVE_SUBDIR
        sub.mkdir(parents=True)
        (sub / "settings.json").write_text("{}", encoding="utf-8")
        dest = tmp_path / "E"
        (dest / "x.txt").write_text("x", encoding="utf-8")
    elif case == "running":
        (old / "jobs" / "20261207-1" / "job.json").write_text(
            json.dumps({"state": "running", "kind": "hif", "started_at": __import__("time").time()}), encoding="utf-8"
        )
    elif case == "space":
        monkeypatch.setattr(storage.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 10, 1))
    before = _files(old)
    with pytest.raises(CliError):
        storage.move_home(old, dest, write_pointer=True, delete_old=True)
    assert _files(old) == before
    assert home_mod.read_pointer() is None
    if case in ("running", "space"):
        assert not dest.exists()


def test_copy_failure_rolls_back(old, tmp_path, monkeypatch):
    dest = tmp_path / "D" / "data"
    real = shutil.copy2
    n = {"i": 0}

    def flaky(src, dst, *a, **k):
        n["i"] += 1
        if n["i"] == 3:
            raise OSError("磁盘满了")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(storage.shutil, "copy2", flaky)
    with pytest.raises(CliError) as e:
        storage.move_home(old, dest, write_pointer=True, delete_old=True)
    assert "磁盘满了" in e.value.message
    assert not dest.exists()
    assert (old / "hiro.db").exists() and home_mod.read_pointer() is None


def test_cli_registered():
    import hiro.cli.cmd_storage  # noqa: F401
    from hiro.cli.main import AGENT_READONLY_DENY
    from hiro.cli.registry import COMMANDS

    c = COMMANDS["storage move-home"]
    assert not c.agent and "storage move-home" in AGENT_READONLY_DENY
    assert {a.dest for a in c.args} == {"dest", "write_pointer", "delete_old"}


def test_old_dir_left_behind_is_not_a_failure(old, tmp_path, monkeypatch):
    """Windows 上界面进程开着旧目录里的 app.log：删不干净只记一句，搬家照样算成。"""
    dest = tmp_path / "D" / "data"

    def locked(p, *a, **k):
        raise PermissionError("另一个程序正在使用此文件")

    monkeypatch.setattr(storage.shutil, "rmtree", locked)
    out = storage.move_home(old, dest, write_pointer=True, delete_old=True)
    assert out["to"] == str(dest) and home_mod.read_pointer() == dest
    assert out["deleted_old"] is False and "另一个程序" in out["old_left"]


def test_usage_reports_free_space(old):
    assert storage.usage(old)["free"] > 0
