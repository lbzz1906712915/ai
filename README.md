# AI 仓库结构说明

AI 资产唯一正式入口（GitHub: lbzz1906712915/ai）。**所有项目统一在 `Project/` 下管理**，文稿根目录不再散放项目。

```
ai/
├── AGENTS.md            # 全局硬规则（每次自动加载，只放硬规则，不放资料）
├── README.md            # 本文件：目录结构说明
├── Project/             # ★ 项目统一管理目录
│   ├── guard/    # DSH Gateway（dsh-gateway）：一进程一面（8888：管理路由 + 仅回环的工具路由 /v1/*）
│   │   ├── guard.py        # 入口：8888 管理面（拉活、状态、日志、签到、每日清理）+ 8888 工具路由（/v1/*）
│   │   ├── guard/tools.py  # 工具面实现（行情、构建安装、插件持久化、Harness 更新）
│   │   ├── toolplane/               # 工具面契约：openapi.yaml + schemas/envelope.schema.json
│   │   ├── scripts/                 # 行情抓取 market/、update-dsh.js、validate-contract.py
│   │   └── DSHServiceManager/       # 前端：手机服务管理器 App（com.lbzz.servicemanager）
│   ├── Harness/                 # Harness 安卓壳工程（com.lbzz.harness）
│   └── market-dashboard/        # 行情看板小项目
├── memory/              # 长期记忆：MEMORY.md 为索引入口，active 文件放本目录，archive/history 归档历史
├── skill/               # 技能真相源：skill/<名称>/SKILL.md + scripts/，运行时副本在 ~/.guard/skills/
├── agents/              # 各 AI agent 资产：agent-presets（预设配置，入 git）+ goose（运行数据，不入 git）
├── output/              # 成品文档默认输出区（临时稿一律进 .tmp/）
├── .agents/skills       # 软链 → ../skill：外部 agent 工具的通用技能入口
└── .trae/               # TRAE 工作区入口：skills 软链 → ../skill
```

`GOOSE_PATH_ROOT` / `GOOSE_MOIM_MESSAGE_FILE` 在 `~/.zshenv` 里重定向到 `agents/goose/`
（放 .zshenv 而非 .zshrc，脚本与 agent 开的非交互 shell 也生效，不会再往根目录写 GOOSE/）。

相关但不在仓库内的运行时位置：

- `~/Library/Application Support/DeepSeekHarness/dsh/` — DeepSeek Harness 安装与运行目录（3080 Web GUI；node_modules、package.json 与回退启动脚本
  `deepseek-daemon.sh` 为运行必需，本目录不受 git 跟踪）。网关的工具面契约与抓取/更新脚本已收进
  `Project/guard/`，本目录不再存放网关的接口文档或脚本
- `~/.guard/` — 守护程序运行时状态：日志、api-logs、签到状态、LaunchAgent 指向本仓库的 guard.py
- `ai/Project/practice/` — Practice 备考应用（前端 `ai/Project/practice/practice-front/`、后端 `ai/Project/practice/practice-back/`），独立运行于 19531；由 AI 统一 Git 管理
- `~/AI/.tmp/` — 兜底临时文件目录（守护程序每天 0 点清理 2 天前的条目；已在 `.gitignore` 内）
- `~/Library/LaunchAgents/com.guard.daemon.plist` — 守护程序自启配置

记忆唯一存放处为本仓库 `memory/`（AGENTS.md 已硬性规定，其他位置不得有记忆目录、副本或软链接）。
