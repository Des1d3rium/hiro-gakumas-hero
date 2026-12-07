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


def test_delete_old_is_deferred_to_next_start(old, tmp_path):
    """Windows 上界面开着旧目录的 app.log、搬家的 python.exe 本身也在旧 .venv 里：当场删不掉（终审 Important 2）。
    搬家只留待删标记，新进程启动时（初星助手 finishHomeMove）再删。"""
    dest = tmp_path / "D" / "data"
    out = storage.move_home(old, dest, write_pointer=True, delete_old=True)
    assert out["deleted_old"] == "pending"
    mark = json.loads((dest / storage.PENDING_DELETE).read_text(encoding="utf-8"))
    assert mark == {"old": str(old), "keep_pointer": True}  # 旧目录是系统目录：删的时候留着 location.json
    assert (old / "hiro.db").exists()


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
    assert {a.dest for a in c.args} == {"dest", "write_pointer", "delete_old", "app_dir"}


def test_usage_reports_free_space(old):
    assert storage.usage(old)["free"] > 0


def test_old_copy_marked_as_moved(old, tmp_path):
    """旧目录留着时写「已搬走」标记：卸载程序看到它就不把这份旧副本当成数据、不改指向文件（终审 Important 3）。"""
    dest = tmp_path / "D" / "data"
    storage.move_home(old, dest, write_pointer=True, delete_old=False)
    assert (old / storage.MOVED_MARK).read_text(encoding="utf-8").strip() == str(dest)
    assert not (dest / storage.MOVED_MARK).exists()


def test_assets_pack_pointer_and_link_follow(old, tmp_path):
    """分离式发布的素材包在 HIRO_HOME/shared/assets-pack/<tag>，src/.hiro-assets-pack 和 Mac 上的 src/assets/pack 链接记着旧绝对路径（终审 Critical 1）。"""
    pack = old / "shared" / "assets-pack" / "assets-pack-abc"
    pack.mkdir(parents=True)
    (pack / "templates.json").write_text("{}", encoding="utf-8")
    (old / "src" / ".hiro-assets-pack").write_text(str(pack) + "\n", encoding="utf-8")
    (old / "src" / "assets").mkdir()
    (old / "src" / "assets" / "pack").symlink_to(pack)
    dest = tmp_path / "D" / "data"
    storage.move_home(old, dest, write_pointer=True, delete_old=False)
    new_pack = dest / "shared" / "assets-pack" / "assets-pack-abc"
    assert (dest / "src" / ".hiro-assets-pack").read_text(encoding="utf-8").strip() == str(new_pack)
    link = dest / "src" / "assets" / "pack"
    assert link.is_symlink() and link.resolve() == new_pack.resolve()


def test_refuses_target_inside_install_dir(old, tmp_path):
    """数据放进安装目录里别的位置（不是 <安装目录>/data）：卸载 RMDir /r 会不问就删掉（终审 Important 4）。"""
    app = tmp_path / "Programs" / "初星助手"
    (app / "data").mkdir(parents=True)
    with pytest.raises(CliError, match="安装目录"):
        storage.move_home(old, app, write_pointer=True, delete_old=False, app_dir=app)
    (app / "data").rmdir()
    out = storage.move_home(old, app / "data", write_pointer=True, delete_old=False, app_dir=app)
    assert out["to"] == str(app / "data")


def test_growing_log_is_not_a_mismatch_and_service_files_skipped(old, tmp_path, monkeypatch):
    """搬家途中界面还在往 app.log 写（终审 Important 6）：日志变长不算核对失败；service.json / *.lock 不复制。"""
    (old / "app.log").write_text("a\n", encoding="utf-8")
    (old / "service.json").write_text('{"port": 1}', encoding="utf-8")
    (old / "service.lock").write_text("", encoding="utf-8")
    real = shutil.copy2

    def copy_then_grow(src, dst, *a, **k):
        r = real(src, dst, *a, **k)
        if str(src).endswith("app.log"):
            with open(src, "a", encoding="utf-8") as f:
                f.write("later\n")
        return r

    monkeypatch.setattr(storage.shutil, "copy2", copy_then_grow)
    dest = tmp_path / "D" / "data"
    storage.move_home(old, dest, write_pointer=True, delete_old=False)
    assert (dest / "app.log").exists() and not (dest / "service.json").exists() and not (dest / "service.lock").exists()


def test_venv_still_imports_old_src_rolls_back(old, tmp_path):
    """改完 .pth 用新目录的 python 试 import hiro：还指着旧目录（路径大小写 / 短名没换到）就回滚（终审 Important 7）。"""
    py = old / "src" / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("#!/bin/sh\necho " + str(old / "src" / "src" / "hiro" / "__init__.py") + "\n", encoding="utf-8")
    py.chmod(0o755)
    dest = tmp_path / "D" / "data"
    with pytest.raises(CliError, match="运行环境"):
        storage.move_home(old, dest, write_pointer=True, delete_old=False)
    assert not dest.exists() and home_mod.read_pointer() is None


def test_cli_passes_app_dir_so_only_install_data_is_allowed(old, tmp_path):
    """#452 review：命令层原来没把 --app-dir 传给 storage.move_home，「只许 <安装目录>/data」的保护在真实调用里不生效——
    搬到安装目录里别的文件夹会成功，卸载时 RMDir /r 不问就删掉。走命令层核对接线。"""
    import hiro.cli.cmd_storage  # noqa: F401
    from hiro.cli.registry import COMMANDS

    run = COMMANDS["storage move-home"].handler
    app = tmp_path / "Programs" / "hiro-console"
    app.mkdir(parents=True)
    with pytest.raises(CliError) as e:
        run({"dest": str(app / "other"), "app_dir": str(app), "write_pointer": False, "delete_old": False})
    assert e.value.code == "bad_target" and not (app / "other").exists()
    out = run({"dest": str(app / "data"), "app_dir": str(app), "write_pointer": False, "delete_old": False})
    assert out["to"] == str(app / "data") and (app / "data" / "hiro.db").exists()
