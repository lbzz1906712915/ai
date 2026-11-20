---
name: opencode-harness-context-and-permissions（已退役）
description: OpenCode 接全局引导层只注入一份 AGENTS.md（instructions 绝对路径，不放软链）、新会话上下文的五样构成与记忆不
aliases: OpenCode 配置, AGENTS.md 注入, 上下文, 权限确认, harness
type: reference
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-99e4f5 kind=rule since=2026-11-15 links=- -->
### 引导层只注入一份
**引导层只注入一份**：`~/AI/AGENTS.md` 是所有 AI 工具唯一引导入口。OpenCode 侧在 `~/AI/agents/opencode/opencode.json` 里写 `"instructions": ["/Users/mac/AI/AGENTS.md"]`，**不要**在 `~/.config/opencode/`（软链到 `~/AI/agents/opencode`）再放一份 AGENTS.md 软链。根因在 OpenCode 1.19.5 的 Instruction 服务：注入路径集合按**路径字符串**去重，用 `path.resolve` 而非 realpath、不解析软链——同一份文件经两条不同路径字符串命中就注入两遍（项目级 `findUp` 从 cwd 往上找 `AGENTS.md`/`CLAUDE.md`/`CONTEXT.md`，cwd 落在 `~/AI` 内时命中 `~/AI/AGENTS.md`，再叠加 config 目录那条软链，恰好两份）。改完必须实测：在目标目录内外各起一次真实会话，问模型系统提示里有几份 `Instructions from:`，不要只看配置文件。其他平台一律软链回指同一真相源（TRAE 的 `~/.trae-cn/user_rules/agents.md` 入口已随其 2026-11-15 退役消失，现役只剩 `~/AI/Core/state/AGENTS.md` 这类守护 state 目录内的软链）；外部工具自己的入口约定不影响 OpenCode 去重。

<!-- claim: id=C-941e6b kind=judgment since=2026-11-05 links=- -->
### 新会话上下文构成
**新会话上下文构成**：默认注入只有五样——内置系统提示、环境块（cwd/workspace/平台/日期/git）、`~/AI/AGENTS.md` 全文、`~/.agents/skills` 与 `~/AI/.agents/skills` 两路软链下的技能清单（仅名称与描述，SKILL.md 正文触发时才装载）、guard-hub MCP 全部工具 schema。**长期记忆内容不自动进上下文**，只能运行时靠 `guard_memory_search` 现查；`.opencode/` 下的 agent/command/skill 目录不存在、无插件、工作区文件内容也不自动读。

<!-- claim: id=C-e7bb0e kind=rule since=2026-11-07 links=- -->
### 工作区外路径权限
**工作区外路径权限**：OpenCode 对工作区根（`~/AI`）之外路径的写/删操作会触发 external_directory 权限确认；守护 App 端没有这个确认的应答界面，请求悬空时工具调用永远挂住（表现为会话卡死、用户等不到返回）。规避口径：写删等有副作用操作一律走工作区根内的实体路径，绝不穿 `~/.agents`、`~/Library` 等外部软链/目录。macOS「完全磁盘访问」能解决**读取**类问题，但它是**按二进制路径记账的**：OpenCode 升级会整个换包目录（2026-11-07 升级 v2.2.6 后旧包 `opencode-ai` 目录消失，真身变成 `/opt/homebrew/lib/node_modules/@opencode/cli/bin/opencode.exe`，`/opt/homebrew/bin/opencode` 只是软链），旧 FDA 条目指向已不存在的死路径、对新进程等于没有授权，看上去"加过 FDA 还弹窗"的根因就是它；升级后必须把新真身路径重新加进 FDA，且只对**新启动**的进程生效（exe 只是该工具的命名习惯，不是 Windows 程序）。系统设置里它没有"弹窗点允许"机制，只能手动添加。全局权限放行已配在 `~/AI/agents/opencode/opencode.json` 的 `"permission": "allow"`（改配置不热加载，新会话才生效；v2.2.6 起新键名是 `permissions` 规则集，旧键兼容执行）。

<!-- claim: id=C-949ddf kind=judgment since=2026-11-08 links=- -->
### 内置 websearch 的入口边界（2026-11-08 实测）
**内置 websearch 的入口边界（2026-11-08 实测）**：OpenCode 内置 `websearch` 只认 Exa/Firecrawl/Parallel/Tavily/TinyFish 五家，按官方服务商白名单直连，要配置里的 `websearch` 键加对应 API key；**不认自定义 provider，也不能靠插件或 MCP 形式把它换成别家**。五家一个都没配时，每次调用直接返回 `Web search cancelled`——既不是免费额度用完，也不是权限被拦（`permission: allow` 照样取消），别往额度方向排查。同一次 `Free usage limit reached` 是模型额度，与搜索无关。另一笔隐性开销：搜索结果整段进上下文，烧的是当前模型的 input token，一次十条可能就是几千 token，比搜索服务本身贵得多。要换成自己的搜索上游只能走 MCP 工具形态（见 guard-runtime-scheduling-and-tunnel 的联网搜索受管段）。**【2026-11-10 修订】上一句"不能靠插件换"在 OpenCode V2 已不成立**：V2 插件有 `ctx.websearch.transform`，可注册自定义搜索供应商并 `editor.default.set` 置默认（V2 插件指南 build/plugins/server 的 Websearch 段）。已落地 `~/AI/agents/opencode/plugins/openwebsearch/index.ts`（id=openwebsearch，execute 走守护工具面 `GET http://127.0.0.1:8888/v1/search?q=…&limit=8`，与 MCP guard_search_web 同一路、同一份引擎允许清单，baidu/bing 免密钥），并在 `~/AI/agents/opencode/opencode.json` 增 `"plugins"` 注册；当轮真实调用即出结果，无需重启。五家服务商白名单与 `Web search cancelled` 的报错机制在新供应商注册前依然有效，排查时先看 `websearch.providers()` 有没有 openwebsearch 这条。

<!-- claim: id=C-052fce kind=judgment since=2026-11-15 links=- -->
### 桌面 App 的后台服务是独立常驻进程（2026-11-15 实测）
**桌面 App 的后台服务是独立常驻进程（2026-11-15 实测）**：macOS 上 OpenCode 桌面 App（Electron，v2.3.0）的会话并不跑在 App 进程里，而是跑在 `~/Library/Application Support/ai.opencode.desktop/cli/<ver>/opencode-cli serve --service`——PPID=1、脱离 App 常驻，连接信息在 `~/.local/state/opencode/service.json`（url/pid/password）。退出 App 只是断开连接，**这个进程不会重启**，所以"改完环境变量退出 App 再打开"这个动作对它是空转，表现为反复重启仍报同一个错。它的环境变量来自被拉起那一刻的 shell/launchd 环境：自定义 provider 的 `{env:XXX}` 取不到值时会被解析成空串，请求带着空 `Authorization: Bearer` 打出去，Command Code 这类上游直接回 `Invalid 'Authorization' header or token.`——与密钥本身无关（同一把钥匙 curl 上游是 200）。正确改法：密钥写进 `~/.zshrc` 的供应商 key 块（`~/.zsh/ai-env.sh` 只是从 `~/.dsh/.credentials.yaml` 现读，那文件这台机器上并不存在，加进去等于没加），再用 App 自带的同版本 CLI 重启服务——`"$HOME/Library/Application Support/ai.opencode.desktop/cli/2.3.0-arm64/opencode-cli" service restart`，且要在命令里显式带上 `KEY=值`，因为新服务继承执行它的 shell 环境，而会话内 shell 是旧服务的子进程、自己并没有这把钥匙。`opencode auth`（auth.json）对自定义 provider 不生效，试过也不通。重启会中断当前进行中的一轮（会话与历史留在库里），做完用 `env -u KEY opencode run -m <provider>/<model>` 验证——不带环境变量仍能通，才证明钥匙真的在服务进程里。

**Why:** 2026-11-05 排查发现 OpenCode 会话根本收不到全局硬约束，且 `~/.config/opencode/AGENTS.md` 软链在 `~/AI` 内开会话会注入两份同样内容，双倍占上下文。2026-11-06/07 多个会话实测：APP 端形卡死的根因是权限确认发到端上无人应答，一度把 macOS 权限当元凶绕了远路，FDA 加上后读取通了但工作区外删除依旧被端上拦截。

**How to apply:** 给任何 harness 接全局引导层前，先确认它的注入去重键（路径字符串 vs inode），再决定用软链还是绝对路径配置；改完在目标目录内外各实测一次。动手前先看目标路径是否在 `~/AI` 内，不在就换实体落点或交用户在终端执行；会话内命令无故挂起先怀疑权限确认悬空，别再重试同一条命令。搜索类调用失败先看是不是压根没配服务商（`Web search cancelled`＝配置缺失，不是限流），再决定配 key 还是改走守护的搜索能力。`~/AI/Project/practice/AGENTS.md` 已删除（内容是通用纪律重复品）。
