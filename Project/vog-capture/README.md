# vog-capture · 平板采集端

平板只做一件事：**出画面**。相机预览 + 局域网 MJPEG 推流，所有识别与算法都在电脑端跑。

## 为什么需要它

安卓自带的"USB 摄像头"（DeviceAsWebcam，AOSP Android 14 QPR1+）只能走 USB；无线方案必须由平板侧提供推流服务。
这个 App 就是那条推流服务，同时是后续正式 App 盒子（OpenCV 端上推理 + TFLite 瞳孔模型）的雏形。

## 接口（端口 8080）

| 路径 | 用途 |
|---|---|
| `/stream` | `multipart/x-mixed-replace` 的 MJPEG 流（OpenCV / ffmpeg 直接可读） |
| `/next.jpg?after=<frameId>` | 等待并返回比指定帧更新的最新 JPEG；响应含 `X-Frame-Id`、`X-Capture-Ns`，实时追踪用它跳过排队旧帧 |
| `/photo.jpg` | 最新单帧 JPEG |
| `/info` | JSON：分辨率、累计帧数、客户端数、CameraX→JPEG 耗时、相机采集时间戳 |
| `/status` | 纯文本运行状态（相机、fps、帧龄、屏幕预览龄、标记及绘制统计） |
| `/clock` | Android `elapsedRealtimeNanos`，供电脑与平板单调时钟校准 |
| `/timing` | JSON：相机采集→平板叠画 `onDraw`、标记接收→绘制，以及预览与标记帧差 |
| `/mark` | `POST` 接收指尖坐标，也接收 `frameId`、`captureNs`；返回 App 收到标记的单调时间戳 |
| `/camera?side=front\|back` | 切换前后摄像头 |
| `/` | 内置预览页 |

## 画面上的指尖标记

标记不是端上算的，而是**电脑端算完回传**（`POST /mark`），App 负责画：

- App 屏幕显示的就是它推流出去的那一帧（分析帧 640×480），所以标记与画面严格对齐，不会因为取景裁切偏移
- 叠加层 `FingertipOverlay` 画：红色圈 + 十字（当前指尖）、绿色轨迹（最近 60 帧路径）、左上角 `tip conf / v`
- 坐标按显示层 `fitCenter` 的规则换算，视图留边（letterbox）也算在内
- 没有电脑端回传时，状态栏显示「标记 无」

电脑端跑 `run_tablet_capture.py` 时会自动回传每一帧的指尖坐标。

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
