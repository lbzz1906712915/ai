---
name: ai-asset-single-source
description: AI 资产仓库 ~/AI 是唯一配置源，外部 harness 目录一律软链回指；PI 已退役删除，聊天接口层留作 CLI 迁移骨架
type: reference
scope: global
created: 2026-10-29
updated: 2026-11-05
---
配置真相源只有 `~/AI`（技能 `assets/skill/`、记忆 `assets/memory/`、项目 `Project/`），2026-11-05 起记忆与技能收进 `assets/` 封装区，根目录不再散放。本机现只用 TRAE：`~/.trae-cn/skills`、`~/.agents/skills`、`~/.guard/skills` 均为**目录级软链**整条指向 `~/AI/assets/skill`，增删技能零登记维护；原 `~/.trae-cn/skills` 下 3 个本地真目录（json-canvas、obsidian-markdown、report-page）已并入真相源。ego-browser 的真相源是 `~/AI/assets/skill/ego-browser`（`~/.local/share/ego/ego-skills` 改指此处）。已删除的多余/孤儿入口：`~/.claude/skills`、`~/.config/goose`、`agents/crush`、`~/.zshenv` 的 GOOSE 变量、`~/.guard/guard.json`、`~/.dsh-daemon`、`~/.dsh`、`~/Library/Application Support/Goose`。`~/.trae-cn/memory` 保留：它是 TRAE 会话原料，交给 trae-learner 技能提炼进本仓库，不是平行记忆库。

PI coding agent 已于 2026-11-05 连根删除（二进制 `~/.local/bin/pi`、`~/.pi`、`~/AI/agents/pi`、pi-bridge 进程、`pi_distill` 定时任务、`pi-session-distill` 技能，不留备份），不得重建；它的 memory-gate 扩展曾把"先查记忆再动手"做成机制，后续 CLI（OpenCode）迁移时要恢复同等纪律闸门。守护代码里的聊天接口层（`/api/v1/pi/*` 端点与 `pi_chat`/`pibridge` 模块、`config.PI_*` 常量）按用户裁定**暂不删除**，作为换 CLI 时的迁移骨架——端上契约与轮次缓冲复用，只换底层桥实现；迁移完成后这些骨架与常量一并清理。

本地构建还有一层闸门：`DSHServiceManager/gradlew` 与 `build-install-debug.sh` 要求环境变量 `GUARD_BUILD_ALLOW=1`，只有守护 `guard/tools.py` 调构建时带；人工确需本地构建可自行设置该变量。

**Why:** 2026-10-29 发现 54 份 ego-browser 副本、20 条指向已删目录的技能软链、指向已删 DeepSeekHarness 的 `~/.guard/skills`，以及只存在于软规则、无人强制的执行顺序——同一份配置在多个地方漂移，agent 也就有了绕过路径。

**How to apply:** 新增或迁移任何 harness 配置前先看 `~/AI` 有没有；外部一律软链回指，不复制；行为约束优先做成机制（扩展闸门 + 构建闸门），别只写进 AGENTS.md。
