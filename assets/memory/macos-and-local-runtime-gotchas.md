---
name: macos-and-local-runtime-gotchas
description: macOS 本机与本地运行时的三个静默失效坑——电池实时温度在 AppleSmartBatteryPack、spctl 需系统设置二次确认、WAL 库只读连接要探针 SELECT 才算活
type: feedback
scope: global
created: 2026-10-25
updated: 2026-11-07
---
电池实时温度：新版 macOS 的实时温度存放在 IORegistry 的 `AppleSmartBatteryPack` 节点，单位 0.01°C（除以 100 得 °C）；旧的电池节点路径只保留历史平均值，按旧路径读取不会报错，只会拿到一个看似正常的陈旧数值。守护程序 Mac 指标温度显示不可用就排查到这里。

spctl 生效判定：`sudo spctl --global-disable` 等命令执行成功只代表命令本身通过，「任意来源」等选项要生效必须在「系统设置 → 隐私与安全性」完成二次确认；系统可能不弹确认框，导致最后一步卡住。状态一律用 `spctl --status` 实测验证，不凭命令退出码断言生效；恢复用 `sudo spctl --global-enable`。

sqlite WAL 只读连接：库是 WAL 模式、且 `-wal`/`-shm` 辅助文件被清掉时，`sqlite3.connect('file:...?mode=ro', uri=True)` **能成功返回连接对象**，但真正执行 SQL 才抛 `unable to open database file`（只读连接无法重建 shm）。所以"连接是否抛异常"不能当作可用性判据，必须执行一条探针 SELECT（如 `SELECT 1 FROM <table> LIMIT 1`）才算活；探针失败再退回普通连接（进程内只有 SELECT 时安全）。桌面端退出后会清掉 WAL 辅助文件，守护进程随后读库全线 502——只看 connect 是否抛异常会误判成"库不可用"，根因被掩盖。涉及 Goose 会话库 `/Users/mac/AI/agents/goose/data/sessions/sessions.db`。

**Why:** 三个坑的共同点是失败不抛异常、静默返回看似正常的旧值或半可用连接，最容易被误判成"展示层问题"或"库不可用"。

**How to apply:** 读 macOS 硬件实时指标先确认数据节点是当前系统版本的实时源，再用一个已知参照核对数值合理性，不要因读取成功就认定数据新鲜。涉及 spctl/Gatekeeper 时命令执行后明确告知用户需到系统设置点确认，并用 `spctl --status` 回读，读不到生效状态就报未完成。打开外部 sqlite 库统一走"探针 SELECT + 失败回退"两段式，不要用 `try: connect()` 代替可用性检查。
