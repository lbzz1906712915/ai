---
name: feedback-sqlite-wal-readonly
description: sqlite WAL 库在辅助文件缺失时只读连接能建立但一执行就报错，要用探针 SELECT 判活
type: feedback
scope: global
created: 2026-10-28
updated: 2026-10-28
---
sqlite 库是 WAL 模式、且 `-wal`/`-shm` 辅助文件被清掉时，`sqlite3.connect('file:...?mode=ro', uri=True)` **能成功返回连接对象**，但真正执行 SQL 才抛 `unable to open database file`（只读连接无法重建 shm）。所以"连接是否抛异常"不能当作可用性判据，必须执行一条探针 SELECT（如 `SELECT 1 FROM <table> LIMIT 1`）才算活；探针失败再退回普通连接（进程内只有 SELECT 时安全）。

**Why:** 桌面端退出后会清掉 WAL 辅助文件，守护进程随后读库全线 502；只看 connect 是否抛异常会误判成"库不可用"，根因被掩盖。

**How to apply:** 打开外部 sqlite 库时统一走"探针 SELECT + 失败回退"的两段式；不要用 `try: connect()` 代替可用性检查。涉及 Goose 会话库 `/Users/mac/AI/agents/goose/data/sessions/sessions.db`。
