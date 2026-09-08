# 服务管理器固定服务与接口日志

- 服务管理器固定显示四个服务槽位：Practice（19531）、Harmless 本体（3080）、dsh-gateway 工具面（随 8888）、隧道（10585）；列表不再依赖瞬时端口发现，停止时显示为已停止。
- 统一守护程序状态接口继续提供固定四项，并新增 `/api/v1/logs`，仅记录控制接口调用的时间、端口、HTTP 方法和路径。
- Android 管理器展示四个固定卡片和接口调用日志，不展示服务 stdout/stderr。
- 2026-08-28 权限生效后已核实守护程序可直接读取 `/Users/mac/Documents/practice/practice-front`，已移除 `PRACTICE_FRONT_ROOT` 镜像配置。
- 2026-08-28 守护状态接口短暂故障的根因是固定列表改造时 `snapshot()` 返回值仍引用已重命名的局部变量 `temporary`，触发 `NameError`。已仅修正为 `_temporary`，未改 Practice 业务逻辑。
- 相关源码：`/Users/mac/.dsh/unified-daemon.py`、`/Users/mac/Documents/DSHServiceManager/app/src/main/java/com/lbzz/servicemanager/MainActivity.kt`。
