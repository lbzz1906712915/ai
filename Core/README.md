# Guard — 本机唯一常驻网关（guard）

一个 Python 进程、一个监听面（8888，2026-09-06 端口统一），对外即一个服务：

- **管理路由** `http://0.0.0.0:8888`（局域网，Android 管理器使用）：tunnel 启停、
  状态快照、日志、隧道额度。接口自述 `curl http://127.0.0.1:8888/help`（自由 JSON，契约冻结）。
- **工具路由** `http://127.0.0.1:8888/v1/*`（仅本机回环来源可调）：工具 API、
  Android 构建安装。合并自述 `curl http://127.0.0.1:8888/help`（默认只回一级菜单，
  `?module=资产` 取那一组，`?full=1` 全量；工具面详情在 tools 键），
  机器契约见 `toolplane/openapi.yaml`（Envelope schemaVersion 1.1，service=guard）。

- 服务名/版本：`guard` / `2.0.0`（见 guard/config.py，两面共用）
- 自启：LaunchAgent `com.guard.daemon`（launchd 指向本目录 `guard.py`）
- 守护自身日志：`~/.guard/guard.log`（统一 logging，5MB × 3 轮转）
- 服务运行日志：`~/AI/Core/state/logs/unified-{name}.log`
- 服务控制操作日志：`~/.guard/api-logs/{port}.log`

## 架构边界（重要）

- **对外只有一个 HTTP 监听面**（8888：管理路由全员可调按设备白名单校验；工具路由 /v1/* 仅本机回环可调）；
  所有查询/启停/日志/签到/工具调用一律走接口，接口清单与约定以 `GET /help` 为准。
- `guard/` 包是**内部实现**，不对项目外部暴露任何 Python 调用入口；
  其他项目/脚本禁止直接 `import` 本包函数，需要操作服务请调接口。
- 签到、清理、进程监督等后台逻辑由守护进程内部线程自动完成，不对外暴露为方法。

## 目录结构

守护 App 与桌面端在 `~/AI/Project/fangcun/`（android / desktop），不在本目录。

```
guard/
├── guard.py            # 入口 shim（launchd 指向此文件；只做 sys.path + 调 main()）
├── README.md                    # 本说明
├── openapi.yaml                 # 管理面（8888）机器可读契约，与 /help 同步
├── toolplane/                   # 工具路由契约：README.md + openapi.yaml + schemas/
├── scripts/                     # 工具面脚本：git/asset-sync.py 资产同步、validate-contract.py
├── tests/                       # 标准库 unittest；模块覆盖范围以实际 test_*.py 为准
└── guard/              # Python 包（按功能拆分，勿退回单文件）
    ├── __init__.py              # 包边界
    ├── config.py                # GUARD_* 配置与运行时路径
    ├── runtime.py / proc.py     # 进程共享状态与生命周期
    ├── health.py / snapshot.py  # 健康探测、服务发现与状态快照
    ├── control.py / tools.py    # 管理面与本机工具面路由
    ├── http_base.py             # 两面共用的 HTTP 基座：send_json/send_file、跨站与设备闸门、请求体解析
    ├── api/                     # 管理面路由按域拆分（GET/POST 都在域内）：system/media/files/logs/services/bridge 各一个 mixin
    ├── model_store.py / model_catalog.py # 守护侧模型库与清单目录层
    ├── files.py / memory.py / archive.py # 文件、记忆与会话归档
    ├── claims.py                # 主张层：记忆按主张切块，检索/查重/失效/验证落在条上（文件只是容器）
    ├── dream.py / dreams.py     # 夜间巩固班次（审计→合并/补边→反思）与梦境报告读写
    ├── api_spec.py              # 接口文档的入参/出参/示例：解析两份 openapi.yaml
    ├── api_doc_md.py            # 接口文档静态正文：渲染成 assets/api-docs/<模块>.md（改内容不重装 App）
    ├── schedule.py              # 统一排班与运行记录
    ├── cleanup.py / git_daily.py   # 调度任务本体
    ├── frp88.py / tunnel.py     # 隧道平台与运行日志
    ├── quota_relay.py           # 供应商额度定向转发
    ├── bai_quota.py               # b.ai 基线
    ├── log.py / util.py         # 日志和公共方法
    ├── platform/                # 平台适配层：ps/lsof/launchctl/ioreg/dns-sd/afplay 等系统命令只在这里出现
    │                            #   base.py 公共执行器；macos.py 现网实现；windows.py 迁移用等价实现
    └── main.py                  # 实例锁、信号、线程与 HTTP 服务
```

依赖方向单向：`config` 被所有模块引用；`runtime` 被 proc/health/snapshot 等引用；
`control` 只留路由分发、`/help` 与接口文档，具体业务路由在 `api/` 各域 mixin 里聚合
proc/frp88/snapshot/tunnel/health/schedule；`schedule` 只做排班与状态，任务本体在
cleanup/frp88/snapshot 里，它调它们、它们不反向依赖它。改动功能只动对应模块。

系统命令只在 `guard/platform/` 里出现：业务模块调 `platform.listeners()/processes()/metrics()/mdns_browse()/play_audio()…`，
不自己拼 `ps`/`lsof`/`dns-sd`。新增能力先写 `platform/__init__.py` 的门面函数，再在 `macos.py` 与
`windows.py` 各实现一份；某平台没有等价能力时抛 `Unsupported`，由调用方降级，不伪造结果。

Windows 落地前提：脚本按后缀挑解释器（`.ps1`/`.py`/`.bat` 原生，`.sh` 需 Git for Windows 的 bash）；
mDNS 走 `zeroconf`（没装就按"平台无此能力"降级）；运行时登记表写本机私有 `runtime.local.json`，
不覆盖入库的 `runtime.json`；守护自启/自重启需先注册成 Windows 服务或计划任务（`GUARD_SERVICE_NAME`/`GUARD_TASK_NAME`）。

## 配置（环境变量）

可迁移配置走 `GUARD_*` 环境变量，未设置时用本机默认值（launchd 未注入时即默认值）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `GUARD_BASE_DIR` | `/Users/mac/Documents` | 文稿根目录 |
| `GUARD_AI_ROOT` | `~/AI` | AI 资产根：状态、被管项目、临时目录都从这里推导；换机器或把程序包装到别处只改这一个 |
| `GUARD_STATE_DIR` | `~/AI/Core/state` | 守护运行时状态（日志/锁/签到） |
| `GUARD_API_LOGS_DIR` | `~/AI/Core/state/api-logs` | 服务控制操作日志目录 |
| `GUARD_SKIP_MANAGED_SERVICES` | 空 | 置 `1` 只起 HTTP 面、不认领也不启停子服务：并跑演练与打包自检必须带上，否则第二个实例会把线上 tunnel 收掉 |
| `GUARD_EDITION` | `full` | `lite` = Windows 精简版：路由白名单、单元与排班同步裁剪（见 `guard/edition.py`），其余接口 404 |
| `GUARD_TMP_DIR` | `~/AI/.tmp` | 兜底临时目录（每天清掉隔夜未动的条目） |
| `GUARD_TMP_MAX_AGE_DAYS` | `1` | 保留几个**自然日**：1 = 只留当天，2 = 昨天和今天都留 |
| `GUARD_CONTROL_PORT` | `8888` | 控制面端口 |
| `GUARD_INSTANCE_LOCK` | `~/AI/Core/state/guard.lock` | 实例锁；并跑演练时另给路径，避免与真守护互斥 |
| `GUARD_PANEL_ACCOUNT_FILE` | `~/.guard/88frp-account.json` | 88FRP 面板账号 |
| `GUARD_FRPC_CONFIG` / `GUARD_FRPC_RUNTIME_CONFIG` | 项目 `config/frpc-mac.toml` / `~/.guard/frpc/frpc-mac.toml` | 隧道源配置与运行时副本 |
| `GUARD_RUNTIME_ROOT` | `~/AI/assets/runtime` | 自装运行时根：python/node/jdk/gradle/android-sdk/frpc/zstd 全在这里，下面各 `GUARD_*_BIN` 默认值都从它派生 |
| `GUARD_PYTHON_BIN` | `assets/runtime/python/cpython-3.14.10/bin/python3.14` | 守护与子服务统一解释器（plist 里也指这一条；换版本同时改 plist） |
| `GUARD_NODE_BIN` / `GUARD_ADB_BIN` / `GUARD_GRADLE_BIN` / `GUARD_JAVA_HOME` / `GUARD_ANDROID_HOME` | 从 `GUARD_RUNTIME_ROOT` 派生 | 构建工具链真身，换机只改 `GUARD_RUNTIME_ROOT` 或单独覆盖 |
| `GUARD_FFMPEG_BIN` / `GUARD_UV_BIN` | 从 `GUARD_RUNTIME_ROOT` 派生 | 音视频与包管理器真身：B 站转写抽音轨、mlx-whisper 临时环境都取这两条，不裸调 `ffmpeg`/`uv`（PATH 里没有） |
| `GUARD_ASR_PYTHON` / `GUARD_ASR_MODEL` / `GUARD_ASR_HF_ENDPOINT` / `GUARD_ASR_TIMEOUT` | `3.12` / `mlx-community/whisper-large-v3-turbo` / hf-mirror 镜像 / `840` | 本机语音转写（B 站视频没字幕时）：`uv run --with mlx-whisper` 临时环境，模型走 HuggingFace 缓存；直连 huggingface.co 本机不通，默认走镜像 |
| `GUARD_BILI_COOKIE` / `GUARD_BILI_ASR_SPEED` | 空 / `1.5` | B 站登录态（试看/区域限制视频需要）与转写前的变速倍率 |
| `GUARD_DEVICE_ALIASES` | 空（内置 lbzz） | 构建安装的友好设备名，格式 `alias=transport,...` |
| `GUARD_SCHEDULE_STATE_PATH` | `~/AI/Core/state/schedule-state.json` | 定时任务的排班状态（开关/时刻/运行记录/删除标记），优先级高于下面的环境默认值 |
| `GUARD_NIGHTLY_TIME` / `GUARD_DREAM_REFLECT_DAYS` | 04:00 / 7 | 夜间固定链（清理→换新→隧道巡检→签到→记忆巩固→代码推送）的默认触发时刻与反思节拍天数；状态文件 `GUARD_DREAM_STATE_PATH` 记当日战果与上次反思日期 |
| `GUARD_DREAM_ROOT` | `~/AI/output/dreams` | 梦境报告落盘目录（`YYYY-MM-DD.md`）；不进检索、凌晨清理不碰 |
| `GUARD_FRP_SERVER_HOST` | `39.104.66.49` | frps 服务器地址兜底值（发现回包与隧道健康探测共用；运行时以 frpc 配置的 serverAddr 为准） |

## 控制面接口

完整接口清单与调用约定以运行时为准：

```bash
curl http://127.0.0.1:8888/help
```

返回 `ok / service / base_url / auth / conventions / routes / services`。

### 接口契约（机器可读）

`openapi.yaml`（OpenAPI 3.1）是同一份接口清单的机器可读形式，覆盖管理面全部 `/api/v1/*`、
`/help` 与 `/h5`、`/dl` 静态分发，供客户端代码生成（如方寸 Android 端消费 8888 时）、契约校验与工具集成使用。
`/help` 面向人工、openapi.yaml 面向机器，两者与实现保持一致，改动接口时需同步更新。
**条数不写进文档**（改一次接口就漂一次）：要数字就看 `scripts/validate-contract.py` 输出的 `paths` / 方法数，
或直接数 `GET /help?full=1` 的 routes。
常用操作：

| 操作 | 接口 |
|---|---|
| 首页快照（服务/任务/运行时/设备） | `GET /api/v1/snapshot`（旧 `/status` 已下线） |
| 受管单元清单/详情 | `GET /api/v1/units?kind=service,task,...`、`GET /api/v1/units/{id}` |
| 单元动作（唯一通道） | `POST /api/v1/units/{id}/actions/{verb}`，服务 start\|stop\|restart；任务 run\|enable\|disable\|set-time\|remove\|restore |
| 守护级开关（自动拉起） | `GET/POST /api/v1/settings`，body `{"autoRelaunch": true\|false}` |
| 服务日志 | `GET /api/v1/logs?port=10585&limit=20&before=N` |
| 隧道额度 | `GET /api/v1/tunnel/quota` |
| 额度页密钥（App 拿一次后自己直连四家供应商读余额；b.ai 直连不到，另带 Mac 侧借道出口（守护定向转发口优先，Clash 局域网端口兜底），两条路都不通那一行显示「未代理」） | `GET /api/v1/providers/credentials` |
| 隧道签到 | `POST /api/v1/tunnel/checkin` |
| 定时任务清单 | `GET /api/v1/units?kind=task`（只读本地排班与运行记录，不碰上游，秒回；`detail` 即任务行） |
| 单个任务执行情况 | `GET /api/v1/units/{id}`（`detail` + `runs` 最近运行流水 + `runStats` 成败计数） |
| 定时任务管理 | `POST /api/v1/units/{id}/actions/{action}`，action ∈ enable/disable（开关）\| set-time（改时刻）\| run（立即运行）\| remove（删除排班）\| restore（恢复排班） |

### 定时任务（guard/schedule.py）

任务清单是**代码登记**的：`schedule.py` 里 `_register()` 注册的就是全部可排班项，接口不提供新建；
具体有哪些以 `GET /api/v1/units?kind=task` 回包为准，文档不维护第二份名单。排班状态落在
`~/.guard/schedule-state.json`（`GUARD_SCHEDULE_STATE_PATH`，version 2：`jobs` 只装还在排班的任务，
`deleted` 记已删除的 id），优先级高于 `GUARD_*_TIME` 环境默认值，改完即时生效（调度线程被唤醒重算，不等守护重启）。

- **删除的语义**：任务定义删不掉（在代码里），`remove` 删的是"这台守护还认这条排班"——它的整行从 `jobs`
  里拿掉（个性化 `time`/`enabled` 与 `runs` 流水一起抹掉），id 记进 `deleted`，停止排班与启动补跑、`nextRunAt` 变 null。
  **排班表与定时任务完全同步**：清单接口不再返回已删除的任务，App 也不再自己过滤——表里有的就是在排的；
  `restore` 只在接口上提供（按 id 点名），恢复后回到代码里的默认时刻重新开始排班。
- 已删除的任务不在清单里，但 `GET /api/v1/units/{id}` 按 id 仍查得到（`removed=true`、流水为空），
  对 `enable`/`disable`/`set-time`/`run` 一律回 **409 `conflict`**（中文原因），未知 id 回 404 `unit-not-found`。
- **运行流水**：每次跑完（定时、启动补跑、手动、失败重试）都往状态文件里追加一条 `runs`（新→旧，最多
  `schedule.RUN_HISTORY_KEEP=20` 条，结果摘要截到 200 字）。清单接口只给最后一次（`lastRunAt`/`lastOk`/
  `lastResult`/`lastTrigger`），详情接口 `GET /api/v1/units/{id}` 才给整条流水；守护 App 点任务卡
  看的就是这个。删除任务连流水一起清空，恢复后从空记录重新开始。
- 手动运行与定时运行共用同一把任务锁，绝不双跑；回包 `seconds` 在顶层（不在 `task` 里），HTTP 200 只代表
  "跑完了"，成败看 `task.lastOk`。守护侧单次运行硬上限 300 秒，客户端读超时要给到 320 秒。
- `doneToday` 只对本地可判定的任务给值，需要登录上游才能查的一律 `null`（未知），不许渲染成"今天没跑"。

### 新增/改工具面接口的同步清单

五处一起改，漏一处 `validate-contract.py` 就报红：

1. `guard/tools.py`：路由分发 + `tool_routes()` 的 routes 条目（只写 method / path / aliases；
   一句话说明与参数说明一律写进规格的 summary / description / parameters，本表不存第二份）。
2. `toolplane/openapi.yaml`：路径、参数、响应、operationId，以及每条操作的 `summary` + `description`
   （接口语义只写这一处，`guard/api_doc_md.py` 原样渲染进 `assets/api-docs/*.md`，规矩见
   `toolplane/README.md`「接口语义写在哪」）。兼容入口的 operationId 以 `Legacy` 结尾，这类路径允许不出现在 `/help`
   （校验器按此规则放行），其余路径必须与 `/help` 双向对齐。
3. `toolplane/schemas/envelope.schema.json`：仅当 Envelope 结构或 `service` 身份变化时同步。
   `warnings[]` 条目恒为 `{code, message}` 对象，禁止塞裸字符串（schema 已约束，测试已钉住）。
4. 新增错误码/告警码：必须写进 `toolplane/README.md` 的错误码清单（含 HTTP 状态与是否可重试），
   校验器会双向比对——代码有文档没列、或文档列了代码不再抛，都报红。
5. 第三方依赖：守护只用标准库 + pyyaml / pypdf；Git 同步走系统
   `/usr/bin/git`（Xcode CLT），无新增 Python 依赖。新增依赖要在此记录
   （原 `/health/ready` 就绪探针路由已随冗余接口删除，不再提供统一挂载点）。

## 使用注意事项

- **生命周期边界**：`POST /api/restart` 只重启守护托管的 tunnel 等业务服务。
- 守护程序代码更新后只能由 launchd 重启才会生效：
  `launchctl kickstart -k gui/$(id -u)/com.guard.daemon`。重启后必须验证：8888 的守护 PID 已变化、`/api/v1/snapshot` 已出现新字段。日常只做单服务操作（`/api/v1/units/{id}/actions/start` 等）。
- 受管服务：tunnel(10585 frpc 日志键)、bridge(8897 聊天桥)、
  websearch(18893 联网搜索上游)；tool-service(8888 工具路由) 内嵌于守护进程。
  `DETACHED_SERVICES`（bridge、websearch）在守护停机时不回收：守护升级不该砍掉在途对话轮次或在途搜索。
- **联网搜索（websearch）**：上游是固定版本装在 `Core/websearch/node_modules` 下的
  `open-websearch`（Node，免密钥爬公开结果页，**自身零鉴权**）。守护只让它绑 `127.0.0.1:18893`，
  对外一律走管理面 `/api/v1/websearch/*` 与工具面普通 HTTP `GET /v1/search|/v1/search/fetch`，
  白名单与 Envelope 都在守护这一侧；**不得把它绑到 0.0.0.0 或加进 frpc 端口表**。
  引擎按本机网络实测锁在 `baidu,bing`（`GUARD_WEBSEARCH_ALLOWED_ENGINES` 可覆盖）；换网络面（如挂代理）时
  要重新实测再放开。上游升级：`cd Core/websearch && npm install open-websearch@<版本>` 后
  重启该服务（`POST /api/v1/units/websearch/actions/restart`），版本号钉在 `websearch/package.json`，
  不跟随 `@latest` 漂移。运行日志 `state/logs/unified-websearch.log`，接口日志按端口落
  `state/api-logs/18893.log`（守护 App 点"联网搜索"服务卡看的就是这条流）。
- **设备白名单与隧道拨号地址联动**：8888 管理面与文件管理均"本机回环免校验、非回环来源必须带清单内
  X-Android-ID"（清单 `~/AI/Core/state/device-allowlist`，改令牌后重启守护生效）。公网流量经 frpc 转发后
  与本机调用无法区分，故 frpc 的 16178 代理故意拨局域网 IP，让服务识别为非本机来源；
  拉起隧道前守护自动把该地址刷成当前局域网 IP，运行中 IP 漂移则重启隧道（`proc.refresh_frpc_localip`）。
- **tool-service(工具路由) 已并入守护进程本体**（2026-08-31 并进程；2026-09-06 起再并入同一 8888 监听，
  /v1/* 仅本机回环来源可调——比原先独立工具监听绑 0.0.0.0 且无鉴权更严）：
  无独立子进程，随守护启停；对其 start/restart 做内置化应答，stop 拒绝（等价于停守护）。
  实现见 `guard/tools.py`（路由闸门 GatewayHandler），契约见 `toolplane/`，脚本见 `scripts/`。
- **契约与脚本只有一个家**：工具面契约在 `toolplane/`、脚本在 `scripts/`，都由本项目持有。
  改接口后跑 `python3 scripts/validate-contract.py`。
- 兜底临时目录 `~/AI/.tmp`：守护每天 0 点清掉隔夜未动的条目（默认只留当天；分界取零点而非"往前 24 小时"，否则上午建的文件要等到第三天凌晨才清）；无归属的中间产物放这里。
- **定时排班只有一个循环**：所有到点触发都走 `schedule.py`（一任务一线程），任务本体模块只提供"跑一次"的函数，
  不要再各自起 `*_loop`——旧的多处循环已收拢掉，加回来就会出现同一任务两处排班、时刻改了不生效。
  App 侧的删除也只改排班标记，不动代码里的任务定义；排查"某任务不跑了"先看清单里 `removed`，再看 `enabled` 与
  `~/.guard/guard.log` 里那条任务的排班/待命行。

## 开发

```bash
# 语法与导入冒烟（不会启动服务）
python3 -m py_compile guard.py guard/*.py
python3 -c "import sys; sys.path.insert(0, '.'); from guard import control; print(control.control_help()['ok'])"

# 单元测试（unittest，零依赖；tests/ 覆盖 util/cleanup/health/frp88/control/tools/config）
# -t . 不能省：少了它 tests/__init__.py 的"状态目录指到临时目录"闸不执行，单测会写线上状态
python3 -m unittest discover -s tests -t . -v

# 契约自检：OpenAPI ↔ Envelope schema ↔ 实现路由不漂移
python3 scripts/validate-contract.py
```

### 复用与封装（硬规则）

**优先级高于任何风格偏好：同一个方法只写一次，写进单独的文件，用的时候 import。**

- 判据不是"这函数只有十行"，而是**语义只有一个**：同一份限流、同一套 UA、同一条渠道降级链、同一种缓存 TTL，
  出现第二份就删旧改引用，不并行维护两套。
- 落点固定，同一件事不许出现在两个层级：
  - `guard/ports/`：出站世界——HTTP 抓取、adb、git、node、隧道、LLM。
  - `guard/services/`：业务流程与算法，不碰 HTTP、不碰 argv、不起 Python 子进程。
  - `guard/common/`：纯函数（时间、编码、数值、文本清洗）。
  - `guard/api/`：HTTP 形状（入参模型、响应映射）。
- 一个数据源一个 adapter，一个外部协议一个 `Protocol` 定义；测试用 Fake 实现，生产代码不自己拼请求。
- 基址、超时、并发度、限流间隔、缓存 TTL 一律进配置，函数体里不写字面量：换渠道/换基址只改一处。
- 能力函数不 `print`、不读 `argv`、不自己起 Python 子进程；返回结构化结果，错误抛带错误码的异常。
- **机械闸门**：`scripts/check_reuse.py` 随 `scripts/check.sh` 每次必跑——AST 归一化后比对函数体指纹，
  跨文件重复实现直接报红；同时禁止 `services/` 里出现 `import subprocess` / `import fastapi`、禁止 `print(`、
  禁止硬编码 IP 与端口。

为什么这么定：本仓库曾经把 `http_get` 写了 4 份、5 个脚本各自 `curl` 子进程、2 份各自的 `.cache` 目录；
改一处限流要翻 4 个文件。这条规则的收益不在"代码短"，而在下次改动只改一个地方。

### 运行时与命令执行（硬规则）

**执行器路径只从 `guard/config.py` 取，脚本和命令不依赖 `PATH`。**

- `NODE_BIN`、`ADB_BIN` 这类常量由 `_runtime_bin()` 统一解析，`GUARD_*_BIN` 可覆盖；
  音视频/包管理器（`FFMPEG_BIN`、`UV_BIN`）同规则，升级运行时只改默认串一处，别处不写版本号。
- 守护内部起子进程用这些常量；手写脚本、一次性验证同样 `from guard import config`，
  不裸调 `node` / `npx` / `python3` / `adb` / `ffmpeg` / `uv`。需要让第三方工具（mlx-whisper、
  yt-dlp 这类内部直接 exec `ffmpeg` 的）找到它们时，用 `config.child_env()` 拿 PATH。
- 文档、技能、注释里提到执行器时也一样：说"用守护的运行时"，不抄具体路径。
- 原因：本机 `PATH` 不含 node/npx，运行时全在 `~/AI/assets/runtime/`；
  裸调或写死路径只在这一台、这一版上碰巧能跑。

## 打包（解压即用的程序包）

### macOS

```bash
python3 scripts/build_dist.py            # 打包
python3 scripts/build_dist.py --verify   # 打包 + 解压到临时目录用备用端口真跑一遍
```

产物在 `~/AI/output/dist/`：`方寸-<版本>-<arch>.zip`，解压得到 `方寸.app` 与 `使用说明.md`。

- 包里带内嵌 CPython 3.12 运行时与依赖（pyyaml / pypdf / zeroconf），不需要系统 Python、不需要 pip；
  启动器 `Contents/MacOS/fangcun` 用**包内**解释器，并把 `GUARD_PYTHON_BIN` 指向它，
  守护内部起的 Python 子进程跟着用同一个解释器。
- 业务数据不进包：`state/`、`dl/`、`data/`、`vog/` 一概不拷，运行时仍读 `~/AI`（`GUARD_AI_ROOT` 可改）。
- `Contents/Resources/install.command` 装成开机自启（LaunchAgent，标签沿用 `com.guard.daemon`，
  所以 App 里的启停按钮不用改）；`uninstall.command` 卸载并还原旧配置。
- `--verify` 会用 `GUARD_SKIP_MANAGED_SERVICES=1`、临时状态目录与备用端口（18999 起）起一遍，
  只验 `/api/v1/snapshot`、`/help`、定时任务单元清单与日志无 Traceback，跑完自己关掉——**不会**碰线上子服务。
- 首次安装要在「系统设置 → 隐私与安全性 → 完全磁盘访问权限」里给 `方寸.app` 授权一次
  （launchd 起的进程拿不到终端已有的授权）。

### Windows（精简版）

只能在 Windows 上打（内嵌运行时是目标平台的二进制），CI 用 `windows-latest`：

```powershell
python scripts/build_dist.py --target windows --verify
```

产物是 `方寸-<版本>-win64.zip`：解压得到 `app/`（程序本体）、`python/`（内嵌 CPython）、
`site-packages/`、`run-guard.cmd` 与 `install.ps1`。安装脚本写 `config.local.cmd`
（数据根/端口）、装 OpenCode 引擎、注册计划任务 `FangcunGuard`；不需要管理员。

精简版就是同一份代码加 `GUARD_EDITION=lite`：只留 App 的聊天/文件/技能/规则/模型/
单元/定时任务与记忆/归档，其余接口在入口直接 404，`/help` 与 `/api/v1/tools` 里也看不到。
细节见 [packaging/windows/package/使用说明.md](packaging/windows/package/使用说明.md)。

## 改完怎么验

一条命令，五道闸门：`bash scripts/check.sh`（想指定解释器就加 `GUARD_PYTHON_BIN=...`）。

1. 语法与导入冒烟：每个模块都能编译、都能 import。
2. 单元测试：`tests/` 全跑。
3. 契约自检：`openapi.yaml` / `toolplane/openapi.yaml` 与实现三方比对。
4. 复用与分层闸门：跨文件重复实现、层级越界、`print`、硬编码 IP 端口。
5. golden 形状快照：对着**正在跑的守护**逐条比对响应形状（守护没起就自动跳过）。

golden 只锁形状不锁取值——余额、pid、会话数这些每次刷新都变的数字逐值比对必然红，
真正会被重构打坏的是结构（字段没了、嵌套换了、`ok` 从 true 变成 "true"）。所以快照里
记的是字段集合、嵌套层次和类型；`fetchedAt`/`requestId`/`pid` 一类易变键先摘掉再比，
按 Session ID 当键的台账、按「名字-pid」当键的临时进程表按映射处理，不逐键录。

改了契约（加字段、删字段、换类型）：跑 `scripts/golden.py record` 重录，
并在提交信息里写清改了什么、为什么。**不要手改 `tests/golden/routes.json`**——
它是机器录出来的，手改等于把闸门改成装饰。
