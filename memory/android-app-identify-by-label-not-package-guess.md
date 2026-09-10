---
name: android-app-identify-by-label-not-package-guess
description: 定位 Android 上的目标 App 必须先验证应用显示名，禁止用包名关键词（chess/qipai 等）猜
type: feedback
scope: global
created: 2026-09-09
updated: 2026-09-10
---
在设备上定位用户指名的 App 时，必须先拿到应用的中文显示名并与之核对，再执行安装/卸载；不许凭包名关键词命中就直接认定。

**Why:** 2026-09-09 用户要求把《王者万象棋》从手机移到平板，我用 `pm list packages -3` grep "chess/xiangqi" 命中 `com.tencent.jkchess` 就装上了——它是《金铲铲之战》（"jk"=金铲拼音缩写）；真正的《王者万象棋》包名是 `com.tencent.tmgp.osgame`，不含任何棋类关键词，第一轮 grep 根本搜不到。事后靠解包 base.apk 扫 resources.arsc 里的"王者万象棋"字样才确认对应关系，误装还导致把用户原有的金铲铲误卸一次。

**How to apply:** 候选包拿到后先用一种可靠方式取显示名再行动：解包 base.apk 读 resources.arsc 字符串池、aapt dump badging（有 build-tools 时）、或 `dumpsys shortcut`/启动器数据库。显示名与用户说法对上才继续；目标机上"已存在同包名应用"是身份存疑的信号，更要停下来核对。
