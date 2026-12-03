"""只留 opencv-python-headless（同一个 cv2 包装两份会互相覆盖，卸掉其中一个 cv2 就坏）。

基础依赖是 opencv-python-headless，但 play 组的 ddddocr（Windows / macOS）和按需装的 rapidocr-onnxruntime 都声明依赖完整版
opencv-python，所以每次装完都会两份并存（12-03 Windows / Mac 运行环境都是这样，12-01 装运行环境时带进来的）。
setup 在所有依赖装完、自检之前跑一次：有 opencv-python 就卸掉，再把 headless 按原版本强制重装（卸载会删掉共用的 cv2 文件）。

    python tools/assets/opencv_headless.py      # 用当前解释器的环境；需要 PATH 里有 uv
"""

from __future__ import annotations

import subprocess
import sys
from importlib import metadata


def _version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def main() -> int:
    full, headless = _version("opencv-python"), _version("opencv-python-headless")
    if full is None:
        print("opencv：只有 opencv-python-headless，不用处理")
        return 0
    want = headless or full  # 没装 headless（不该发生）就装同版本的 headless
    py = sys.executable
    print(f"opencv：卸掉 opencv-python {full}（ddddocr / rapidocr 带进来的），重装 opencv-python-headless {want}")
    subprocess.run(["uv", "pip", "uninstall", "--python", py, "-q", "opencv-python"], check=True)
    subprocess.run(["uv", "pip", "install", "--python", py, "-q", "--reinstall", "--no-deps", f"opencv-python-headless=={want}"],
                   check=True)  # fmt: skip
    import cv2  # noqa: F401  重装后能导入

    print("opencv：处理完，cv2 能导入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
