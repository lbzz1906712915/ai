# 全局硬约束（仅引导层）

本文件只放"不检索也必须遵守"的规则；细则全在长期记忆，读到本文件必须先查再动手。

- 配置与资产以 `~/AI` 为唯一真相源；其他工具配置只用软链回指，不存副本。
- 记忆检索一律走守护中枢 MCP `guard_memory_search`：kind=search 全文 / doc&file 取原文 / persona 人设区 / index 全目录。本文件不告诉你记忆文件放在哪，禁止绕过接口直接找或读记忆文件。
- 记忆修改一律走归档流程：`guard_memory_dupcheck`（写前查重）→ 落笔（frontmatter 齐全：name/description/type/scope/created/updated；正文含事实、**Why**、**How to apply**；在记忆 README 登记）→ `guard_memory_verify`（机械规则全过才算数，不过就修）。跳过流程直接改记忆文件会破坏结构，禁止。
- 任何非纯问答任务，动手前先检索记忆中的行为规范、用户偏好与项目约定（回复风格、文件落点、执行预算、安全口径等），禁止凭猜测作答或动手。
- 记忆只收录已确认、可跨任务复用的事实；平台流程和定时安排归任务管理，接口与实时状态以服务自述为准，不进记忆。
- 调用守护中枢任何能力前，先查 MCP `guard_system_help` 自述，不猜路径与参数。
- 技能：按需读取 `~/AI/skill/<技能名>/SKILL.md`。
