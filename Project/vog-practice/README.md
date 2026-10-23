# vog-practice · 指尖追踪器（VOG 几何管线练手靶子）

用「定位手指头」练前庭眼动（VOG）视觉测量的几何基本功：掩膜 → 标量场 → 极值 →
亚像素拟合 → 时间序列 → 速度 → 事件检测。手指和瞳孔在几何上同构，这套代码的每一环
都能直接迁移到瞳孔检测。

## 手指轨迹识别（推荐 MediaPipe）

实拍视频 `clips/VID_20261022_222745.mp4` 显示，固定肤色阈值会把大块暖色背景误当成手；旧几何法会选到背景边缘。因此真实摄像头建议用 MediaPipe 手部关键点模型：识别整只手后直接取食指尖，轨迹在 Mac 端平滑并绘制。旧几何法仍保留作算法练习和对照。

首次安装。下方使用 CommandLineTools Python 真身建立独立环境，避免与旧几何环境的 OpenCV/NumPy 版本冲突：

```bash
cd ~/Library/Application\ Support/DeepSeekHarness/ai/Project/vog-practice
PYTHON="/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python"
"$PYTHON" -m venv .venv-mp
./.venv-mp/bin/pip install "mediapipe==0.10.14" "numpy<2" matplotlib
mkdir -p models
curl -L https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task -o models/hand_landmarker.task
```

本地视频分析（生成标出手骨架、食指尖和渐隐轨迹的 MP4、CSV 与轨迹图）：

```bash
./.venv-mp/bin/python hand_tracker.py --source clips/VID_20261022_222745.mp4 --out out/clip_mp
```

平板实时摄像头识别并把指尖标记和轨迹回传到平板画面：

```bash
./.venv-mp/bin/python run_tablet_capture.py --detector mediapipe --camera front
```

Mac 自带摄像头可直接运行 `./.venv-mp/bin/python hand_tracker.py --source 0 --show --out out/live`。默认追踪食指尖；用 `--finger thumb|index|middle|ring|pinky` 可切换手指。无手时不会延长旧轨迹，重新识别后另起一段。视频文件会按旋转信息校正；实时流不旋转，保证回传坐标与平板画面一致。

## 平板摄像头旧几何算法（练习 / 对照）

```bash
./.venv/bin/python run_tablet_capture.py --detector geometry  # 几何法，自动找平板
./.venv/bin/python run_tablet_capture.py --detector geometry --no-window
```

几何法只适合背景与肤色有明显区别、单手近距离的场景；复杂背景或肤色接近背景时，请用 MediaPipe。两种模式都可以用 `--no-mark` 禁止回传平板标记。

## 目录

- `hand_tracker.py` — MediaPipe 手部关键点、指尖平滑、轨迹绘制与视频/摄像头输出
- `fingertip_tracker.py` — 旧几何法（肤色分割、突起评分、速度估计、自检）
- `run_tablet_capture.py` — 平板摄像头 → Mac 识别；默认 MediaPipe，可选几何法
- `probe_stream.py` — 探测局域网里可用的推流地址（也兼容第三方推流 App 的 URL）

## 跑法

```bash
cd ~/Library/Application\ Support/DeepSeekHarness/ai/Project/vog-practice

# 1) 实时摄像头识别食指尖（--show 开窗口，ESC 退出）
./.venv-mp/bin/python hand_tracker.py --source 0 --show --out out/live

# 2) 离线视频：方向按手机旋转信息自动校正
./.venv-mp/bin/python hand_tracker.py --source clip.mp4 --out out/clip

# 3) 无摄像头自检（旧几何算法）
./.venv/bin/python fingertip_tracker.py --selftest

# 4) 列出本机视频源（平板以 UVC 接入时）
./.venv/bin/python fingertip_tracker.py --list-devices
```

输出（`--out` 前缀）：`.csv` 时间序列 / `.png` 轨迹与速度曲线 / `.mp4` 叠加标注视频。
实时运行时每 30 帧打印一行 `[live]` 统计（检出率、平均置信度、平均速度）。

## 用平板的摄像头喂给电脑（运算全在电脑端）

平板只当摄像头，所有计算在这台 Mac 上完成。两条路：

**路线 A：USB 摄像头模式（零 App，推荐）**
1. 平板：设置 → 开发者选项 → 打开 **"USB 摄像头"**（部分版本在「设置 → USB 偏好设置」里）
2. 用**数据线**连 Mac，平板会弹出取景预览（可切前后摄、缩放、点按对焦）
3. Mac：系统设置 → 隐私与安全性 → 相机 → 给终端授权（否则 OpenCV 报 not authorized）
4. `./.venv/bin/python fingertip_tracker.py --list-devices` 找到索引
5. `./.venv/bin/python fingertip_tracker.py --source <索引> --show --out out/live`
   （OpenCV 打不开该设备时会自动改用 ffmpeg 直取 avfoundation）

要求 Android 14 QPR1 及以上（AOSP DeviceAsWebcam）。

**路线 B：网络推流（不需要数据线）**
平板装任意 MJPEG 推流 App（IP 网络摄像机 / DroidCam），拿到地址后：
`./.venv/bin/python fingertip_tracker.py --source http://<平板IP>:<端口>/stream --out out/live`
平板与电脑不同网时用 `adb forward tcp:8080 tcp:8080` 走 USB 隧道，再连 `http://127.0.0.1:8080/...`。

两条路的能力差异：UVC 模式画质/帧率由系统定（常见 720p/1080p MJPEG 30fps），推流模式可用手机原生画质与帧率。

## 算法（与瞳孔检测的对应关系）

| 步骤 | 本项目 | 迁移到瞳孔 |
|---|---|---|
| 分割 | YCrCb 肤色阈值 + 形态学 | IR 照下瞳孔暗、虹膜亮 → 阈值/分割 |
| 标量场 | 沿手部主轴的投影 `along` | 沿瞳孔边界的暗度/拟合残差场 |
| 极值 | 投影最大段 = 指尖圆帽 | 拟合椭圆的最优解 = 瞳孔边界 |
| 亚像素 | 圆帽二次拟合 along ≈ A − B·perp² | 椭圆/圆的最小二乘拟合取中心 |
| 时间域 | 指数平滑 + 中心差分速度 | 同一套：滤波 → 速度 → 事件检测 |
| 置信度 | 手的延展程度 | 瞳孔检出率/拟合残差 |

## 关键参数

- 肤色阈值：YCrCb `Y 60-255, Cr 133-180, Cb 75-130`（室内可用，光线变化会漂，需按现场重调）
- `MIN_MASK_AREA=1200`：小于此面积视为没检出手
- `BAND_WIDTH=1.5`：指尖圆帽在轴向上的取样带宽
- `Tracker.alpha=0.35`：位置指数平滑系数（越小越稳、越迟钝）
- `GAP_LIMIT_MS=50`：帧间断超过此值时速度标记为无效

## 已知限制

- 手腕/小臂入画且比手指更长时，会被当成指尖 → 让手腕出画，只留手和一根手指
- 手指正对镜头时（形变成圆斑）没有唯一指尖，检测会退化
- 纯 OpenCV 几何法在强逆光、彩色背景、多人入镜时会失效；这正是后面要换成
  轻量深度模型做瞳孔/眼区分割的原因

## 下一步（通向 VOG）

1. 把「指尖」换成「瞳孔」：IR 照明 + 瞳孔二值化 + `cv2.fitEllipse` 求中心
2. 加相机标定（`cv2.calibrateCamera`）把像素位移转成角度
3. 加 IMU 头动通道 → 眼速/头速 = VOR 增益
