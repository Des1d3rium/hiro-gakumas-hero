# Android `scrcpy` 低延迟后端（`HIRO_DEVICE=scrcpy`）

使用官方 `scrcpy-server`（v5.0.1，Apache-2.0）在 Android 真机上建立持久 H.265 视频流与控制通道：

- **默认创建独立虚拟屏**（`new_display=720x1280/320`），无需开启开发者选项「模拟辅助显示设备」，也不依赖 `screencap -d`；
- **免安装 APK**（推单个 `scrcpy-server` 到 `/data/local/tmp/` 用 `app_process` 运行）；
- **自动唤醒与单会话复用**：
  - 启动时先建立虚拟屏（`KEYCODE_WAKEUP`、`power_on=true`、`stay_awake=true`、`SET_DISPLAY_POWER`），再在虚拟屏内拉起游戏；
  - 同一任务链（`collect-all`、`prepare_start`、`play_game`、`hiro service` 任务）或包在 `scrcpy_session()` 内的同进程多次 `open_device()` 自动复用同一后台会话，不会重复起虚拟屏；
  - 桌面育成会话独立持有：任务完成、出错、暂停、停止或后台服务退出均不关闭应用与虚拟屏；只有明确关闭游戏才释放。独立命令行任务链仅在正常完成时释放临时会话，出错或异常中断时同样保留现场。
- `screenshot()` 直接读内存最新解码帧（< 1 ms），`tap()` / `swipe()` 走持久控制 socket（~5–15 ms）。

## 显式管理持久化会话（可选）

如果需要在多条独立命令行之间手工复用同一个虚拟屏（而不是每次自动启动与关闭）：

```bash
python -m hiro.devices.scrcpy --session start
python -m hiro.devices.scrcpy --session status
python -m hiro.devices.scrcpy --session stop   # 先关闭应用，再关闭虚拟屏
```

## 安装依赖

安装 Android SDK Platform-Tools，把 `platform-tools` 目录加入 `PATH`，确保终端能运行 `adb`。
在手机的开发者选项中开启 USB 调试，连接电脑后在手机上允许这台电脑调试。
运行 `--probe` 前先用 `adb devices` 确认目标设备的状态是 `device`；若显示 `unauthorized`，请解锁手机并完成授权。

```bash
pip install -e ".[scrcpy]"
# 或（普通安装时可用 HIRO_SCRCPY_SERVER 指向下载好的绝对路径）：uv pip install av
python tools/assets/scrcpy_server.py
```

## 快速实机测速（含唤醒 + 虚拟屏 + 样本帧）

macOS / Linux（bash / zsh）：

```bash
export HIRO_DEVICE=scrcpy
# 多台设备时指定序列号或 ip:port
# export HIRO_ADB='<serial>'
python -m hiro.devices.scrcpy --probe --wait 10 --out cache/scrcpy-probe.png
```

Windows PowerShell：

```powershell
$env:HIRO_DEVICE = 'scrcpy'
# 多台设备时指定序列号或 ip:port
# $env:HIRO_ADB = '<serial>'
python -m hiro.devices.scrcpy --probe --wait 10 --out cache/scrcpy-probe.png
```

若需要直接操作主屏（例如无头平板需要跑在主屏或对比画质），设 `HIRO_SCRCPY_DISPLAY=main`；也可指定已有显示 ID（数字）。若老旧设备不支持 H.265 硬编，可设 `HIRO_SCRCPY_CODEC=h264`。

## 可选环境变量

| 环境变量 | 缺省值 | 说明 |
| --- | --- | --- |
| `HIRO_ADB` | 自动选唯一在线设备 | 设备序列号或 `ip:port` |
| `HIRO_SCRCPY_SERVER` | `cache/scrcpy/scrcpy-server-v5.0.1` | 本地 `scrcpy-server` 路径 |
| `HIRO_SCRCPY_DISPLAY` | `virtual` | `virtual`（自建虚拟屏）/ `main`（主屏 0）/ 数字显示 ID |
| `HIRO_SCRCPY_NEW_DISPLAY` | `720x1280/320` | 自建虚拟屏分辨率与 DPI |
| `HIRO_SCRCPY_CODEC` | `h265` | 视频编码：`h265`（HEVC，缺省）或 `h264` |
| `HIRO_SCRCPY_BITRATE` | `16000000` | 视频码率（bps），高码率减少小字 OCR 压缩损失 |
| `HIRO_SCRCPY_FPS` | `30` | 最大帧率 |
| `HIRO_SCRCPY_WAKE` | `1` | `1` = 连接前唤醒并保持亮屏，`0` = 关闭 |
| `HIRO_SCRCPY_START_APP` | `1` | `1` = 虚拟屏自动拉起游戏，`0` = 不自动启动 |
