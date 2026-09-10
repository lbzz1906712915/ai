---
name: dsh-memory-recall-architecture
description: 记忆召回框架化改造：/v1/memory 检索接口 + @local/memory-recall 每步确定性注入，读记忆从"靠自觉"变"必然"
type: reference
scope: global
created: 2026-09-06
updated: 2026-09-10
---

记忆架构缺陷的修复（2026-09-06）：此前 MEMORY.md 索引齐全但召回靠 agent 自觉，股票方法论（第 24 行索引 + liehuo 文件）从未被读到。修复 = 三层，文件仍是唯一真相源。

## 第一层：守护端检索接口（8888 /v1/memory，只读；2026-09-06 起工具路由随单监听 8888，仅回环可调）

- 实现：`ai/Project/DSHUnifiedDaemon/unified_daemon/memory.py`，config.py 增 `MEMORY_ROOT`（`DSH_MEMORY_DIR` 可覆写），tools.py 挂 `/v1/memory` 路由 + tool_help + capabilities；契约 `toolplane/openapi.yaml`（operationId queryMemory）+ validate-contract expected 集 + README 错误码 `MEMORY_UNAVAILABLE`（503）。
- kind=index 全目录（含 frontmatter 元数据，archive/ 也列出）；kind=search&q=（CJK 二元 + ASCII 词元，name 4 / desc 3 / MEMORY.md 指针行 2 / 正文 min(count,8) 加权，再乘 IDF 折扣 1/sqrt(df)，archive/ 不参与排名，确定性排序）；kind=doc&file=（路径校验越界拒绝，可 tail=N）；kind=persona（persona/ 区全文，总预算 6000 字符）。
- mtime 签名缓存，文件未变不重建索引；43+ 文件毫秒级。

## 第二层：Harness 每步确定性注入（@local/memory-recall）

- 源码包 `~/.dsh/plugins/memory-recall-package/`（package.json + cordis.patch.yml + lib/index.js），symlink `~/.dsh/profiles/web/node_modules/@local/memory-recall` → 源码包；注册行放在 `~/.dsh/profiles/web/cordis.patch.yml`（live-watched 用户层，无需改 package.json bundles）。
- 机制：`agent/inbox/inserted`（filter source.kind === 'user'）记下每条用户文本；`ctx.inject(['systemPrompt'])` 内 `systemPrompt.context({name:'memory-recall:recall', order:105, text})`，text() 同步执行 `spawnSync /usr/bin/curl --max-time 1.5 http://127.0.0.1:8888/v1/memory?kind=search...`；命中片段 + 决策类输入（要不要/该不该/买卖/止损/仓位…正则）附加 persona 区。约 2737 字符（决策类）/1382（普通）。故障全部 fail-open 返回空串；20s 错误冷却；按 (agent,text) 缓存 60s。
- 关键时序事实：agent-loop preStep = inbox.claim() → systemPrompt.assemble()（context 在这里同步渲染）→ waterfall("agent/pre-step") → decision.messages 持久化。所以异步预热赶不上首步，text() 里必须同步取数（spawnSync 回环 ~10ms 可接受）；runtime context 快照作为 user message 持久化、后续快照取代前者（官方机制，approval:policy 同路）。
- 纯函数插件形状：`export const name` + `export function apply(ctx, config)`，不声明 inject（ctx.inject 反应式拿 systemPrompt），避开 dsh-plugin-inject-fatal-load 类错误。

## 第三层：Persona 决策纪律

决策类输入自动附 persona/（原则/模式/决策日志）并指示"点名哪条一致、哪条冲突；没有记录直说"。2026-09-06 起这是 persona 决策纪律的唯一送达通道：AGENTS.md 的「遇到决策类先读 ai/memory/persona/」条目已删除（只留「记一下」写入口令），正则没接住时靠召回接口的 persona 区兜底，不再要求 agent 自觉去读。同日清理旧读链路：engramory 正文 §Recall 段与 "recall through MEMORY.md" 摘要措辞删除（写路径保留），MEMORY.md 头部三行自述压成一行——所有"任务开始先读索引"类指令不再存在于任何注入面。

## 验证与遗留

- 守护端：107 单测全绿（含 tests/test_memory.py 8 条）、validate-contract ok、/help 自述同步、在线 /v1/system?action=validate ok；kill -9 + launchd 拉起后四路 curl 实测通过（含路径越界 400）。
- 插件端：独立演练（从 profile 目录解析导入 → apply → 模拟 inserted → text()）全链路通过，决策/非决策/无状态三路正确。
- 遗留：live-reload（profile cordis.patch.yml 保存后 hmr.registerConfig → entry.update）是否已应用到运行中的 harness 进程未实锤——判据：用户下一条消息触发 inbox/inserted 后，运行时上下文出现 `[长期记忆召回`；若没有则 `launchctl kickstart -k gui/501/com.dsh.harness` 一次即生效。
- baseUrl 事实：boot() 的 ctx.baseUrl = profile 目录（cordis.yml 所在），补丁 insert 行的 name 从 profile node_modules 解析——这就是 @local symlink 能被 import 的原因。
