---
name: opencode-harness-context-and-permissions
description: OpenCode 接全局引导层只注入一份 AGENTS.md（instructions 绝对路径，不放软链）、新会话上下文的五样构成与记忆不自动加载、工作区外路径权限确认在端上会悬空
type: reference
scope: global
created: 2026-11-05
updated: 2026-11-07
---
**引导层只注入一份**：`~/AI/AGENTS.md` 是所有 AI 工具唯一引导入口。OpenCode 侧在 `~/AI/agents/opencode/opencode.json` 里写 `"instructions": ["/Users/mac/AI/AGENTS.md"]`，**不要**在 `~/.config/opencode/`（软链到 `~/AI/agents/opencode`）再放一份 AGENTS.md 软链。根因在 OpenCode 1.19.5 的 Instruction 服务：注入路径集合按**路径字符串**去重，用 `path.resolve` 而非 realpath、不解析软链——同一份文件经两条不同路径字符串命中就注入两遍（项目级 `findUp` 从 cwd 往上找 `AGENTS.md`/`CLAUDE.md`/`CONTEXT.md`，cwd 落在 `~/AI` 内时命中 `~/AI/AGENTS.md`，再叠加 config 目录那条软链，恰好两份）。改完必须实测：在目标目录内外各起一次真实会话，问模型系统提示里有几份 `Instructions from:`，不要只看配置文件。其他平台沿用软链回指同一真相源：TRAE 走 `~/.trae-cn/user_rules/agents.md`，`~/.guard/AGENTS.md` 亦软链到 `~/AI/AGENTS.md`；这两个是外部工具自己的入口约定，不影响 OpenCode 去重。

**新会话上下文构成**：默认注入只有五样——内置系统提示、环境块（cwd/workspace/平台/日期/git）、`~/AI/AGENTS.md` 全文、`~/.agents/skills` 与 `~/AI/.agents/skills` 两路软链下的技能清单（仅名称与描述，SKILL.md 正文触发时才装载）、guard-hub MCP 全部工具 schema。**长期记忆内容不自动进上下文**，只能运行时靠 `guard_memory_search` 现查；`.opencode/` 下的 agent/command/skill 目录不存在、无插件、工作区文件内容也不自动读。

**工作区外路径权限**：OpenCode 对工作区根（`~/AI`）之外路径的写/删操作会触发 external_directory 权限确认；守护 App 端没有这个确认的应答界面，请求悬空时工具调用永远挂住（表现为会话卡死、用户等不到返回）。规避口径：写删等有副作用操作一律走工作区根内的实体路径，绝不穿 `~/.agents`、`~/Library` 等外部软链/目录。macOS「完全磁盘访问」能解决**读取**类问题，但它是**按二进制路径记账的**：OpenCode 升级会整个换包目录（2026-11-07 升级 v2.2.6 后旧包 `opencode-ai` 目录消失，真身变成 `/opt/homebrew/lib/node_modules/@opencode/cli/bin/opencode.exe`，`/opt/homebrew/bin/opencode` 只是软链），旧 FDA 条目指向已不存在的死路径、对新进程等于没有授权，看上去"加过 FDA 还弹窗"的根因就是它；升级后必须把新真身路径重新加进 FDA，且只对**新启动**的进程生效（exe 只是该工具的命名习惯，不是 Windows 程序）。系统设置里它没有"弹窗点允许"机制，只能手动添加。全局权限放行已配在 `~/AI/agents/opencode/opencode.json` 的 `"permission": "allow"`（改配置不热加载，新会话才生效；v2.2.6 起新键名是 `permissions` 规则集，旧键兼容执行）。

**Why:** 2026-11-05 排查发现 OpenCode 会话根本收不到全局硬约束，且 `~/.config/opencode/AGENTS.md` 软链在 `~/AI` 内开会话会注入两份同样内容，双倍占上下文。2026-11-06/07 多个会话实测：APP 端形卡死的根因是权限确认发到端上无人应答，一度把 macOS 权限当元凶绕了远路，FDA 加上后读取通了但工作区外删除依旧被端上拦截。

**How to apply:** 给任何 harness 接全局引导层前，先确认它的注入去重键（路径字符串 vs inode），再决定用软链还是绝对路径配置；改完在目标目录内外各实测一次。动手前先看目标路径是否在 `~/AI` 内，不在就换实体落点或交用户在终端执行；会话内命令无故挂起先怀疑权限确认悬空，别再重试同一条命令。`~/AI/Project/practice/AGENTS.md` 已删除（内容是通用纪律重复品）。
