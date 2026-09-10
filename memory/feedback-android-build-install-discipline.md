---
name: feedback-android-build-install-discipline
description: Android 构建安装统一纪律：走守护入口、锁定设备、静默安装不自动启动
type: feedback
scope: global
created: 2026-09-10
updated: 2026-09-10
---

**Fact:** Android 项目构建安装必须走守护程序入口，以继承完整的 Java、Gradle 和 Android SDK 环境；调用时必须明确指定目标设备，不能默认安装到所有在线设备；安装完成后不自动启动 App。

安装流程只做覆盖安装与包校验，不得执行任何修改手机系统设置的命令（settings put、user_rotation、accelerometer_rotation 等），系统开关（如自动旋转）由用户自己控制。

设备身份和别名若不确定，先用只读实测核对，不凭印象；需要打开界面验证时，先征得用户同意。

**Why:** 直接在 Agent shell 构建曾因缺少守护注入的环境而误报缺 Java；未锁设备曾把包装到正在使用的手机；手动启动 App 曾抢占用户前台焦点；2026-09-10 用户发现每次安装 APK 后手机自动旋转开关被关闭，明确要求"不要改变手机系统的设置，修改工具服务里面的这个配置"。

**How to apply:** 优先调用 Android 构建安装工具并传 `device` 或 `device_serial`；构建、安装成功即可结束，不执行启动动作；界面验证另行确认。
