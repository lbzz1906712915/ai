# MEMORY.md

> Engramory 长期记忆入口。这里只索引已经确认、可跨任务复用的事实；具体事实放在本目录的 active memory 文件中。
>
> Agent 规则、沟通规范、项目边界和技能说明分别维护在：
>
> - `AGENTS.md`
> - `Agent/`
> - 对应项目文档
> - `skill/*/SKILL.md`
>
> 不把目录导航、项目文档、历史日志、当前状态或临时过程写入这里。

- [decision-authorization-boundary.md](decision-authorization-boundary.md) — 用户对低风险可逆改动倾向直接执行，高风险或不可逆操作再确认
- [workspace-location-and-operator.md](workspace-location-and-operator.md) — 用户主要在 Mac 上操作，项目统一位于 AI/Project
- [projects-managed-under-ai-project.md](projects-managed-under-ai-project.md) — 所有 AI/开发项目统一在 AI/Project/ 下管理，根目录不再散放
- [project-facts-require-live-verification.md](project-facts-require-live-verification.md) — 项目事实以当前源码和实测状态为准，历史记忆只能作为线索
- [practice-data-change-boundary.md](practice-data-change-boundary.md) — Practice 真实题库、作答记录和统计的修改必须谨慎并遵循项目接口
- [question-content-must-hide-authoring-artifacts.md](question-content-must-hide-authoring-artifacts.md) — 题目内容不得泄露答案提示或出题过程
- [doubao-class-refers-to-latest-practice.md](doubao-class-refers-to-latest-practice.md) — “豆包课堂”默认指最近一次真实完成的练习，不预设科目
- [wenzhi-official-outline-and-difficulty-boundary.md](wenzhi-official-outline-and-difficulty-boundary.md) — 军队文职出题以官方大纲为边界，真题只用于校准风格
- [diagnose-tools-from-evidence.md](diagnose-tools-from-evidence.md) — 工具和网络故障先按原始报错与实测链路定位，不先入为主归因
- [ai-asset-single-canonical-entry.md](ai-asset-single-canonical-entry.md) — AI 资产按 skill、tools、memory 和 archive 分工，只保留正式入口
- [reference-stock-data-sources.md](reference-stock-data-sources.md) — 股票行情和公告使用稳定的权威来源，并明确数据口径和能力边界
- [feedback-content-driven-math-rendering.md](feedback-content-driven-math-rendering.md) — 公式渲染应检测实际内容，不盲信可能错误的格式元数据
- [openclaw-gateway-daemon.md](openclaw-gateway-daemon.md) — 哈尔网关唯一监督者是 LaunchAgent，失联先查 launchctl 加载状态，bootstrap 复活
- [practice-skill-consolidation.md](practice-skill-consolidation.md) — Practice 技能唯一入口 `practice`，接口调用方式动态查 `GET /help`，不固化健康检查和路由
