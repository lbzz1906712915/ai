# DSH Gateway 工具面契约（dsh-gateway @8888 /v1/*，仅本机回环）

本目录承载 DSH Gateway **工具面**的接口契约：`openapi.yaml` + `schemas/envelope.schema.json`。
实现在上一级 `unified_daemon/tools.py`，行情抓取与 Harness 更新脚本在 `../scripts/`；
服务总览与运维说明见项目 `README.md`。网关是一个 Python 进程、一个监听面（2026-09-06 端口统一）：
8888 同时承载管理路由（局域网，Android 管理器）与工具路由（本文件所述，仅本机回环来源可调，
非回环来源访问 /v1/* 一律 403）。

## 面定位

| 面 | 默认地址 | 消费方 | 职责 |
|---|---|---|---|
| 工具路由 | `http://127.0.0.1:8888/v1/*`（仅回环来源） | AI 插件（dsh-tool-service.mjs 等） | 工具 API、Harness 更新、行情、构建安装、插件持久化、Git 资产同步 |
| 管理路由 | `http://127.0.0.1:8888`（/status /api/*） | Android 管理器、人工 | practice / tunnel-relay / tunnel / goose 启停与状态、日志、隧道额度；harness 由 LaunchAgent 托管，tool-service 内嵌于守护进程 |
| Harness Web | `http://127.0.0.1:3080` | 浏览器 / 壳 | DeepSeek Harness 界面；LaunchAgent `com.dsh.harness` 保活，不属于网关进程 |

正式 API 契约以 `openapi.yaml` 为准。工具面响应统一使用 `schemas/envelope.schema.json` 定义的 Envelope（service=dsh-gateway）。

## 最常用接口：更新 Harness

查询状态：

```bash
curl -fsS http://127.0.0.1:8888/v1/dsh
```

更新并重启（默认行为）：

```bash
curl -fsS -X POST http://127.0.0.1:8888/v1/dsh \
  -H 'Content-Type: application/json' \
  -d '{}'
```

装指定版本（回滚演练、按版本固定都用这个）：

```bash
curl -fsS -X POST http://127.0.0.1:8888/v1/dsh \
  -H 'Content-Type: application/json' \
  -d '{"version":"0.1.5-rc.2"}'
```

只安装、不重启：

```bash
curl -fsS -X POST http://127.0.0.1:8888/v1/dsh \
  -H 'Content-Type: application/json' \
  -d '{"restart":false}'
```

更新流程分两段：`scripts/update-dsh.js` 只投递请求并等结果（写 `~/.dsh/dsh-updater/request.json`），
真正干活的是常驻的 `scripts/dsh-updater.js`（LaunchAgent `com.dsh.harness-updater`）。安装器四步：

1. **钉版本**：先删 `pnpm-lock.yaml`，把 `package.json` 与 `pnpm-workspace.yaml` 的
   `overrides: {'@deepseek-ai/dsh-*': 目标版本}` 一起改写。兄弟包互相声明 `^0.1.x`，只要锁文件里
   旧版本仍落在范围内 pnpm 就不再重算，光改 package.json 会装出「CLI 一个版本、231 个兄弟包另一个
   版本」的混装树（2026-09-19 用 0.1.5-rc.1 实测），启动即 `ERR_PACKAGE_PATH_NOT_EXPORTED`。
2. **pnpm install**：绝不用 npm——安装树是 pnpm 的软链结构，npm 会整棵重算，8G 内存下直接 V8 堆溢出。
   pnpm 11 默认不跑依赖安装脚本，被跳过的原生包（node-pty / koffi 等）会自动补进 `allowBuilds` 并重装一次。
3. **重打本地补丁**：`<安装目录>/patches/apply-*.js`（用户改前端的补丁）会被重装覆盖，装完逐个重跑，逐条回报成败。
4. **校验 + 回滚**：重启后要求「3080 有进程、8 秒后还是同一个 pid、首页不是 404、启动后 stderr 无新增
   Error」，任一条不满足就恢复快照、重装原版本并重新拉起，把回滚结果放进 `details.rollback`。
   插件与宿主不兼容（如 `@wenbin_wb/dsh-bridge` 太旧）正是靠这一步兜住的：进程能起、端口能听，但页面 404。

Harness 状态以 3080 真实监听为准（pid 文件仅作缓存）；`com.dsh.harness` 托管时通过 `launchctl kickstart -k`
重启。单次安装超时 7 分钟，客户端等待上限 14 分钟。升级前先看一眼
`~/.dsh/profiles/web` 里的插件是否需要一起升（`dsh-bridge` 的 releaseNotes 会写明宿主兼容区间）。

Agent 侧对应工具：

- `dsh_status`：查看版本和 Web 运行状态
- `dsh_update`：安装最新版本并默认重启 Web
- `dsh_android_build_install`：构建并安装 Android APK
- `dsh_market_query`：查询行情与公告
- `dsh_plugin_persist`：持久化 Agent 插件
- `dsh_git_sync`：盘点或推送 Git 仓库

## 常用接口：盘点与推送 Git 仓库

只读盘点（不写任何东西，用于回答"哪些仓库有改动待推"）：

```bash
curl -fsS -X POST http://127.0.0.1:8888/v1/git/sync \
  -H 'Content-Type: application/json' \
  -d '{"repos":["ai"]}'
```

提交并推送（用户已明确说"推送"即视为授权，不再追问）：

```bash
curl -fsS -X POST http://127.0.0.1:8888/v1/git/sync \
  -H 'Content-Type: application/json' \
  -d '{"repos":["ai"],"apply":true,"message":"说明这次改了什么"}'
```

每个仓库返回一个 `status`：`ready`（有改动待推）、`clean`（无改动）、`pushed`（已推且核对同步）、
`blocked`（安全判定拦下，附 `reason`）、`failed`（某步失败，附 `stage`）、`skipped`（目录不存在）。
`apply=true` 时服务端按顺序做 `add -A` → 退回备份类路径（`.bak` 等备份后缀、`backup/` 目录、非源码文件名含 backup）→ commit →
`push -u origin HEAD` → 回读 `origin/<分支>..HEAD` 确认为 0；调用方只看 `status` 和 `commit`，
不必再自己跑 `git status`、`git log`、`git push` 逐条核对。

安全判定全部本地完成、零网络探测，因此**不需要**每次推送前校验仓库是不是私有：

- `origin` 必须属于本机 GitHub 账号，否则 `blocked`（这条替代"探测仓库可见性"，只是本地字符串比较）；
- 只对**新增**文件做高置信密钥特征检查（私钥头、GitHub/AWS/Slack token），命中即 `blocked` 并列出
  `secretPaths`；已跟踪文件的日常改动不触发检查，凭据仓库（`Secrets`）不会被反复拦；
- 确实要提交含密钥特征的新文件时传 `force=true`，判断责任在调用方。

普通改动一律全量提交（`add -A`）：同仓库里**全部**未提交改动——包括与本次任务无关的遗留改动——
一并收进同一个 commit 推送，不挑选、不拆分；只排除备份。仓库别名表在脚本里
（`ai`、`practice`、`crush`、`MobileClaw`），也接受绝对路径。

## 常用接口：统一密钥库（secret，按分类区分）

所有密钥/配置（GitHub、FRP 隧道、模型提供商、米家、夸克等）统一存进工具服务自管文件
（默认 `~/.dsh/config-vault.json`，可 `DSH_VAULT_FILE` 覆写，0600 权限），**按分类读写**：

```bash
# 列分类（未存过 any 时 count=0）
curl -fsS http://127.0.0.1:8888/v1/secret

# 写 github 分类（整分类覆盖；body 需带 data，对象或数组）
curl -fsS -X POST http://127.0.0.1:8888/v1/secret/github \
  -H 'Content-Type: application/json' \
  -d '{"data":{"token":"ghp_...","pubkey":"ssh-ed25519 AAAA..."},"source":"manual"}'

# 写隧道信息用 frp 分类
curl -fsS -X POST http://127.0.0.1:8888/v1/secret/frp \
  -d '{"data":{"server":{"host":"8.137.213.214","port":1210,"user":"..."},"proxies":[{"remotePort":13981}]}}'

# 需要 GitHub 信息读 github；隧道读 frp（未存时 ok=true 且 data.exists=false）
curl -fsS http://127.0.0.1:8888/v1/secret/github
curl -fsS http://127.0.0.1:8888/v1/secret/frp

# 读/写「Master Token 主令牌」（约定分类名 master-token；读得纯 token 明文）
curl -fsS http://127.0.0.1:8888/v1/secret/master-token
curl -fsS -X POST http://127.0.0.1:8888/v1/secret/master-token \
  -d '{"data":{"token":"ghp_..."},"source":"manual"}'
```

分类名只能是小写字母/数字/连字符（如 `github`、`frp`、`llm`、`xiaomi`、`master-token`），按需增减。约定名 `master-token` 存放「Master Token 主令牌」（GitHub 等高位 token），读取即得纯 token 明文。密钥按用户要求以明文存进该文件——工具路由（/v1/*）仅本机回环来源可调（非回环一律 403，默认即如此），不要把该文件录入任何会推送的仓库。

## 常用接口：板块情绪面（kind=sentiment）

`GET /v1/market?kind=sentiment`：A股情绪面/资金面快照，是"韭菜指数"反推公式的数据层
（方法论见 `ai/memory/leek-index-methodology.md`）。返回：

- `boards`：1000 个板块（496 行业 + 504 概念），每个含 `pctChg`、`turnoverShare`（成交额占全市场比）、
  `mainNet`/`mainNetShare`（主力净流入及强度）、`retailNet`/`retailNetShare`（中单+小单净额，散户代理）；
  `guba=true` 时附板块吧讨论原料 `guba`（当日发帖数/评论数/浏览数/负向标题占比/评论占比/样本帖）；
  `boards=BK0433,BK0475` 只抓指定板块吧（此时可含概念板块）。
- `market`：涨跌平家数、两市成交额、涨停/跌停家数、上涨占比。
- `proxy`：各原料维度的滚动历史分位（0-100，即"韭菜指数"式打分）；历史快照不足 5 个交易日时为 null，
  顶层 `warnings` 出现 `sentiment-history-building`。样本由工具服务进程内定时任务
  （`unified_daemon/sentiment_job.py`，工作日 03:30，`--guba --store`，守护启动时会补跑当日）
  自动积累；样本库是
  SQLite `data/sentiment.db`（`sentiment_store.py`，`DSH_SENTIMENT_DB` 可改位置），只存提炼字段
  （快照表 + 板块每日一行，同交易日覆盖）。接口调用默认只读样本库、不写样本；
  脚本加 `--store` 才写入。资金类历史曾可用 `sentiment_fetch.py --backfill --days 30` 从东财历史接口
  回填，但该 fflow daykline 接口 **2026-09 实测退化**：push2his 被风控直接断连（curl 52），
  push2delay 只回最近 1 天，`--backfill` 实际只能拿到 1 天；讨论类维度
  （发帖/浏览/焦虑）上游不给历史，只能从启用之日起每日积累。
  决策审计（kind=decision）的市场量能分位已改由指数日 K 现算，不依赖样本库。

数据源：东方财富 push2/push2delay（板块资金流、涨跌家数）、push2ex（涨跌停池）、股吧板块吧列表页。
上游风控时会直接断连（curl 52），脚本对 push2 有 push2delay 回退；全量 `guba=true` 约 30-60 秒。

```bash
curl -fsS "http://127.0.0.1:8888/v1/market?kind=sentiment"
curl -fsS "http://127.0.0.1:8888/v1/market?kind=sentiment&guba=true"
```

## 常用接口：A股实时行情（kind=quote）

`GET /v1/market?kind=quote&symbol=600346`：实时快照 + 估值块。`data.valuation` 提供
peDynamic/peLy/peTtm、pb、psTtm、totalShares/floatShares（股）、
totalMarketCapYuan/floatMarketCapYuan（元）、bookValuePerShare，以及东财官方历史分位
peTtmPercentile5y/pbPercentile10y（越大越接近历史高位）；关键字段同步进 `data.summary`。
东财 push2 主渠道（字段已与价格×股本=市值交叉验证），腾讯降级仅 peTtm/pb/市值。
单位见 `valuation.units`；估值分母来自最近报告期（财报口径），非实时。

## 常用接口：买卖决策审计（kind=decision）

`GET /v1/market?kind=decision&symbol=600519`：把两套方法论映射成规则触发清单，单标的"箱体审计 × 市场情绪"
一次拿全。方法论口径与边界在 `ai/memory/liehuo-yanjing-methodology.md`（烈火眼镜箱体低买高卖）和
`ai/memory/leek-index-methodology.md`（韭菜指数判读规则）；脚本 `scripts/market/decision_audit.py`。

返回：

- `liehuo.checks`（烈火眼镜口径，对 symbol 逐条判定）：
  `liehuo-box`（区域选择：500 个交易日箱体位置——≤35% 低买观察区、>70% 卖点区、宽度>60% 判"箱体不成立"）、
  `liehuo-distribution`（出货识别：放量 2 倍 + 涨 5% 两条件齐备才报警，绝不追；缩量小碎步=可持有）、
  `liehuo-volume`（量能水位：当日成交量在近 500 交易日的历史分位，替代 2023 时点的 5000 亿口径）。
- `leek.checks`（韭菜指数口径，对全市场）：
  `leek-breadth`（宽度极端：上涨占比 ≤35% 或跌停 ≥40 为恐慌区；≥75% 且涨停 ≥80 为亢奋区）、
  `leek-turnover`（两市量能历史分位：沪+深指日 K 成交量合计、股数口径，≥90 过热 / ≤15 冰点；
  东财 fflow 历史接口 2026-09 起只回 1 天，分位改由指数日 K 现算、不依赖样本库）、
  `leek-boards`（板块三维交叉：讨论/拥挤分位 ≥85 且上涨=接盘风险；回补 ≥80 且讨论 ≤50=闷声吸筹；
  焦虑 ≥80 且回补 ≤30=出清中；默认取成交额占比前 8，`boards=BKxxxx` 指定自查）。
- `stance`：两套口径的共振标签（低位共振 / 高位共振 / 信号冲突 / 中性 / 区域存疑），只描述规则共振，
  不给买卖指令；`basis` 字段逐条标注来源记忆文件。

参数：`symbol`（6 位 A 股代码，必填）、`kline`（箱体窗口 60-750 交易日，默认 500）、
`guba=true`（附板块吧原料，约 +30-60 秒）、`boards`（逗号分隔 BK 代码，限定板块自查范围）。
每次调用约 10-20 秒（拉 500 日 K + 情绪面），只读样本库不写样本。

```bash
curl -fsS "http://127.0.0.1:8888/v1/market?kind=decision&symbol=600519"
curl -fsS "http://127.0.0.1:8888/v1/market?kind=decision&symbol=sh600519&kline=750&guba=true"
```

## 常用接口：提取 B 站视频内容

`GET /v1/bili?url=<BV号|视频页URL|b23.tv短链>`：返回视频元数据 + 全文转写。
CC 字幕存在时直接取字幕（秒级）；没有字幕就下载音频流，用本机 whisper.cpp（small 模型，
`~/.dsh/models/ggml-small.bin`）转写——音频先 1.5 倍速变速再转写（`DSH_BILI_ASR_SPEED` 可调 0.5-4.0），
每 5 分钟视频约 0.5-1 分钟，长视频等待属正常。
`transcript` 是拼接全文；`segments` 带时间戳（from/to 秒）；`transcriptSource.engine`
标明来源（`cc` 或 `whisper.cpp`），whisper 路径还带 `coverage`（转写覆盖视频时长的比例）。
音频优先 DASH 流，老视频回落旧版 durl（含多段拼接）。部分被风控的视频未登录只发 60 秒试看流，
此时顶层 `warnings` 出现 `bili-audio-partial`（附覆盖比例），transcript 不完整；
给守护进程配置 `DSH_BILI_COOKIE`（B 站 SESSDATA Cookie，加在 launchd
`com.deepseek.unified-daemon` 的 EnvironmentVariables）后重试可取全量。
脚本侧还可能直接透出 `errorCode`：
`INVALID_TARGET`（400，无法解析 BV 号）、`BILI_VIDEO_NOT_FOUND`（404，稿件不存在/仅自见/风控）、
`BILI_TRANSCRIBE_FAILED`（500，转码或转写失败）。

```bash
curl -fsS "http://127.0.0.1:8888/v1/bili?url=BV18J8i6cEji"
```

## 工具服务通用约定

- 工具路由随 8888 单监听运行，仅本机回环来源可调（非回环 403；例外：允许清单设备可读 `GET /v1/market`）。端口只有 `DSH_CONTROL_PORT` 一个旋钮——`DSH_TOOL_SERVICE_PORT` 是双监听时代遗留，已删除。
- 可传 `X-Request-Id`，服务会在响应 Envelope 和响应头中回传。
- 成功响应 HTTP 200；错误响应仍返回 Envelope，`ok=false`，具体原因在 `error.code`、`error.message` 和可选 `error.details`。
- CORS 不再通配：只回显自有来源（本机/局域网/隧道地址）的 Origin，带外部 Origin 的浏览器跨站请求一律 403；原生 App、curl 等不发 Origin 的请求不受影响。
- 更新、构建安装和插件持久化有副作用；行情和状态查询为只读。

## 错误码清单

`error.code` 全集如下（HTTP 状态即 `ToolError` 的 status；`retryable=true` 表示同类请求稍后重试有意义）。
本表由 `unified_daemon/tools.py` 的抛出点维护，`scripts/validate-contract.py` 会校验代码里的码是否都在此表内。

| code | HTTP | retryable | 含义 |
|---|---|---|---|
| `INVALID_ARGUMENT` | 400 | 否 | 字段格式不合法（按 label 指明是哪个字段） |
| `INVALID_BOOLEAN` | 400 | 否 | 布尔参数不是 true/false |
| `INVALID_DATE` | 400 | 否 | since 不是 YYYY-MM-DD |
| `INVALID_INTEGER` | 400 | 否 | 整数参数不是纯数字 |
| `INVALID_JSON` | 400 | 否 | 请求体不是合法 JSON |
| `INVALID_MESSAGE` | 400 | 否 | Git 同步 apply=true 但未给提交信息 |
| `INVALID_PATH` | 400 | 否 | 插件路径越出预设根（含 .. 或绝对路径） |
| `INVALID_REPOS` | 400 | 否 | repos 不是 1-10 个仓库别名/路径，或含非法字符 |
| `INVALID_REQUEST_ID` | 400 | 否 | X-Request-Id 长度不在 1..200 |
| `INVALID_SOURCE` | 400 | 否 | source 不是非空 JavaScript 模块 |
| `INVALID_SYMBOL` | 400 | 否 | symbol 不是 6 位 A 股代码（可带 sh/sz/bj 前缀） |
| `OUT_OF_RANGE` | 400 | 否 | 数值参数越出允许区间 |
| `NOT_FOUND` | 404 | 否 | 接口路径不存在 |
| `PRESET_NOT_FOUND` | 404 | 否 | Agent 预设目录不存在 |
| `PROJECT_NOT_FOUND` | 404 | 否 | project 不在可构建目录里 |
| `MEMORY_UNAVAILABLE` | 503 | 是 | 记忆目录不可读（/v1/memory） |
| `HARNESS_UNAVAILABLE` | 503 | 是 | Harness 本体不可达或 RPC 自签令牌被拒（/v1/archive/*、purge 取消驻留） |
| `DIGEST_UNAVAILABLE` | 503 | 是 | 会话正文解析失败（zstd 解压失败/正文不可读，非"文件不存在"） |
| `ARCHIVE_LEDGER_IO` | 503 | 是 | 提炼台账读写失败（权限/磁盘/内容损坏） |
| `LOOPBACK_ONLY` | 403 | 否 | 工具路由（/v1/*）仅本机回环来源可调，非回环来源拒绝（例外：允许清单设备可读 GET /v1/market） |
| `CROSS_ORIGIN_FORBIDDEN` | 403 | 否 | 浏览器带外部站点 Origin 的跨站请求被拒绝；原生 App/curl 无 Origin 不受影响 |
| `DEVICE_NOT_FOUND` | 409 | 是 | 指定设备未连接或未授权 |
| `DEVICE_BUSY` | 409 | 否 | 目标设备均已标记繁忙，构建安装整单止步（不跑构建）；解除见 POST /v1/android/busy |
| `DEVICE_BUSY_STATE_UNREADABLE` | 500 | 否 | 繁忙状态文件损坏（~/.dsh/device-busy.json），修复或删除后重试 |
| `INVALID_SERIAL` | 400 | 否 | 繁忙标记 deviceSerial 缺失 / 非字符串 / 超 200 字符 |
| `INVALID_BUSY` | 400 | 否 | 繁忙标记 busy 不是布尔值 |
| `INVALID_NOTE` | 400 | 否 | 繁忙标记 note 不是字符串 |
| `BUSY_LIST_FULL` | 500 | 否 | 繁忙清单达到上限（200 条），先解除不用的标记 |
| `PLUGIN_EXISTS` | 409 | 否 | 插件文件已存在且未传 overwrite=true |
| `BODY_TOO_LARGE` | 413 | 否 | 请求体超过上限 |
| `MESSAGE_TOO_LARGE` | 413 | 否 | 提交信息超过长度上限 |
| `SOURCE_TOO_LARGE` | 413 | 否 | 插件源码超过大小上限 |
| `ARTIFACT_NOT_FOUND` | 500 | 否 | 构建成功但 APK 产物不存在 |
| `BUILD_FAILED` | 500 | 否 | Gradle 构建退出码非 0 |
| `CONTRACT_INVALID` | 500 | 否 | 契约校验脚本判定不通过 |
| `INSTALL_FAILED` | 500 | 否 | adb install 失败 / update-dsh 退出码非 0 |
| `INSTALL_VERIFY_FAILED` | 500 | 否 | 安装后 pm path 校验未通过 |
| `INTERNAL_ERROR` | 500 | 否 | 未分类异常兜底 |
| `PLUGIN_WRITE_FAILED` | 500 | 否 | 写插件文件失败（权限/磁盘） |
| `VAULT_WRITE_FAILED` | 500 | 否 | 密钥库写入失败（权限/磁盘） |
| `SCRIPT_MISSING` | 500 | 否 | 项目内脚本缺失（Git 同步脚本未随实现部署） |
| `VALIDATION_FAILED` | 500 | 否 | 契约校验脚本无输出或非零退出 |
| `UPSTREAM_FAILED` | 500 | 否 | update-dsh 退出码非 0 且未自带 code（状态跟随上游） |
| `GIT_SYNC_EMPTY` | 502 | 是 | Git 同步脚本未返回数据 |
| `GIT_SYNC_INVALID_JSON` | 502 | 是 | Git 同步脚本输出不是合法 JSON |
| `BILI_UPSTREAM` | 502 | 是 | B 站提取脚本无输出 / 音频流下载失败（errorCode 透传见上文 /v1/bili 一节） |
| `ANALYSIS_FAILED` | 502 | 是 | 低吸量能分析脚本返回 ok=false（QUOTE_FAILED/INCOMPLETE_DATA 等透传） |
| `UPSTREAM_EMPTY` | 502 | 是 | 上游脚本未返回数据 |
| `UPSTREAM_INVALID_JSON` | 502 | 是 | 上游脚本输出不是合法 JSON |
| `ADB_UNAVAILABLE` | 503 | 是 | 读不到 adb devices 输出 |
| `BUILD_TIMEOUT` | 504 | 是 | Gradle 构建超时 |
| `GIT_SYNC_TIMEOUT` | 504 | 是 | Git 同步（含 push）执行超时 |
| `INSTALL_TIMEOUT` | 504 | 是 | adb install 超时 |
| `UPSTREAM_TIMEOUT` | 504 | 是 | 上游脚本执行超时 |

兼容告警（不算错误，`ok=true` 时出现在 `warnings[]`，条目恒为 `{code, message}` 对象）：

| code | 出现接口 | 含义 |
|---|---|---|
| `PLUGIN_MISSING_APPLY` | `POST /v1/plugins/persist` | 插件已写入，但源码没有 `apply` 导出，Cordis 加载会让新建会话失败 |
| `DEVICE_BUSY_SKIPPED` | `POST /v1/android/build` | 部分目标设备被标记繁忙，本次安装逐台跳过（明细在 `skippedDevices`） |

## 接口校验

```bash
curl -fsS 'http://127.0.0.1:8888/v1/system?action=validate'
```

该校验会检查 OpenAPI 路径、Envelope Schema 以及工具服务实现路由是否同步。行情/目录/系统信息都用一个资源加参数区分：`/v1/market?kind=quote|global|gold|sox|announcement|sentiment|decision`（quote/announcement/decision 带 `symbol`；sentiment/decision 可带 `guba`、`boards`）、`/v1/catalog?kind=capabilities|projects`、`/v1/system?action=version|validate`。
