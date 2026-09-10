---
name: feedback-android-install-no-launch
description: 真机构建安装只做到 install -r，绝不自动启动 App；要打开界面验证必须先说一句征得同意
type: feedback
scope: global
created: 2026-09-01
updated: 2026-09-10
---
Android 侧「构建 + 安装」到真机后不要自动把 App 拉到前台，装完就停。需要打开界面验证时，先跟用户说一句、得到许可再 `am start`。

**Why:** 用户从 2026-08-05 起在 ClawDeck 上反复要求"构建+静默安装（不自动打开 App）"（归档 `archive/history/2026-08-05.md`、`08-11`、`08-12`、`08-16` 多处），但这条一直只躺在历史日志里，没进记忆索引和技能，等于没有约束。2026-09-01 修 Harness 壳通知时，我为验证唤醒锁手动 `am start` 把 App 拉到前台，正撞上用户在用手机打游戏，抢了焦点。

**How to apply:** `android.build-install` 工具只做 gradle + `adb install -r`，本身不含任何启动动作——"装完就弹出来"必定是有人手动 start 的，别当成工具行为。能用 logcat、`dumpsys power`、`dumpsys activity` 判定的结论，就不要启动 App。确实要看前台界面（长按菜单、通知横幅、锁屏行为）时，先说"要在你手机上打开 X 测一下，几秒"再动手。
