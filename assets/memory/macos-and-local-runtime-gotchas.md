---
name: macos-and-local-runtime-gotchas
description: macOS 本机与本地运行时的静默失效坑——电池实时温度在 AppleSmartBatteryPack、spctl 需系统设置二次确认、WAL 库只读连接要探针 SELECT 才算活、Python 必须走 Python.app 真身否则完整磁盘访问授权失效、LaunchAgent plist 写坏则 launchd 静默不加载
aliases: macOS 坑, 电池温度, spctl, WAL, 本机运行时
type: feedback
scope: global
created: 2026-10-25
updated: 2026-11-18
---

电池实时温度：新版 macOS 的实时温度存放在 IORegistry 的 `AppleSmartBatteryPack` 节点，单位 0.01°C（除以 100 得 °C）；旧的电池节点路径只保留历史平均值，按旧路径读取不会报错，只会拿到一个看似正常的陈旧数值。守护程序 Mac 指标温度显示不可用就排查到这里。

spctl 生效判定：`sudo spctl --global-disable` 等命令执行成功只代表命令本身通过，「任意来源」等选项要生效必须在「系统设置 → 隐私与安全性」完成二次确认；系统可能不弹确认框，导致最后一步卡住。状态一律用 `spctl --status` 实测验证，不凭命令退出码断言生效；恢复用 `sudo spctl --global-enable`。

sqlite WAL 只读连接：库是 WAL 模式、且 `-wal`/`-shm` 辅助文件被清掉时，`sqlite3.connect('file:...?mode=ro', uri=True)` **能成功返回连接对象**，但真正执行 SQL 才抛 `unable to open database file`（只读连接无法重建 shm）。所以"连接是否抛异常"不能当作可用性判据，必须执行一条探针 SELECT（如 `SELECT 1 FROM <table> LIMIT 1`）才算活；探针失败再退回普通连接（进程内只有 SELECT 时安全）。桌面端退出后会清掉 WAL 辅助文件，守护进程随后读库全线 502——只看 connect 是否抛异常会误判成"库不可用"，根因被掩盖。涉及 Goose 会话库 `/Users/mac/AI/agents/goose/data/sessions/sessions.db`。

python 入口必须是真身：所有项目跑 Python 一律用 CommandLineTools 的 `Python.app` 真身，不用 `/usr/bin/python3`（它是 xcode 壳）。真身路径随版本变化，运行机用 `python3 -c "import sys;print(sys.executable)"` 探测；入口统一读 `config.PYTHON_BIN`（可被 `GUARD_PYTHON_BIN` 覆盖），新项目复用该常量。授权在「系统设置 → 隐私与安全性 → 完整磁盘访问」选 `Python.app` 包本体一次即够，按包标识 `com.apple.python3` + Apple 签名匹配，CommandLineTools 升级后无需重授。授权只落在守护进程，practice/frpc 等子进程继承；脱离守护树单独跑的 Python 要另授。症状是"以前能读文件、没动 Python 却突然读不了"——根因是 TCC 把责任记在 `tool-shim-public` 上，授权到不了解释器。

LaunchAgent plist 写坏不会报错：plist 一旦被覆盖成非 XML 内容（把命令输出重定向进文件、脚本整段覆盖那类操作），launchd 直接不加载该任务，表现为服务"突然消失"、重启也不回来——排障第一步回读 plist 完整性（`plutil -lint`），再查 launchd 状态，别先去翻业务日志。

**Why:** 这些坑的共同点是失败不抛异常、静默返回看似正常的旧值或半可用连接，最容易被误判成"展示层问题"或"库不可用"。

**How to apply:** 读 macOS 硬件实时指标先确认数据节点是当前系统版本的实时源，再用一个已知参照核对数值合理性，不要因读取成功就认定数据新鲜。涉及 spctl/Gatekeeper 时命令执行后明确告知用户需到系统设置点确认，并用 `spctl --status` 回读，读不到生效状态就报未完成。打开外部 sqlite 库统一走"探针 SELECT + 失败回退"两段式，不要用 `try: connect()` 代替可用性检查。Python 相关报权限错先确认进程树是不是从 `Python.app` 真身起的，再谈授权。Mac 上的常驻任务莫名不启动或启动后消失，先 `plutil -lint` 校验 plist、再 `launchctl print` 看加载状态，最后才查业务代码。
