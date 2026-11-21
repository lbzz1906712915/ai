# AI 仓库结构说明

AI 资产唯一正式入口（GitHub: lbzz1906712915/ai）。**所有项目统一在 `Project/` 下管理**，根目录不再散放项目与资产域。

```
ai/
├── AGENTS.md            # 全局硬规则（每次自动加载，只放硬规则，不放资料）
├── README.md            # 本文件：目录结构说明
├── Core/                # ★ 内核：守护后端（2026-11-19 由 Core 迁入），launchd 自启
│   ├── guard.py             # 入口：8888 管理面 + 回环工具路由 /v1/*
│   ├── guard/               # Python 包：快照/探活/排班/记忆/技能/构建/MCP 桥
│   ├── toolplane/           # 工具面契约：openapi.yaml + schemas/
│   ├── scripts/             # 行情抓取 market/、git/、契约校验与索引同步
│   ├── vog/                 # 托管扩展模块：vog-practice 电脑端识别/控制
│   ├── tests/               # 标准库 unittest（904 条）
│   └── state/               # 运行时状态：日志/锁/签到（不入库）
├── assets/              # 只读载荷区
│   ├── runtime/         # 语言与工具链二进制（python/node/sdk/gradle/ffmpeg…，不入库，按 runtime.json 下载）
│   ├── skill/           # 技能真相源：<名称>/SKILL.md + scripts/；外部入口用目录级软链回指
│   ├── Document/        # 文档组件
│   └── api-docs/        # 接口文档生成物（可再生）
├── knowledge/           # ★ 长期记忆真相源（2026-11-19 由 knowledge 迁入）；AI 访问一律走守护接口
├── Project/             # ★ 产品源码目录
│   ├── fangcun/  # 方寸客户端：android/（Gradle 工程）+ desktop/（Tauri）
│   ├── practice/ # 备考应用：practice-front + practice-back（19531）
│   └── music/
├── agents/              # AI agent 资产：mcp（MCP 中枢标准写法）、opencode 配置
├── output/              # 成品文档默认输出区（临时稿一律进 .tmp/）
└── .agents/skills       # 软链 → ../assets/skill：外部 agent 工具的通用技能入口
```

## 动手前定位（改代码先看这一节）

改代码、查问题先在这里定位到具体文件再读，不要 glob/grep 全仓盲扫。文末「禁扫区」在工具层直接拦。

`Core/guard/` 逐文件职责（找文件用，不用 grep）：

```
main.py               入口编排：实例锁、信号、后台线程、HTTP 面
config.py             全局配置（环境变量优先，本机默认兜底）
http_base.py          管理面/工具面共用的请求响应原语
control.py            管理路由与 /help
tools.py              工具面 /v1/* 全部路由（2666 行，按 def 找段）
api/                  子路由：units/services/files/logs/media/system/bridge
units.py              资产台账（服务/定时/运行时/设备/知识/项目）
snapshot.py           状态快照与服务发现
health.py             健康探测（短缓存）
proc.py               受管进程启停与监督
services/             业务数据：行情/公告/财报/情绪/ETF/链条/决策
ports/                上游抓取通道：asr/bili/cninfo/guba/quotes/series/store
schedule.py           所有定时任务的唯一登记处（1056 行）
*_job.py              只留"跑一次"的动作（etf/sentiment/cleanup）
bridge.py             聊天接口层（1210 行）
opencode_bridge.py    拉起并监督 opencode serve
opencode_sessions.py  会话正文解析与删除
opencode_distill.py   每日 03:00 会话提炼
chat_contract.py      serve 事件 → 域事件契约
archive.py            归档链路 /v1/archive
memory.py             长期记忆读写与校验（1272 行）
claims.py             主张层（记忆的原子单位）
search_all.py         唯一检索入口 /v1/search/all
skill_store.py        技能库 CRUD
components.py         组件库索引
documents.py          「文档」页数据源
dream.py / dreams.py  夜间巩固班次与梦境报告
env_control.py        运行时 check/update/rollback（586 行）
env_providers.py      上游版本、下载通道、解包入口（734 行）
runtime.py            跨模块共享的可变进程状态
bootstrap.py          新机运行时装齐
wireless_adb.py       无线调试自动重连
android_mdns_listen.py 无线设备 mDNS 上线监听
files.py              文件浏览（手机壳「文件」页）
imaging.py            SVG → PNG 预览位图
h5_assets.py          扩展工具资源清点与打包
browser.py            书签库 + 服务端代下
websearch.py          联网搜索转发层
mcp_hub.py            stdio MCP 桥（把 /v1/* 桥成 MCP 工具）
bai_proxy.py          b.ai 转发口 8898
opengo_proxy.py       OpenGo 补头转发口 8899
quota_relay.py        额度页 CONNECT 隧道
git_daily.py          每日自动提交推送
repair.py             连接修复编排
cleanup.py            临时目录兜底清理
util.py               时间/子进程/JSON/文本公共封装
log.py                统一轮转日志
platform/             macos.py / windows.py 平台差异
```

安卓端 `Project/fangcun/android/app/src/main/java/com/lbzz/servicemanager/`：

- `ui/shell/` 壳与导航，`ui/feature/<域>/` 各功能页（`home`、`services`、`chat`、`files`、`settings`、`quota`、`reader`、`pomodoro`、`tunnel`、`logs`、`mac`、`audio`、`tools`、`schedule`）
- `ui/components/` 通用组件，`ui/data/` 数据层
- `ControlLink.kt` 与守护通信，`NetAnnouncer.kt` 局域网发现，`update/` 自更新
- 界面改动记 `FEATURE-CHECKLIST.md`；版本在 `app/build.gradle.kts`

检索入口：查内容用 `guard_search_all`（命中按 `ref` 取那段，不摊整篇）；查代码用 `grep` 带 `include=` 收窄扩展名，或直接读上面定位到的文件。

### 禁扫区（不读不扫）

二进制、缓存、运行状态、其他进程的数据，扫进来只白烧上下文，工具层会直接拒：

```
assets/runtime/                              3.8G 运行时二进制（要看版本读 runtime.json）
Core/state/                                  734M 日志/缓存/锁/密钥（小 json 可读，日志只 tail）
.tmp/                                        446M 临时产物（自己落的脚本可按名读，禁整目录扫）
Core/dl/*.apk                                安装包
Core/websearch/node_modules/
Project/fangcun/desktop/src-tauri/target/    5.8G 编译产物
Project/fangcun/desktop/node_modules/
Project/fangcun/android/{app/build,*/build,.gradle}/
Project/practice/practice-back/runtime/      运行日志
agents/opencode/node_modules/
~/.local/share/opencode/*.db                 其他会话的会话库，绝不整表扫
```

看日志只取尾部：`tail -n 100 <log>`，不要 `cat` 整个文件；看状态读对应 JSON 的一个键，不要整份打印。

平台入口（2026-11-05 起**目录级单软链**，增删技能零登记维护）：

- `~/.agents/skills`、`~/AI/Core/state/skills` → `assets/skill`：通用 agent 工具入口（原 `~/.guard` 已整体迁入守护 state 目录，软链别名不再保留）
- 外部工具安装的技能顺着软链直接落进 `assets/skill`，天然进真相源与 git 同步

已删除的多余入口（不得重建）：`~/.claude/skills`、`~/.config/goose`、`agents/crush`、`agents/goose`（含 `~/.zshenv` 的 GOOSE 变量）。

记忆与工具的统一入口（供任意 AI 进程接入）：

- `agents/mcp/guard-hub.json` — 守护中枢 MCP 桥的标准写法（MCP server 指向 `Core/scripts/mcp_hub.py`）；
  任何支持 MCP 的进程（opencode、gemini 等）并入这一条即可用上同一套能力：
  记忆检索/校验/去重、技能 CRUD、归档台账、行情、构建安装、密钥、Git 同步。工具清单由守护能力目录决定，桥自动跟随。
- 非 MCP 进程直接调 `http://127.0.0.1:8888/v1/*`（同机回环免校验），效果等价。
- 已退役：DeepSeekHarness 运行时与其安卓壳工程、Cordis 预设 `agents/agent-presets/`、PI coding agent
  （2026-11-05 连根删除：二进制、`~/.pi`、`agents/pi`、pi-bridge 进程与 pi_distill 定时任务）。
  聊天接口层同日换代为 **Bridge**（命名 CLI 无关，以后换底层 CLI 不改名字）：
  `Core/guard/bridge.py`（守护协议层）+ `guard/opencode_bridge.py`（常驻桥，监听 8897，
  内部拉起并监督 `opencode serve`，守护重启不连坐），底层引擎 OpenCode；
  端点 `/api/v1/bridge/*`，服务槽位 `bridge`；配置真相源 `agents/opencode/opencode.json`
  （`~/.config/opencode` 是指向它的软链），密钥经 LaunchAgent `com.bridge.env` 与 vault 注入。
  能力落点见 `knowledge/ai-repo-layout-and-retired-entries.md`。

已废弃（不得重建）：`/Users/mac/Documents/AI`、`~/Library/Application Support/DeepSeekHarness`（含 `ai`、`dsh`）、
`~/.guard/guard.json`、`~/.dsh-daemon`、`~/.dsh`、`~/Library/Application Support/Goose`、`~/AI/agents/agent-presets`、
`~/AI/agents/pi`、`~/.pi`、`~/.local/bin/pi`（PI 全套，2026-11-05 删除）、
根目录旧路径 `~/AI/memory`、`~/AI/skill`（2026-11-05 已迁入 `assets/`，不得再在根目录散建）。
TRAE（2026-11-15 彻底退役，不得重建）：`/Applications/Trae CN.app`、`~/.trae-cn`、`~/AI/.trae`、
`~/Library/Application Support/Trae CN`、`~/Library/Caches/Trae CN`、偏好设置均已删除；原会话原料提炼落台账后即删除、不留备份，`trae-learner` 技能随之作废。

相关但不在仓库内的运行时位置：

- `~/AI/Core/state/` — 守护程序运行时状态唯一实体路径：日志、api-logs、签到状态、密钥；`~/.guard` 已不存在、不重建（`config.py` 的 `STATE_DIR`、frpc 配置、launchd plist 三处直指这里）
- `ai/Project/practice/` — Practice 备考应用（前端 `ai/Project/practice/practice-front/`、后端 `ai/Project/practice/practice-back/`），独立运行于 19531；由 AI 统一 Git 管理
- `~/AI/.tmp/` — 兜底临时文件目录（守护程序每天 0 点清理 2 天前的条目；已在 `.gitignore` 内）
- `~/Library/LaunchAgents/com.guard.daemon.plist` — 守护程序自启配置

记忆唯一存放处为本仓库 `knowledge/`（AGENTS.md 已硬性规定，其他位置不得有记忆目录、副本或软链接）。
