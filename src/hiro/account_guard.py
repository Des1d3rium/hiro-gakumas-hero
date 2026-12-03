"""开局前核一次游戏账号（N218，用户 12-04：账号隔离要自动——每个账号扫描到的信息自动存在它名下）。

信息库本来按プロデューサーID 分账号存（hiro.cli.store：snapshots.account，查询只看当前账号），但「当前账号」只在扫首页数值时更新。
游戏里换了账号（数据连携）没重扫的话，新任务、续打判断（N205）、锁卡记录（N197）、开局编成方案都按旧账号算。

对局任务（hif / hajime / nia / tower）的命令外面包这一层：
1. 读首页数值 + プロフィール的プロデューサーID（hiro.daily.account_scan.run，约 5–10 秒），按「读首页数值」任务的入库方式存一份；
2. 和信息库当前账号一样（或还没记过账号）：接着跑原来的命令；
3. 换了账号：信息库切到新账号（之后的扫描记在它名下、查询只看它的），本任务停下（退出码 EXIT_SWITCHED）写明——
   续打要接的上一局、开局编成方案都是按旧账号定的，重新开局才对；新账号还没扫过的库存提示先扫。
读不出 ID（弹窗挡住等）不拦，照常开、记一句警告。开关 HIRO_ACCOUNT_CHECK（缺省开，=0 关）。
扫描任务（偶像卡 / 支援卡 / 回忆 / 编成）用 --continue：换了账号就切过去接着扫，结果记在新账号名下（不用停）。

    python -m hiro.account_guard [--continue] -- <开局命令…>
"""

from __future__ import annotations

import logging
import os
import sys

logger = logging.getLogger(__name__)

SWITCH = "HIRO_ACCOUNT_CHECK"
EXIT_SWITCHED = 8


def enabled() -> bool:
    return os.environ.get(SWITCH, "1").strip().lower() not in ("0", "false", "off", "no")


def _read_account() -> dict:
    """读首页数值 + プロデューサーID；失败返回 {}。"""
    from hiro.daily import Popup, make_runtime
    from hiro.daily.account_scan import run
    from hiro.devices import open_device

    dev = open_device()
    dev.connect()
    return run(make_runtime(dev, popup=Popup())) or {}


def _exec(argv: list[str]) -> int:
    from hiro.runtime.prepare_start import _exec as exec_

    return exec_(argv)


def _stop(why: str, code: int) -> int:
    print(f"停下：{why}", file=sys.stderr, flush=True)
    return code


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--" not in args or not args[args.index("--") + 1 :]:
        print("用法：python -m hiro.account_guard -- <开局命令…>", file=sys.stderr)
        return 2
    inner = args[args.index("--") + 1 :]
    keep_going = "--continue" in args[: args.index("--")]
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s")

    from hiro.cli.cmd_info import import_inventory
    from hiro.cli.store import open_store

    before = open_store().current_account()
    try:
        got = _read_account()
    except Exception as e:  # noqa: BLE001  读不出来不拦开局
        logger.warning("开局前没读出游戏账号（%s），照常开局", e)
        got = {}
    pid = got.get("producer_id")
    if not pid:
        logger.warning("开局前没读出プロデューサーID，照常开局（信息库账号 %s）", before or "未识别")
        return _exec(inner)
    import time

    import_inventory("account", {"scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"), **got}, source="account_guard")
    if before is None or before == pid:
        logger.info("开局前核对账号：%s%s", pid, "（第一次识别，记下）" if before is None else "")
        return _exec(inner)
    if keep_going:
        logger.warning(
            "检测到游戏账号换成了 %s（信息库原来是 %s），信息库已切过去，扫描结果记在 %s 名下", pid, before, pid
        )
        return _exec(inner)
    return _stop(
        f"检测到游戏账号换成了 {pid}（信息库原来是 {before}），信息库已切到 {pid} 的库存；"
        f"续打要接的上一局和开局编成方案都是按 {before} 定的，请重新开局（{pid} 还没扫过的偶像卡 / 支援卡 / 回忆先扫一遍）",
        EXIT_SWITCHED,
    )


if __name__ == "__main__":
    raise SystemExit(main())
