# vog-capture · 平板采集端

平板只做一件事：**出画面**。相机预览 + 局域网 MJPEG 推流，所有识别与算法都在电脑端跑。

## 为什么需要它

安卓自带的"USB 摄像头"（DeviceAsWebcam，AOSP Android 14 QPR1+）只能走 USB；无线方案必须由平板侧提供推流服务。
这个 App 就是那条推流服务，同时是后续正式 App 盒子（OpenCV 端上推理 + TFLite 瞳孔模型）的雏形。

## 接口（端口 8080）

| 路径 | 用途 |
|---|---|
| `/stream` | `multipart/x-mixed-replace` 的 MJPEG 流（OpenCV / ffmpeg 直接可读） |
| `/photo.jpg` | 最新单帧 JPEG |
| `/info` | JSON：分辨率、累计帧数、客户端数、原始 YUV 抽样统计 |
| `/status` | 纯文本运行状态（推流地址、相机、画幅、fps、客户端数、错误信息） |
| `/camera?side=front\|back` | 切换前后摄像头 |
| `/` | 内置预览页 |

## 构建与安装（走守护工具）

项目已注册进守护的 `PROJECTS`（`vog-capture`），一条命令完成构建 + 安装 + 授权 + 启动：

```bash
curl -s -X POST http://127.0.0.1:8888/v1/android/build \
  -H 'Content-Type: application/json' -d '{"project":"vog-capture"}'
```

守护侧行为：
- 构建用 Gradle 8.13 + AGP 8.10.1 / Kotlin 2.1.0，`compileSdk 34`、`minSdk 26`
- 厂商 ROM 拦 `adb install`（`INSTALL_FAILED_USER_RESTRICTED`）时自动改走 shell 身份安装：推送到 `/data/local/tmp` 后 `pm install -r`
- 装完按项目声明授予 `android.permission.CAMERA`，并启动 `com.lbzz.vogcapture/.MainActivity`

## 实现要点

- **YUV_420_888 → NV21 → YuvImage → JPEG**：`OUTPUT_IMAGE_FORMAT_RGBA_8888` 在部分设备上会让 CameraX 直接绑定失败，YUV 是全设备兼容路径
- 分析流用 `STRATEGY_KEEP_ONLY_LATEST`，避免处理积压导致延迟累积
- 前摄在本机实测可用；后摄在本机被遮挡时画面全黑（`rawY=0`），所以电脑端默认切前摄
- 平板休眠或退到后台会停流；`FLAG_KEEP_SCREEN_ON` 已在 Activity 里开启

## 电脑端

见 `../vog-practice/`：`run_tablet_capture.py` 一键完成「找平板 → 确保 App 在跑 → 拉流 → 指尖追踪 → 落盘」。
