---
name: ai-asset-single-source
description: AI 资产仓库 ~/AI 是唯一配置源，外部 harness 目录一律软链回指，PI 用扩展把执行纪律变成闸门
type: reference
scope: global
created: 2026-10-29
updated: 2026-10-29
---
配置真相源只有 `~/AI`（技能 `skill/`、记忆 `memory/`、项目 `Project/`、PI 配置 `agents/pi/`）。本机其它 harness 目录（`~/.claude`、`~/.qwen`、`~/.codeium`、`~/.config/crush` 等 50 余个）里的技能条目一律是指向 `~/AI/skill` 的软链，不再各存副本；`~/.agents/skills`、`~/.guard/skills` 同理。ego-browser 的真相源是 `~/AI/skill/ego-browser`（上游 app 内副本随 app 移除已消失，`~/.local/share/ego/ego-skills` 改指此处）。已删除的孤儿配置：`~/.guard/guard.json`（旧 DeepSeekHarness 服务登记，路径全失效）、`~/.dsh-daemon`、`~/.dsh`、`~/Library/Application Support/Goose`（Goose 已卸载）。`~/.trae-cn/memory` 保留：它是 TRAE 会话原料，交给 trae-learner 技能提炼进本仓库，不是平行记忆库。

PI 接入方式：`~/.pi/agent` 软链到 `~/AI/agents/pi`；`agents/pi/skills/*` 相对软链到 `../../skill/*`（PI 可用全部技能）；`agents/pi/extensions/memory-gate.ts` 把两条纪律变成机制——未调 `guard_memory_search` 前拒掉 edit/write/bash（read/find/grep/ls 放行），bash 命中 gradle/gradlew/adb/sdkmanager/avdmanager/emulator 即拒（识别变量拼接绕过），每次拦截记 `~/AI/.tmp/pi-policy-violations.log`；`agents/pi/mcp.json` 注册 guard-hub 转发守护 `/v1/*`。PI 的上下文靠 cwd 向上查找 AGENTS.md：`~/AI/AGENTS.md` 只在 `~/AI` 目录树内的会话自动注入；agent 目录再放同文件会与祖先路径重复注入（pi 按路径字符串去重，符号链接不合并），所以不放。

本地构建还有一层闸门：`DSHServiceManager/gradlew` 与 `build-install-debug.sh` 要求环境变量 `GUARD_BUILD_ALLOW=1`，只有守护 `guard/tools.py` 调构建时带；人工确需本地构建可自行设置该变量。

**Why:** 2026-10-29 发现 54 份 ego-browser 副本、20 条指向已删目录的技能软链、指向已删 DeepSeekHarness 的 `~/.guard/skills`，以及只存在于软规则、无人强制的执行顺序——同一份配置在多个地方漂移，agent 也就有了绕过路径。

**How to apply:** 新增或迁移任何 harness 配置前先看 `~/AI` 有没有；外部一律软链回指，不复制；行为约束优先做成机制（PI 扩展 + 构建闸门），别只写进 AGENTS.md。
