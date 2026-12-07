"""hiro storage …：截图、日志这些占了多少，按任务删，按设置清理（初星助手「设置 · 存储空间」，用户 11-28）。

只动 HIRO_HOME 和仓库 reports/live/daily 里的文件，不碰游戏。删除只给界面用（agent=False），界面先弹确认框。
"""

from __future__ import annotations

from hiro.cli import storage
from hiro.cli.home import ensure_home
from hiro.cli.registry import Arg, CliError, Risk, command


@command(
    "storage usage",
    Risk.READ,
    "本机占用：截图 / 日志 / 缓存 / 复盘页 / 对局记录各多少，每个任务的截图和记录多大，存储相关的设置。",
)
def _usage(a: dict) -> dict:
    return storage.usage(ensure_home())


@command(
    "storage delete",
    Risk.READ,
    "删掉几个任务的截图（--what shots，复盘页一起删，分数和决策记录还在）或整个任务（--what all）。在跑的不动，能接着打的只删截图。",
    args=(
        Arg("--jobs", "任务编号，逗号分隔", required=True),
        Arg("--what", "shots = 只删截图；all = 整局删掉", required=True, choices=("shots", "all")),
    ),
    agent=False,
)
def _delete(a: dict) -> dict:
    ids = [x.strip() for x in str(a["jobs"]).split(",") if x.strip()]
    if not ids:
        raise CliError("bad_args", "没给任务编号", "--jobs 写任务编号，逗号分隔", exit_code=2)
    return storage.delete(ensure_home(), ids, a["what"])


@command("storage clear-cache", Risk.READ, "删掉识别用的索引缓存（work/cache），下次用到时重建。", agent=False)
def _clear_cache(a: dict) -> dict:
    return storage.clear_cache(ensure_home())


@command(
    "storage prune",
    Risk.READ,
    "按设置清理：「留 7 天」的截图到期删掉、日志超过保留天数删掉、总量超过上限时从最旧的任务删截图。",
    agent=False,
)
def _prune(a: dict) -> dict:
    return storage.prune(ensure_home())


@command(
    "storage move-home",
    Risk.READ,
    "把整个数据目录搬到别的文件夹（复制、核对、改写运行环境里的路径）。初星助手「存储空间 · 数据目录」调它，调之前先停后台服务、调完重启。",
    args=(
        Arg("dest", "新位置：空文件夹或不存在的路径；选的文件夹不是空的就放进它下面的「初星助手数据」"),
        Arg("--write-pointer", "记下新位置，下次启动用它（自定义 HIRO_HOME 的环境不要带）", type="bool"),
        Arg("--delete-old", "搬完删掉旧目录（初星助手下次启动时删）", type="bool"),
        Arg("--app-dir", "初星助手的安装目录（Windows）：数据只许放在它下面的 data，别处卸载时会被删"),
    ),
    agent=False,
)
def _move_home(a: dict) -> dict:
    from pathlib import Path

    return storage.move_home(
        ensure_home(),
        Path(a["dest"]),
        write_pointer=bool(a.get("write_pointer")),
        delete_old=bool(a.get("delete_old")),
        # 不传的话「只许安装目录下 data」不生效（#452 review）
        app_dir=Path(a["app_dir"]) if a.get("app_dir") else None,
    )
