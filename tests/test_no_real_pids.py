"""公开仓库里不能出现真实的游戏 P-ID（プロデューサーID）。

#269 清过一轮，之后 #370 / #371 / #384 / #388 / #408 又把真实 ID 写回测试，所以每次跑测试都扫一遍。
真实 ID 不以明文写在这里：只存加盐的 PBKDF2 哈希。P-ID 只有 8 位，普通 sha256 用显卡几分钟就能穷举反推，
迭代 20 万次后穷举要几百万年；仓库里候选串只有十几个，扫一遍约 1 秒。

扫的是 git 跟踪的文本文件里「8 位、只有大写字母和数字、同时含字母和数字、前后不挨着字母数字」的串
（中文紧挨着 ID 时 \\b 不算边界，所以用前后断言）。测试和文档里要用 P-ID 时写明显是假的值，如 QWER5678 / ZXCV9012。
新的真实 ID 要加进来时，用下面的 _digest 算出哈希追加到 REAL_PID_DIGESTS，不要把明文提交进仓库。
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SALT = b"hiro-pid-guard-v1"
ROUNDS = 200_000
MAX_BYTES = 5_000_000
CANDIDATE = re.compile(rb"(?<![A-Za-z0-9])[A-Z0-9]{8}(?![A-Za-z0-9])")

# 已知的真实 P-ID（维护者的游戏账号）
REAL_PID_DIGESTS = frozenset({
    "0000000000000000000000000000000000000000000000000000000000000001",
    "0000000000000000000000000000000000000000000000000000000000000002",
    "0000000000000000000000000000000000000000000000000000000000000003",
    "0000000000000000000000000000000000000000000000000000000000000004",
})  # fmt: skip


def _digest(pid: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", pid, SALT, ROUNDS).hex()


def _candidates(data: bytes) -> set[bytes]:
    return {t for t in CANDIDATE.findall(data) if re.search(rb"[0-9]", t) and re.search(rb"[A-Z]", t)}


def _tracked_text_files() -> list[Path]:
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("不在 git 仓库里，扫不了跟踪的文件")
    return [ROOT / f.decode("utf-8", "surrogateescape") for f in out.split(b"\0") if f]


def test_candidate_pattern():
    assert _candidates("P-ID QWER5678".encode()) == {b"QWER5678"}
    assert _candidates("账号ZXCV9012（假）".encode()) == {b"ZXCV9012"}  # 紧挨中文也认
    assert _candidates(b"ABCDEFGH 12345678 QWER56789 aQWER5678") == set()


def test_no_real_pids_in_repo():
    found: dict[str, list[str]] = {}
    for path in _tracked_text_files():
        try:
            data = path.read_bytes()[:MAX_BYTES]
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        for tok in _candidates(data):
            found.setdefault(tok.decode(), []).append(str(path.relative_to(ROOT)))
    leaked = {tok: files for tok, files in found.items() if _digest(tok.encode()) in REAL_PID_DIGESTS}
    # 报文件位置，不回显 ID 本身（CI 日志是公开的）
    assert not leaked, "仓库里出现了真实的游戏 P-ID，换成假的值：" + "；".join(
        sorted({f for files in leaked.values() for f in files})
    )
