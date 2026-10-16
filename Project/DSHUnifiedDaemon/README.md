# DSH Gateway — 本机唯一常驻网关（dsh-gateway）

一个 Python 进程、一个监听面（8888，2026-09-06 端口统一），对外即一个服务：

- **管理路由** `http://0.0.0.0:8888`（局域网，Android 管理器使用）：practice/tunnel 启停、
  状态快照、日志、隧道额度。接口自述 `curl http://127.0.0.1:8888/help`（自由 JSON，契约冻结）。
- **工具路由** `http://127.0.0.1:8888/v1/*`（仅本机回环来源可调）：工具 API、Harness 更新、
  行情、Android 构建安装、插件持久化。合并自述 `curl http://127.0.0.1:8888/help`（tools 键），
  机器契约见 `toolplane/openapi.yaml`（Envelope schemaVersion 1.1，service=dsh-gateway）。
- Harness 本体（3080）不属于网关：由 LaunchAgent `com.dsh.harness` 独立保活，网关仅探测展示。

- 服务名/版本：`dsh-gateway` / `2.0.0`（见 unified_daemon/config.py，两面共用）
- 自启：LaunchAgent `com.deepseek.unified-daemon`（launchd 指向本目录 `unified-daemon.py`）
- 守护自身日志：`~/.dsh/unified-daemon.log`（统一 logging，5MB × 3 轮转）
- 服务运行日志：`ai/Project/DSHUnifiedDaemon/../practice-back/runtime/logs/unified-{name}.log`
- 服务控制操作日志：`~/.dsh/api-logs/{port}.log`

## 架构边界（重要）

- **对外只有一个 HTTP 监听面**（8888：管理路由全员可调按设备白名单校验；工具路由 /v1/* 仅本机回环可调）；
  所有查询/启停/日志/签到/工具调用一律走接口，接口清单与约定以 `GET /help` 为准。
- `unified_daemon/` 包是**内部实现**，不对项目外部暴露任何 Python 调用入口；
  其他项目/脚本禁止直接 `import` 本包函数，需要操作服务请调接口。
- 签到、清理、进程监督等后台逻辑由守护进程内部线程自动完成，不对外暴露为方法。

## 目录结构

```
DSHUnifiedDaemon/
├── unified-daemon.py            # 入口 shim（launchd 指向此文件；只做 sys.path + 调 main()）
├── README.md                    # 本说明
├── openapi.yaml                 # 管理面（8888）机器可读契约，与 /help 同步
├── toolplane/                   # 工具路由契约：README.md + openapi.yaml + schemas/
├── scripts/                     # 工具面脚本：market/ 行情抓取、git/asset-sync.py 资产同步、update-dsh.js、validate-contract.py
├── tests/                       # 标准库 unittest；模块覆盖范围以实际 test_*.py 为准
├── DSHServiceManager/           # 守护程序的 Java/Android 管理 App（独立 Gradle 工程，见其 README.md）
└── unified_daemon/              # Python 包（按功能拆分，勿退回单文件）
    ├── __init__.py              # 包边界
    ├── config.py                # DSH_* 配置与运行时路径
    ├── runtime.py / proc.py     # 进程共享状态与生命周期
    ├── health.py / snapshot.py  # 健康探测、服务发现与状态快照
    ├── control.py / tools.py    # 管理面与本机工具面路由
    ├── model_store.py / harness_models.py # 守护侧模型库与 Goose 投影（与 Harness 无关）
    ├── files.py / memory.py / archive.py # 文件、记忆与会话归档
    ├── schedule.py              # 统一排班与运行记录
    ├── cleanup.py / learner.py / sentiment_job.py # 调度任务本体
    ├── frp88.py / tunnel.py     # 隧道平台与运行日志
    ├── quota_relay.py / tunnel_relay.py # 定向转发与隧道代理
    ├── bai_quota.py / lowxi.py  # b.ai 基线与低吸自选分析
    ├── log.py / util.py         # 日志和公共方法
    └── main.py                  # 实例锁、信号、线程与 HTTP 服务
```

依赖方向单向：`config` 被所有模块引用；`runtime` 被 proc/health/snapshot 等引用；
`control` 聚合 proc/frp88/snapshot/tunnel/health/schedule；`schedule` 只做排班与状态，任务本体在
learner/sentiment_job/cleanup/frp88/snapshot 里，它调它们、它们不反向依赖它。改动功能只动对应模块。

## 配置（环境变量）

可迁移配置走 `DSH_*` 环境变量，未设置时用本机默认值（launchd 未注入时即默认值）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DSH_BASE_DIR` | `/Users/mac/Documents` | 文稿根目录；AI 资产根为 `~/Library/Application Support/DeepSeekHarness/ai` |
| `DSH_STATE_DIR` | `/Users/mac/.dsh` | 守护运行时状态（日志/锁/签到） |
| `DSH_API_LOGS_DIR` | `~/.dsh/api-logs` | 服务控制操作日志目录 |
| `DSH_TMP_DIR` | `~/Library/Application Support/DeepSeekHarness/ai/.tmp` | 兜底临时目录（每天清掉隔夜未动的条目） |
| `DSH_TMP_MAX_AGE_DAYS` | `1` | 保留几个**自然日**：1 = 只留当天，2 = 昨天和今天都留 |
| `DSH_CONTROL_PORT` | `8888` | 控制面端口 |
| `DSH_PRESET_ROOT` | `~/.dsh/.agent-presets` | Agent 插件预设根；测试/演练写插件时指到临时目录，产物不污染线上预设 |
| `DSH_INSTANCE_LOCK` | `~/.dsh/unified-daemon.lock` | 实例锁；并跑演练时另给路径，避免与真守护互斥 |
| `DSH_PANEL_ACCOUNT_FILE` | `~/.dsh/88frp-account.json` | 88FRP 面板账号 |
| `DSH_FRPC_CONFIG` / `DSH_FRPC_RUNTIME_CONFIG` | 项目 `config/frpc-mac.toml` / `~/.dsh/frpc/frpc-mac.toml` | 隧道源配置与运行时副本 |
| `DSH_HOMEBREW_PREFIX`（派生 `DSH_NODE_BIN`/`DSH_ADB_BIN`/`DSH_GRADLE_BIN`/`DSH_JAVA_HOME`/`DSH_ANDROID_HOME`） | `/opt/homebrew` | 构建工具链前缀，换机只改这一个 |
| `DSH_PRACTICE_PORT` / `DSH_PRACTICE_TUNNEL_PORT` / `DSH_HARNESS_PORT` | 19531 / 13981 / 3080 | 被管服务端口（管理面自述与服务发现都从这里取） |
| `DSH_DEVICE_ALIASES` | 空（内置 lbzz） | 构建安装的友好设备名，格式 `alias=transport,...` |
| `DSH_SCHEDULE_STATE_PATH` | `~/.dsh/schedule-state.json` | 定时任务的排班状态（开关/时刻/运行记录/删除标记），优先级高于下面的环境默认值 |
| `DSH_SENTIMENT_TIME` / `DSH_CLEANUP_TIME` / `DSH_CHECKIN_TIME` | 15:30 / 00:01 / 00:05 | 各任务的**默认**触发时刻（点分）；App 改过之后以状态文件为准，删除后回到这里 |
| `DSH_LEARNER_TIME` | `03:00` | 每日记忆提炼在 Harness 侧「自动化任务」里的**默认**触发时刻（点分）：守护启动对账、发现那条提醒不在时才用得上；改时刻在 Harness 那一页改 |
| `DSH_LEARNER_ENABLED` | `1` | 守护是否负责创建/自愈那条 Harness 提醒；置 0 后只在 `/v1/archive/learner` 里报缺，不自动建 |
| `DSH_LEARNER_AGENT_PRESET` | `standard` | 专用提炼会话建在哪套 Agent 预设上。必须点名工具面完整的内置预设：会话的组合在第一条消息之后就被 Harness 锁死，不点名就等于"当时的部署默认"，组合一挂载失败这个会话就被永久钉在残缺工具面上（实录：只剩 19 个插件工具、没有 bash/read/run_code，每晚照投递、每晚空转）；置空串=不点名、交回部署默认 |

## 控制面接口

完整接口清单与调用约定以运行时为准：

```bash
curl http://127.0.0.1:8888/help
```

返回 `ok / service / base_url / auth / conventions / routes / services`（与 Practice `/help` 同风格）。

### 接口契约（机器可读）

`openapi.yaml`（OpenAPI 3.1）是同一份接口清单的机器可读形式，目前覆盖管理面的 38 条路径 / 39 个方法级接口
（`/api/v1/lowxi/stocks` 与 `/api/v1/quota/baseline` 各一条路径两种方法），
供客户端代码生成（如 DSHServiceManager 消费 8888 时）、契约校验与工具集成使用。
`/help` 面向人工、openapi.yaml 面向机器，两者与实现保持一致，改动接口时需同步更新。
常用操作：

| 操作 | 接口 |
|---|---|
| 全部服务状态 | `GET /status`（别名 `/`、`/health`、`/api/status`） |
| 单服务启停/重启 | `POST /api/v1/services/{id}/{operation}`，operation ∈ start\|stop\|restart |
| 服务日志 | `GET /api/v1/logs?port=19531&limit=20&before=N` |
| 隧道额度 | `GET /api/v1/tunnel/quota` |
| 额度页密钥（App 拿一次后自己直连四家供应商读余额；b.ai 直连不到，另带 Mac 侧借道出口（守护定向转发口优先，Clash 局域网端口兜底），两条路都不通那一行显示「未代理」） | `GET /api/v1/providers/credentials` |
| 隧道签到 | `POST /api/v1/tunnel/checkin` |
| 定时任务清单 | `GET /api/v1/schedule/tasks`（只读本地排班与运行记录，不碰上游，秒回） |
| 单个任务执行情况 | `GET /api/v1/schedule/tasks/{id}`（`task` + `runs` 最近运行流水 + `runStats` 成败计数） |
| 定时任务管理 | `POST /api/v1/schedule/tasks/{id}/{action}`，action ∈ enabled（开关）\| time（改时刻）\| run（立即运行）\| remove（删除排班）\| restore（恢复排班） |

### 定时任务（unified_daemon/schedule.py）

任务清单是**代码登记**的：`schedule.py` 里 `_register()` 注册的就是全部可排班项（当前 5 项：
sentiment、cleanup、frp88_checkin、meta_checkin、bai_baseline），接口不提供新建。**每日归档提炼不在这张表里**：
它由 Harness 侧「自动化任务」那条每日提醒驱动（见下面 learner 的口径），守护排得再准那一页也看不到。
排班状态落在
`~/.dsh/schedule-state.json`（`DSH_SCHEDULE_STATE_PATH`，version 2：`jobs` 只装还在排班的任务，
`deleted` 记已删除的 id），优先级高于 `DSH_*_TIME` 环境默认值，改完即时生效（调度线程被唤醒重算，不等守护重启）。

- **删除的语义**：任务定义删不掉（在代码里），`remove` 删的是"这台守护还认这条排班"——它的整行从 `jobs`
  里拿掉（个性化 `time`/`enabled` 与 `runs` 流水一起抹掉），id 记进 `deleted`，停止排班与启动补跑、`nextRunAt` 变 null。
  **排班表与定时任务完全同步**：清单接口不再返回已删除的任务，App 也不再自己过滤——表里有的就是在排的；
  `restore` 只在接口上提供（按 id 点名），恢复后回到代码里的默认时刻重新开始排班。
- 已删除的任务不在清单里，但 `GET /api/v1/schedule/tasks/{id}` 按 id 仍查得到（`task.removed=true`、流水为空），
  对 `enabled`/`time`/`run` 一律回 **409 `conflict`**（中文原因），未知 id 回 404 `unknown-task`。
- **运行流水**：每次跑完（定时、启动补跑、手动、失败重试）都往状态文件里追加一条 `runs`（新→旧，最多
  `schedule.RUN_HISTORY_KEEP=20` 条，结果摘要截到 200 字）。清单接口只给最后一次（`lastRunAt`/`lastOk`/
  `lastResult`/`lastTrigger`），详情接口 `GET /api/v1/schedule/tasks/{id}` 才给整条流水；守护 App 点任务卡
  看的就是这个。删除任务连流水一起清空，恢复后从空记录重新开始。
- 手动运行与定时运行共用同一把任务锁，绝不双跑；回包 `seconds` 在顶层（不在 `task` 里），HTTP 200 只代表
  "跑完了"，成败看 `task.lastOk`。守护侧单次运行硬上限 300 秒，客户端读超时要给到 320 秒。
- `doneToday` 只对本地可判定的任务给值，需要登录上游才能查的一律 `null`（未知），不许渲染成"今天没跑"。
- **learner 的口径**：它的运行记录只由 Harness 侧那条提醒记，`~/.dsh/archive-learner-state.json` 里只留
  专用会话身份两件——`scratchSessionId` 与建它会话时点名的 `agentPreset`（会话的组合在第一条消息之后就被
  Harness 锁死，预设换了只能换会话，不记这一件就判不出过期）；记过的预设与配置不符时守护自动换会话并重绑
  那条提醒，没记过预设的旧状态不猜、不强换。不再自存 lastRun*，两处各记一份必然漂移。`lastResult` 说的是"这一班投递成功"，
  提炼本身在会话里异步跑，成不成看技能落的台账（`GET /v1/archive/ledger`）。默认每天 03:00 投递技能任务，处理未提炼归档。
  `GET /v1/archive/learner` 里 `agentPreset` / `presetStale` 就是这两件的回显，排班字段一律回读 Harness 那条真提醒。
  专用会话被永久删除（正文文件不在）时守护同样换会话并重绑提醒，`scratchMissing` 回显这一判断——否则那条提醒
  会一直绑在不存在的会话上，每天 03:00 投递落空而状态还显示 `enabled=true`。
  Harness 自带的会话内自动化提醒与守护 App 排班目前相互独立；`schedule_create/list/delete` 按会话隔离，不能作为无人值守守护排班的双向同步接口。
  具体提炼与删除仍严格走 `archive-learner` 技能，只有记忆校验、台账回读成功后才调用守护归档接口（内部复用插件删除能力）；失败项保留。

### 新增/改工具面接口的同步清单

五处一起改，漏一处 `validate-contract.py` 就报红（线上 `GET /v1/system?action=validate` 跑的就是同一个脚本）：

1. `unified_daemon/tools.py`：路由分发 + `tool_help()` 的 routes 条目（purpose 要写清参数与 body 形状）。
2. `toolplane/openapi.yaml`：路径、参数、响应、operationId。兼容入口的 operationId 以 `Legacy` 结尾，
   这类路径允许不出现在 `/help`（校验器按此规则放行），其余路径必须与 `/help` 双向对齐。
3. `toolplane/schemas/envelope.schema.json`：仅当 Envelope 结构或 `service` 身份变化时同步。
   `warnings[]` 条目恒为 `{code, message}` 对象，禁止塞裸字符串（schema 已约束，测试已钉住）。
4. 新增错误码/告警码：必须写进 `toolplane/README.md` 的错误码清单（含 HTTP 状态与是否可重试），
   校验器会双向比对——代码有文档没列、或文档列了代码不再抛，都报红。
5. 第三方依赖：系统 `python3` 已带 numpy 2.0.2 / matplotlib 3.9.4；Git 同步只用标准库 + 系统
   `/usr/bin/git`（Xcode CLT），无新增 Python 依赖；`git` 与脚本存在性已挂到 `/health/ready`
   （`checks.git` / `checks.gitScript`）。新增依赖要在此记录，并把可用性探测挂到 `/health/ready`
   （模块内提供 `availability()` 即可）。

## 使用注意事项

- **生命周期边界**：`POST /api/restart` 只重启守护托管的 practice/tunnel 等业务服务，不重启 Harness；Harness 由独立 LaunchAgent `com.dsh.harness` 保活。Harness 的启动、停止、重启只调用 `/api/v1/services/harness/{operation}`，不能用 `/api/restart` 代替。
- 守护程序代码更新后只能由 launchd 重启才会生效：
  `launchctl kickstart -k gui/$(id -u)/com.deepseek.unified-daemon`。重启后必须同时验证：8888 的守护 PID 已变化、`/status` 已出现新字段、3080 Harness 仍健康；不能把 HTTP 连接中断误判为 Harness 被杀。日常只做单服务操作（`/api/v1/services/{id}/{operation}`）。
- 受管服务：practice(19531)、tunnel-relay(3083)、tunnel(10585 frpc)、goose(3000)；harness 由独立 LaunchAgent 托管，tool-service(8888 工具路由) 内嵌于守护进程。
- **设备白名单与隧道拨号地址联动**：8888 管理面与 practice 均"本机回环免校验、非回环来源必须带清单内
  X-Android-ID"（清单 `~/.dsh/practice-device-allowlist`，改后重启 practice 生效）。公网流量经 frpc 转发后
  本与本机调用无法区分，故 frpc 的 13981/16178 两条代理故意拨局域网 IP，让服务识别为非本机来源；
  拉起隧道前守护自动把该地址刷成当前局域网 IP，运行中 IP 漂移则重启隧道（`proc.refresh_frpc_localip`）。
  公网 Harness 10585→3082 保持回环拨号，沿用 dsh-bridge 自带密码门。
- **tool-service(工具路由) 已并入守护进程本体**（2026-08-31 并进程；2026-09-06 起再并入同一 8888 监听，
  /v1/* 仅本机回环来源可调——比原先独立工具监听绑 0.0.0.0 且无鉴权更严）：
  无独立子进程，随守护启停；对其 start/restart 做内置化应答，stop 拒绝（等价于停守护）。
  实现见 `unified_daemon/tools.py`（路由闸门 GatewayHandler），契约见 `toolplane/`，脚本见 `scripts/`。
- **测试/演练写 Agent 插件必须沙箱化**：起演练实例时带 `DSH_PRESET_ROOT=/tmp/xx-root`，产物才不会落进线上预设。
  预设里只要有一个缺 `apply` 导出的插件，Cordis 加载即抛 `invalid plugin`，**所有新建会话都会启动失败**
  （旧会话不受影响——插件是在会话启动时才加载的，所以现象是"老会话能用、新会话建不了"）。
  persist 对这种源码照写但在 `warnings` 里告警，看到告警必须当轮处理；清场后回查
  `~/.dsh/.agent-presets/<preset>/` 与 `agent.cordis.yml` 确认无残留登记。
- **契约与脚本只有一个家**：工具面契约在 `toolplane/`、行情抓取与更新脚本在 `scripts/`，都由本项目持有；
  `~/Library/Application Support/DeepSeekHarness/dsh/` 只留 Harness 安装本体（node_modules、package.json、回退启动脚本 `deepseek-daemon.sh`）。
  改接口后跑 `python3 scripts/validate-contract.py`——线上 `GET /v1/system?action=validate` 跑的就是同一个脚本。
- **harness(3080) 由 LaunchAgent `com.dsh.harness` 独立保活（launchd KeepAlive），守护不拥有它**：
  守护崩溃/升级重启都不影响 Harness；启停控制（8888 的 `/api/v1/services/harness/{op}`）透传 launchctl。
- **Harness 更新由独立 LaunchAgent `com.dsh.harness-updater` 执行**：工具面只写入 `~/.dsh/dsh-updater/request.json` 并等待结果；更新器自身不依赖 8888、3080 或模型。走 **pnpm**（安装树是 pnpm 软链结构，npm 重算会堆溢出）、先删锁再钉 `overrides` 保证 `@deepseek-ai/dsh-*` 整套同版本、装完重打 `安装目录/patches/apply-*.js`，再以「进程稳定 + 首页非 404 + stderr 无新增错误」判定成败，失败自动回滚到更新前的版本与配置（详见 `toolplane/README.md`）。更新期间把 `com.dsh.harness` 临时 bootout，避免 launchd 拿着改到一半的 node_modules 刷崩溃循环。
- 兜底临时目录 `~/Library/Application Support/DeepSeekHarness/ai/.tmp`：守护每天 0 点清掉隔夜未动的条目（默认只留当天；分界取零点而非"往前 24 小时"，否则上午建的文件要等到第三天凌晨才清）；无归属的中间产物放这里。
- **定时排班只有一个循环**：所有到点触发都走 `schedule.py`（一任务一线程），任务本体模块只提供"跑一次"的函数，
  不要再各自起 `*_loop`——旧的多处循环已收拢掉，加回来就会出现同一任务两处排班、时刻改了不生效。
  App 侧的删除也只改排班标记，不动代码里的任务定义；排查"某任务不跑了"先看清单里 `removed`，再看 `enabled` 与
  `~/.dsh/unified-daemon.log` 里那条任务的排班/待命行。

## 开发

```bash
# 语法与导入冒烟（不会启动服务）
python3 -m py_compile unified-daemon.py unified_daemon/*.py
python3 -c "import sys; sys.path.insert(0, '.'); from unified_daemon import control; print(control.control_help()['ok'])"

# 单元测试（unittest，零依赖；tests/ 覆盖 util/cleanup/health/frp88/control/tools/config）
python3 -m unittest discover -s tests -v

# 契约自检：OpenAPI ↔ Envelope schema ↔ 实现路由不漂移
python3 scripts/validate-contract.py
```
