# AI 仓库结构说明

AI 资产唯一正式入口（GitHub: lbzz1906712915/ai）。**所有项目统一在 `Project/` 下管理**，文稿根目录不再散放项目。

```
ai/
├── AGENTS.md            # 全局硬规则（每次自动加载，只放硬规则，不放资料）
├── README.md            # 本文件：目录结构说明
├── Project/             # ★ 项目统一管理目录
│   ├── guard/    # DSH Gateway（dsh-gateway）：一进程一面（8888：管理路由 + 仅回环的工具路由 /v1/*）
│   │   ├── guard.py        # 入口：8888 管理面（拉活、状态、日志、签到、每日清理）+ 8888 工具路由（/v1/*）
│   │   ├── guard/tools.py  # 工具面实现（行情、构建安装、记忆、密钥、Git 同步）
│   │   ├── mcp-hub/                  # 中枢 MCP 桥：把 /v1/* 桥成 MCP 工具（stdio，零依赖）
│   │   ├── toolplane/               # 工具面契约：openapi.yaml + schemas/envelope.schema.json
│   │   ├── scripts/                 # 行情抓取 market/、git/、bili/、契约校验与索引同步脚本
│   │   └── DSHServiceManager/       # 前端：手机服务管理器 App（com.lbzz.servicemanager）
│   ├── market-dashboard/        # 行情看板小项目
├── memory/              # 长期记忆：MEMORY.md 为索引入口，active 文件放本目录，archive/history 归档历史
├── skill/               # 技能真相源：skill/<名称>/SKILL.md + scripts/（外部 harness 一律软链回指此处）
├── agents/              # 各 AI agent 资产：pi（PI 配置，入 git）+ mcp（MCP 中枢标准写法）+ crush（运行数据，不入 git）
├── output/              # 成品文档默认输出区（临时稿一律进 .tmp/）
├── .agents/skills       # 软链 → ../skill：外部 agent 工具的通用技能入口
└── .trae/               # TRAE 工作区入口：skills 软链 → ../skill
```

PI 接入（本机统一 agent 运行时）：

- `~/.pi/agent` 软链 → `agents/pi/`；`agents/pi/settings.json`、`mcp.json`、`models.json`、`skills/`、`extensions/` 入 git，
  会话与凭据（`sessions/`、`auth.json`、`models-store.json`）不入 git
- `agents/pi/skills/<名称>` 相对软链 → `../../skill/<名称>`（PI 可用全部技能）
- `agents/pi/mcp.json` 注册 guard-hub（转发守护 8888 的 `/v1/*`：记忆、行情、构建安装、密钥）
- `agents/pi/extensions/memory-gate.ts`：未调 `guard_memory_search` 前拒掉 edit/write/bash；
  bash 真正调用 gradle/gradlew/adb/sdkmanager/avdmanager/emulator 即拒（只看每段命令的第一个词，文档里提到不算）；
  拦截记录 `~/AI/.tmp/pi-policy-violations.log`；紧急绕行 `PI_MEMORY_GATE=off`
- `~/.agents/skills`、`~/.guard/skills` 以及 50 余个外部 harness 目录里的技能条目，都是指向 `skill/` 的软链

记忆与工具的统一入口（供任意 AI 进程接入）：

- `agents/mcp/guard-hub.json` — 守护中枢 MCP 桥的标准写法（MCP server 指向 `Project/guard/mcp-hub/server.mjs`）；
  任何支持 MCP 的进程（PI、Claude Code、qwen、crush、opencode、gemini…）并入这一条即可用上同一套能力：
  记忆检索/校验/去重、归档台账、行情、构建安装、密钥、Git 同步。工具清单由守护能力目录决定，桥自动跟随。
- 非 MCP 进程直接调 `http://127.0.0.1:8888/v1/*`（同机回环免校验），效果等价。
- 守护 App 内的 Pi 聊天走 `PI_CODING_AGENT_DIR=agents/pi`，与 PI 命令行同配置：同一套 MCP 与闸门。
- 已退役：DeepSeekHarness 运行时与其安卓壳工程、Cordis 预设 `agents/agent-presets/`（依赖的 `/v1/dsh`、`/v1/plugins/persist` 接口已不存在），能力落点见 `memory/dsh-harness-retire-and-pi-framework.md`。

已废弃（不得重建）：`/Users/mac/Documents/AI`、`~/Library/Application Support/DeepSeekHarness`（含 `ai`、`dsh`）、
`~/.guard/guard.json`、`~/.dsh-daemon`、`~/.dsh`、`~/Library/Application Support/Goose`、`~/AI/agents/agent-presets`。
`~/.trae-cn/memory` 保留（TRAE 会话原料，由 trae-learner 技能提炼进本仓库，不作平行记忆库）。

`GOOSE_PATH_ROOT` / `GOOSE_MOIM_MESSAGE_FILE` 在 `~/.zshenv` 里重定向到 `agents/goose/`
（放 .zshenv 而非 .zshrc，脚本与 agent 开的非交互 shell 也生效，不会再往根目录写 GOOSE/）。

相关但不在仓库内的运行时位置：

- `~/.guard/` — 守护程序运行时状态：日志、api-logs、签到状态、LaunchAgent 指向本仓库的 guard.py
- `ai/Project/practice/` — Practice 备考应用（前端 `ai/Project/practice/practice-front/`、后端 `ai/Project/practice/practice-back/`），独立运行于 19531；由 AI 统一 Git 管理
- `~/AI/.tmp/` — 兜底临时文件目录（守护程序每天 0 点清理 2 天前的条目；已在 `.gitignore` 内）
- `~/Library/LaunchAgents/com.guard.daemon.plist` — 守护程序自启配置

记忆唯一存放处为本仓库 `memory/`（AGENTS.md 已硬性规定，其他位置不得有记忆目录、副本或软链接）。
