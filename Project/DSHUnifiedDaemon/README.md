# DSHUnifiedDaemon — 统一守护程序

DSH/Practice 服务 supervisor：一个常驻进程统一拉起、监督并对外提供
Practice / Harness / 工具服务 / 隧道的启停控制与状态查询。

- 控制面：`http://127.0.0.1:8888`
- 自启：LaunchAgent `com.deepseek.unified-daemon`（launchd 指向本目录 `unified-daemon.py`）
- 守护自身日志：`~/.dsh/unified-daemon.log`（统一 logging，5MB × 3 轮转）
- 服务运行日志：`ai/Project/DSHUnifiedDaemon/../practice-back/runtime/logs/unified-{name}.log`
- 服务控制操作日志：`~/.dsh/api-logs/{port}.log`

## 架构边界（重要）

- **对外唯一沟通途径是 HTTP 控制面（8888 接口）**；所有查询/启停/日志/签到一律走接口，
  接口清单与约定以 `GET /help` 为准。
- `unified_daemon/` 包是**内部实现**，不对项目外部暴露任何 Python 调用入口；
  其他项目/脚本禁止直接 `import` 本包函数，需要操作服务请调接口。
- 签到、清理、进程监督等后台逻辑由守护进程内部线程自动完成，不对外暴露为方法。

## 目录结构

```
DSHUnifiedDaemon/
├── unified-daemon.py            # 入口 shim（launchd 指向此文件；只做 sys.path + 调 main()）
├── README.md                    # 本说明
├── DSHServiceManager/           # 守护程序的 Java/Android 管理 App（独立 Gradle 工程，见其 README.md）
└── unified_daemon/              # Python 包（按功能拆分，勿退回单文件）
    ├── __init__.py              # 包版本与边界说明
    ├── config.py                # 配置：DSH_* 环境变量优先，未设置回落本机默认值
    ├── runtime.py               # 跨模块共享状态：PROCS/STOPPING/LOCK/实例锁
    ├── proc.py                  # 进程启停：spawn/stop_proc/ExistingProcess/monitor
    ├── health.py                # 健康探测（15s 短缓存）
    ├── frp88.py                 # 88FRP 面板：登录/签到/额度 + 每日自动签到循环
    ├── tunnel.py                # 隧道（frpc）运行日志读取
    ├── cleanup.py               # 兜底临时目录 practice/.tmp 定期清理
    ├── snapshot.py              # 状态快照、端口发现、网关服务发现
    ├── control.py               # HTTP 控制面：Handler 路由 + /help（对外唯一入口）
    ├── log.py                   # 统一日志：RotatingFileHandler 轮转
    ├── util.py                  # 公共方法：时间/子进程/JSON 容错/控制日志/ANSI
    └── main.py                  # 入口编排：实例锁/信号/线程/HTTP 服务
```

依赖方向单向：`config` 被所有模块引用；`runtime` 被 proc/health/snapshot 等引用；
`control` 聚合 proc/frp88/snapshot/tunnel/health。改动功能只动对应模块。

## 配置（环境变量）

可迁移配置走 `DSH_*` 环境变量，未设置时用本机默认值（launchd 未注入时即默认值）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DSH_BASE_DIR` | `/Users/mac/Documents` | 文稿根目录 |
| `DSH_STATE_DIR` | `/Users/mac/.dsh` | 守护运行时状态（日志/锁/签到） |
| `DSH_API_LOGS_DIR` | `~/.dsh/api-logs` | 服务控制操作日志目录 |
| `DSH_TMP_DIR` | `~/Documents/practice/.tmp` | 兜底临时目录（每天清 7 天前） |
| `DSH_TMP_MAX_AGE_DAYS` | `7` | 临时文件保留天数 |
| `DSH_CONTROL_PORT` | `8888` | 控制面端口 |
| `DSH_PANEL_ACCOUNT_FILE` | `~/Documents/Secrets/.../88frp-account.json` | 88FRP 面板账号 |
| `DSH_HARNESS_SCRIPT` / `DSH_FRPC_CONFIG` / `DSH_TOOL_SERVICE_SCRIPT` | 本机默认 | 各服务启动脚本/配置 |

## 控制面接口

完整接口清单与调用约定以运行时为准：

```bash
curl http://127.0.0.1:8888/help
```

返回 `ok / service / base_url / auth / conventions / routes / services`（与 Practice `/help` 同风格）。

### 接口契约（机器可读）

`openapi.yaml`（OpenAPI 3.1）是同一份接口清单的机器可读形式，覆盖全部 8 个接口，
供客户端代码生成（如 DSHServiceManager 消费 8888 时）、契约校验与工具集成使用。
`/help` 面向人工、openapi.yaml 面向机器，两者与实现保持一致，改动接口时需同步更新。
常用操作：

| 操作 | 接口 |
|---|---|
| 全部服务状态 | `GET /status`（别名 `/`、`/health`、`/api/status`） |
| 单服务启停/重启 | `POST /api/v1/services/{id}/{operation}`，operation ∈ start\|stop\|restart |
| 服务日志 | `GET /api/v1/logs?port=19531&limit=20&before=N` |
| 隧道额度 | `GET /api/v1/tunnel/quota` |
| 隧道签到 | `POST /api/v1/tunnel/checkin` |

## 使用注意事项

- **不要轻易重启整个守护程序**：`POST /api/restart` 或 `launchctl kickstart -k` 会使
  practice / tunnel 短暂中断后自动恢复（harness 不受影响；工具面 18883 内嵌于守护进程，随守护一起重启）。
  日常只做单服务操作（`/api/v1/services/{id}/{operation}`）。
- 守护程序代码更新后需重启整个守护进程才生效：
  `launchctl kickstart -k gui/$(id -u)/com.deepseek.unified-daemon`，选无人使用时段，重启后先验证 `/status` 各服务 healthy。
- 受管服务：practice(19531)、tunnel(10585 frpc)。
- **tool-service(18883 工具面) 已并入守护进程本体**（一进程两面：8888 管理面 + 18883 工具面）：
  无独立子进程，随守护启停；对其 start/restart 做内置化应答，stop 拒绝（等价于停守护）。
  接口契约见 dsh 仓库 `openapi.yaml`，实现见 `unified_daemon/tools.py`。
- **harness(3080) 由 LaunchAgent `com.dsh.harness` 独立保活（launchd KeepAlive），守护不拥有它**：
  守护崩溃/升级重启都不影响 Harness；启停控制（8888 的 `/api/v1/services/harness/{op}`）透传 launchctl。
- 兜底临时目录 `~/Documents/practice/.tmp`：守护每天 0 点清理 7 天前的条目；无归属的中间产物放这里。

## 开发

```bash
# 语法与导入冒烟（不会启动服务）
python3 -m py_compile unified-daemon.py unified_daemon/*.py
python3 -c "import sys; sys.path.insert(0, '.'); from unified_daemon import control; print(control.control_help()['ok'])"

# 单元测试（unittest，零依赖；tests/ 覆盖 util/cleanup/health/frp88/control/config）
python3 -m unittest discover -s tests -v
```
