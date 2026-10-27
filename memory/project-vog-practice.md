---
name: project-vog-practice
description: VOG 前庭眼动项目：资产位置、平板采集端 App 与电脑端指尖追踪的分工和现状
type: project
scope: global
created: 2026-10-22
updated: 2026-10-22
---

VOG（视频眼震/前庭-眼动）方向的项目落在 AI 资产仓库里两处：

- `ai/Project/vog-practice/` — 电脑端：指尖追踪器（几何管线练手靶子）、局域网拉流探测、一键运行脚本
- `ai/Project/vog-capture/` — 平板端采集 App（CameraX → 局域网 MJPEG 推流，8080 端口）

分工约定：**平板只出画面，所有识别与算法在电脑端跑**。平板 App 已注册进守护工具的
`PROJECTS['vog-capture']`，构建+安装+授权+启动走 `POST /v1/android/build`；厂商 ROM 拦
`adb install` 时守护会兜底改走 shell 身份安装（推 /data/local/tmp 后 `pm install -r`）。

硬件事实（实测）：平板 2410CRP4CC / Android 16，前摄可用、后摄被遮挡时画面全黑；安卓内置
"USB 摄像头"（DeviceAsWebcam）只能走 USB，无线必须平板侧有推流服务。

无线调试事实（2026-10-25 重新配对成功）：平板序列号 c43806ba，mDNS 服务
`adb-c43806ba-WxsNGj`，固定 IP 192.168.1.64，当前连接端口 39809；与 Mac 的配对密钥已落盘，
**保持平板「无线调试」开关常开即可免配对直连**——一旦关掉开关或换 Wi-Fi，连接端口会变、
TLS 握手被拒，必须重新走配对码流程（窗口期几十秒，配对码到手后要立刻执行）。
平板已装守护 APP（DSHServiceManager）。

**How to apply**: 继续这条线时先读两个项目的 README；装机的真实状态以守护工具和 adb 实测为准，
不要凭旧记录断言。连平板先 `adb connect 192.168.1.64:<实时端口>`（端口以 mDNS 扫描为准），
失败才要配对码。
