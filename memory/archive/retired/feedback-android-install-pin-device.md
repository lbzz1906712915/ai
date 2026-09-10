---
name: feedback-android-install-pin-device
description: 构建安装必须带 device 参数锁定目标设备；设备身份先实测只读命令核对，别名映射写反过一次
type: feedback
scope: global
created: 2026-09-09
updated: 2026-09-10
---

**Fact:** `dsh_android_build_install` 不指定 device 会装到所有在线设备。设备身份以实测为准（2026-09-09 校正）：`7PZHLB6DQKXWYDJN` = REDMI K80 Ultra 手机；`c43806ba` = Xiaomi Pad 7 平板。守护 `/v1/android/build` 已支持友好名：`{"device":"tablet"|"phone"}`，默认全装。安装本身静默（无 am start），此前"装完自动打开"是手动启动验收所致，不是工具链行为。

**Why:** 2026-09-09 守护 App 安装演示时未锁设备，手机被误装新版本打断使用；此前守护别名表还把手机/平板身份写反（用户原话"你怎么又安装到我手机上了 你是不是把平板当成手机了"）。工具链静默性经手机完整实测排除嫌疑。

**How to apply:** 构建安装一律带 `device`（友好名）或 `device_serial` 锁定目标；演示/验收用平板，用户在用手机时只拿手机调试需经用户同意；不确定设备身份先跑只读命令（getprop 型号）核对，不凭别名表印象。
