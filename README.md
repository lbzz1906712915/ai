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
