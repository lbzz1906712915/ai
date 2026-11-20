---
name: ~/AI 仓库布局与退役项（已退役）
description: ~/AI 唯一真相源的目录布局与退役痕迹——assets 封装区、外部 harness 一律软链、方寸两端在 Project/fangcun
aliases: 目录布局, 仓库结构, 软链, 退役, AI 目录, 真相源, output 不入库
type: reference
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-3dcb4d kind=rule since=2026-11-05 links=- -->
### 配置真相源只有 `~/AI`（技能 `assets/skill/`、记忆 `kn…
配置真相源只有 `~/AI`（技能 `assets/skill/`、记忆 `knowledge/`、项目 `Project/`），2026-11-05 起记忆与技能收进 `assets/` 封装区，根目录不再散放。新建的工具与代码项目一律落 `~/AI/Project/<项目名>/`，不建在 `~/Documents`、`~/Desktop` 等文稿目录（用户原话：「不要把工具放在 Document 里面……优先放在我的资产目录里面并且记住我的偏好」）；只有一次性临时产物放 `~/AI/.tmp/`。动手前先读 `ai/README.md` 并 `ls ai/Project/` 对齐命名与归属；发现文稿目录已有项目目录时迁移到 `Project/` 并**重建 venv**（venv 内是绝对路径，直接移动会失效），完成后明确告知最终落位路径。

<!-- claim: id=C-42d50e kind=rule since=2026-11-15 links=- -->
### 外部 harness 目录一律软链回指、零副本
外部 harness 目录一律软链回指、零副本：现役只剩 `~/.agents/skills` 一条目录级软链整条指向 `~/AI/assets/skill`（`~/AI/.agents/skills` 是仓库内同指入口），增删技能零登记维护；原 `~/.trae-cn/skills` 下 3 个本地真目录（json-canvas、obsidian-markdown、report-page）已并入真相源；ego-browser 真相源是 `~/AI/assets/skill/ego-browser`（`~/.local/share/ego/ego-skills` 改指此处）。已删除的多余/孤儿入口：`~/.claude/skills`、`~/.config/goose`、`agents/crush`、`~/.zshenv` 的 GOOSE 变量、`~/.guard/guard.json`、`~/.dsh-daemon`、`~/.dsh`、`~/Library/Application Support/Goose`、`~/.config/opencode` 目录（真实文件在 `~/AI/agents/opencode`）。TRAE 已于 2026-11-15 彻底退役：应用 `/Applications/Trae CN.app`、`~/.trae-cn`、`~/AI/.trae`、`~/Library/Application Support/Trae CN`、`Caches/Trae CN` 与偏好设置全部删除，`~/.trae-cn/memory` 原料删除前已逐条提炼落台账，无备份留存；trae-learner 技能随之作废，不得重建这些路径与入口。

<!-- claim: id=C-c32069 kind=judgment since=2026-11-07 links=- -->
### 守护运行时状态目录（约 717MB，含 config-vault.json、co…
守护运行时状态目录（约 717MB，含 config-vault.json、control-token、adb-keys 等密钥类文件）唯一实体路径是 `/Users/mac/AI/Core/state`；2026-11-07 复核 `/Users/mac/.guard` 已不存在、**没有软链回指**（用户定案「不再软链到旧位置」），config.py 的 `STATE_DIR` 默认值、frpc 配置路径、launchd plist 的 StandardErrorPath 三处全部直指实体路径。目录内 `AGENTS.md`、`skills` 两条软链回指 `~/AI`。已删除 `.agent-presets/`（Cordis 预设，已退役）及全部 `*.bak*` 残留。`~/AI/.gitignore` 已有 `Core/state/`，不可移除，git 同步前勿加反例。实体路径在 opencode 工作区根内，不会触发外部目录权限确认；还在写 `~/.guard` 的代码/文档是没清完的残留，见到就修。

<!-- claim: id=C-270baf kind=rule since=2026-11-05 links=- -->
### 已退役、不得重建
已退役、不得重建：PI coding agent 2026-11-05 连根删除（二进制 `~/.local/bin/pi`、`~/.pi`、`~/AI/agents/pi`、pi-bridge 进程、`pi_distill` 定时任务、`pi-session-distill` 技能，不留备份）；DeepSeekHarness 与其安卓壳工程 `Project/Harness`、Cordis 预设 `agents/agent-presets/` 2026-10-29 整体退役（运行时目录不存在，预设脚本 import 的 `@deepseek-ai/dsh-tools` 路径失效，守护侧没有 `/v1/dsh` 与 `/v1/plugins/persist`）。原 Harness 壳能力的落点：WebView 包 AI 前端/网关自发现/自动登录注入 → 守护 App 改原生页（工具宫格、服务、日志、文件、额度、API 自述、Bridge 聊天），Practice 仍是 WebView 壳但登录改走回环免校验＋X-Android-ID 白名单，不再注入 token；打开文件与外链交系统浏览器 → Practice 壳保留 `ACTION_VIEW`，守护 App 走原生接口；输入法组合态处理 → 结论留在端上输入记忆里，Harness 壳已删、Practice 壳未实现，再遇输入丢失按该条补；记忆检索 → MCP 中枢 `guard_memory_search`；工具服务 → 守护 `/v1/*` 与 MCP 桥 `Core/scripts/mcp_hub.py`（2026-11-15 起 Python 实现，Node 版 `mcp-hub/server.mjs` 已删除）；Agent 预设（狗蛋/Cordis）→ 删除，改由 Bridge 的 OpenCode 配置承担，别重建 `~/.dsh/.agent-presets/`。

<!-- claim: id=C-cc2e72 kind=judgment since=2026-11-06 links=- -->
### 构建闸门
构建闸门：`Project/fangcun/android/gradlew` 与 `build-install-debug.sh` 未带 `GUARD_BUILD_ALLOW=1` 时退出码 2 直接拒绝，该变量只由守护 `guard/tools.py` 调构建时内部注入，**不是给调用方用的路**。Android 构建装机的唯一路径是守护 MCP 工具 `guard_android_build_install`（project=service-manager）：被闸门拒绝就直接改走 MCP 工具，不要重试、不要翻 JDK、不要试图解除闸门。2026-11-06 起闸门的旁路提示只在真实终端（stderr 是 tty）追加打印，AI 调用看不到这行。

<!-- claim: id=C-36848c kind=judgment since=2026-11-15 links=- -->
### 方寸的两端与后端分开放（2026-11-15 用户定）
**方寸的两端与后端分开放（2026-11-15 用户定）**：`~/AI/Project/fangcun/` 下 `android/`（原 `Core/GuardServiceManager`，Gradle 工程、包名 com.lbzz.servicemanager）与 `desktop/`（原 `Project/fangcun-desktop`，Tauri＋React）并列，一屏看清两个客户端。后端 `~/AI/Core/` 不下沉进 fangcun：它同时管 `/dl` 发布、MCP 中枢、717MB `state/` 与 launchd／frpc 的绝对路径，搬它只有断链风险。换目录只需改 `guard/tools.py` 里 `PROJECTS['service-manager']['root']` 一处（已指 `AI_ROOT/Project/fangcun/android`），MCP 的 `project=service-manager` 参数不变；改动后守护进程要重启一次才认新路径。**Why:** 客户端与管理服务混在一个目录里，找 App 得先想到去 guard 里翻；**How to apply:** 新增第二个客户端放 `fangcun/` 下，后端能力仍留 `guard/`。

<!-- claim: id=C-3da974 kind=rule since=2026-10-29 links=- -->
### ~/AI/output/` 整目录不入库
`~/AI/output/` 整目录不入库：`.gitignore` 第 52 行 `output/` 保持原样，成品文件只在本地留存，要同步就单独复制到目标仓库，别为了让某个产物进 git 去删这条忽略规则。

**Why:** 2026-10-29 发现 54 份 ego-browser 副本、20 条指向已删目录的技能软链、指向已删 DeepSeekHarness 的 `~/.guard/skills`，以及只存在于软规则、无人强制的执行顺序——同一份配置在多个地方漂移，agent 也就有了绕过路径。退役的是壳和运行时，不是方法论：记忆检索、工具调用、构建纪律这些"以接口参与 AI 进程"的做法要留在 MCP＋守护工具面这条线上。

**How to apply:** 新增或迁移任何 harness 配置前先看 `~/AI` 有没有；外部一律软链回指不复制；新增 AI 进程接入时按 `agents/mcp/guard-hub.json` 的写法把守护中枢挂成 MCP server，需要别的形态就调守护 `/v1/*`，不要写一次性胶水脚本或重建已退役目录。行为约束优先做成机制（扩展闸门＋构建闸门），别只写进 AGENTS.md。状态文件读写一律用实体路径。
