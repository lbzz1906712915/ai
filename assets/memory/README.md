# memory/README.md（人工目录与登记簿）

> 给人逛的分组目录，兼 verify 闸门的登记簿。每篇的一句话摘要以 frontmatter `description` 为准，这里只留极短标签，避免本文件自身变成检索命中大户。不是记忆本体，也不是检索入口——检索走 `guard_memory_search`（index 由 frontmatter 全量扫描生成）。管理约定见 `~/AI/AGENTS.md`。

## 用户与协作方式
- [user-working-preferences](user-working-preferences.md) — 工作方式硬偏好
- [user-knowledge-delivery-targets](user-knowledge-delivery-targets.md) — 知识产出落点
- [user-exam-memory-narrative-order](user-exam-memory-narrative-order.md) — 朗读稿按时间线
- [user-wenzhi-exam-identity](user-wenzhi-exam-identity.md) — 报考身份
- [user-market-analysis-preferences](user-market-analysis-preferences.md) — 行情分析口径
- [feedback-trade-review-direction-over-levels](feedback-trade-review-direction-over-levels.md) — 核实实盘看方向
- [persona/原则](persona/原则.md) — 投资原则
- [persona/决策日志](persona/决策日志.md) — 决策流水

## 通用执行纪律
- [agent-execution-discipline](agent-execution-discipline.md) — 执行纪律汇总
- [agent-runaway-loop-fuses](agent-runaway-loop-fuses.md) — 跑飞熔断
- [memory-recall-and-archive-discipline](memory-recall-and-archive-discipline.md) — 记忆结构与检索口径
- [model-gateway-upstream-quirks](model-gateway-upstream-quirks.md) — 网关与上游规则
- [ai-repo-layout-and-retired-entries](ai-repo-layout-and-retired-entries.md) — AI 仓库布局与退役项
- [ai-behavior-rules-must-be-mechanically-decidable](ai-behavior-rules-must-be-mechanically-decidable.md) — AI 规则要写成可判阈值
- [opencode-harness-context-and-permissions](opencode-harness-context-and-permissions.md) — OpenCode 注入与权限
- [trae-integration-boundaries](trae-integration-boundaries.md) — TRAE 接管边界
- [skill-store-directory-must-stay](skill-store-directory-must-stay.md) — 技能存储源
- [project-guard-mcp-hub-contract](project-guard-mcp-hub-contract.md) — MCP 桥契约

## 守护 APP 与聊天层
- [guard-app-interaction-contract](guard-app-interaction-contract.md) — 稳定交互契约（平板兼容硬约束、聊天 Markdown 表格真渲染）
- [guard-app-sessions-and-tools-pages](guard-app-sessions-and-tools-pages.md) — 会话/工具/模型页
- [service-manager-chat-bridge](service-manager-chat-bridge.md) — Bridge 架构与配置（发消息先落会话级模型再受理）
- [service-manager-chat-stream](service-manager-chat-stream.md) — 聊天流硬口径（read1/幂等/悬空/终态只认引擎事件/空白过滤/倒序翻正/keep_running 裁尾看引擎完成标记/冻结补数）
- [service-manager-model-groups-pricing](service-manager-model-groups-pricing.md) — 模型分组与计价
- [guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md) — 运行时与隧道边界
- [guard-app-file-share-and-upload](guard-app-file-share-and-upload.md) — 分享与上传契约
- [guard-app-chat-attach-plus](guard-app-chat-attach-plus.md) — 聊天加号上传（选择/重编码/prompt files 三层）
- [guard-app-h5-offline](guard-app-h5-offline.md) — 「扩展」卡片化与离线包
- [guard-app-h5-fullscreen-and-sensors](guard-app-h5-fullscreen-and-sensors.md) — H5 容器全屏开关与原生倾斜桥（http 非安全上下文拿不到网页传感器）
- [guard-app-gomoku-extension](guard-app-gomoku-extension.md) — 五子棋/象棋扩展（开源引擎打包、登记与测试断言、WebAudio 合成声、更新按钮指纹）
- [guard-app-core-dock-and-stock-quotes](guard-app-core-dock-and-stock-quotes.md) — 核心坞分排与首页两张独立卡（行情卡刷新钮、接口文档卡 Top3）

## 端上与本机运行时
- [android-device-ops-and-verify](android-device-ops-and-verify.md) — 设备操作与实测
- [guard-status-device-discovery-cache](guard-status-device-discovery-cache.md) — /status 设备发现快慢路（缓存快路、busy 现贴）
- [android-online-signals](android-online-signals.md) — 设备上线信号三路互补
- [android-webview-ui-gotchas](android-webview-ui-gotchas.md) — 输入与手势坑
- [macos-and-local-runtime-gotchas](macos-and-local-runtime-gotchas.md) — 本机静默失效坑
- [tts-local-qwen3-and-lan-speaker](tts-local-qwen3-and-lan-speaker.md) — 语音与播放
- [project-vog-practice](project-vog-practice.md) — VOG 项目
- [project-lowxi-page-design](project-lowxi-page-design.md) — 低吸页设计

## Practice 长期约束
- [practice-question-authoring](practice-question-authoring.md) — 出题与导入
- [practice-question-audit](practice-question-audit.md) — 核题方法
- [practice-question-and-answer-ops](practice-question-and-answer-ops.md) — 改判与题号操作
- [practice-archive-and-integrity](practice-archive-and-integrity.md) — 归档与统计口径
- [practice-app-ui-contract](practice-app-ui-contract.md) — 界面与工程契约
- [practice-wrong-book](practice-wrong-book.md) — 错题本
- [practice-settle-mode](practice-settle-mode.md) — 两种结算模式

## 报名与市场方法论
- [wenzhi-application-procedures](wenzhi-application-procedures.md) — 文职报名口径
- [investment-methodology-distillations](investment-methodology-distillations.md) — 五套方法论蒸馏
- [diantou-energy-aluminum-cyclical-not-defensive](diantou-energy-aluminum-cyclical-not-defensive.md) — 电投能源定位
- [daqin-railway-volume-character](daqin-railway-volume-character.md) — 大秦量能特性（缩量失效／放量恐慌底）
- [hengli-volume-character](hengli-volume-character.md) — 恒力量能特性（缩量谷底成立／放量区走开关）
- [diantou-volume-character](diantou-volume-character.md) — 电投量能特性（双口径：放量衰竭日＋缩量极致）

---

登记：2026-11-07 记忆库整理，98 篇合并压缩为 37 篇正文（+persona 两篇）；删除与规则层 `~/AI/AGENTS.md` 重复的副本；全部新写/改写文件经 `guard_memory_verify` 通过。

登记：2026-11-08 更新 [agent-execution-discipline](agent-execution-discipline.md)——新增"派发提示词只带任务和边界、不内嵌正文"（源自会话 ses_e45b6d489ffe 精炼工单）；更新 [guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md)——长驻进程改码后直接重启的授权。dupcheck 无近重复、verify 全过。

登记：2026-11-09 新增 [ai-behavior-rules-must-be-mechanically-decidable](ai-behavior-rules-must-be-mechanically-decidable.md)（AI 行为规则要写成机械可判阈值、互相拉扯的规则给反向那条设上限）；更新 [opencode-harness-context-and-permissions](opencode-harness-context-and-permissions.md)（内置 websearch 只认五家服务商、未配置报 Web search cancelled）、[guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md)（联网搜索受管服务的零鉴权与引擎白名单）、[project-lowxi-page-design](project-lowxi-page-design.md)（行情 pb 字段失真须重算）。源自 OpenCode 会话 ses_e459c3293ffe／ses_e45681994ffe／ses_e43f5aa51ffe 精炼。

登记：2026-11-10 更新 [guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md)——新增"受管服务自愈只重试一次"边界（异常断开等 5 秒重试一次，启动抛错或活不过 60 秒即放弃，撤销只认 start/restart 与重开自动拉起；`/status.services[].selfHeal`）；更新 [service-manager-model-groups-pricing](service-manager-model-groups-pricing.md)——OpenGo 可见名单同日加 tencent 又同日撤回（嫌 hy4 贵、hy3 能力不够），现为国产三家，放行只加一条 vendor key；更新 [model-gateway-upstream-quirks](model-gateway-upstream-quirks.md)——OpenCode Go 用量接口无模型维度、`allowance` 是本次扣减、本机消息级 cost 与账号百分比差一个量级。dupcheck 无近重复，verify 三条全过。

登记：2026-11-10 新增 [daqin-railway-volume-character](daqin-railway-volume-character.md)、[hengli-volume-character](hengli-volume-character.md)、[diantou-volume-character](diantou-volume-character.md)——用户提出量能方法论（"缩量极致=谷底"）后，agent 按 120 日实测将三票量能特性分档落档：大秦为反例（机构流量票，抬头看放量恐慌底），恒力为主口径成立例，电投为双口径例（放量衰竭日＋缩量极致）；问票时自动带出佐证。dupcheck 无近重复、verify 已跑。

登记：2026-11-10 OpenCode 历史会话蒸馏（11 条，台账逐条落账）——更新 [android-device-ops-and-verify](android-device-ops-and-verify.md)（装机回包全绿≠装全：半掉线已知设备会被静默摘出，装机后必核对 installedDeviceIds）；新增 [user-llm-channel-selection-policy](user-llm-channel-selection-policy.md)（挑通道/模型口径：特惠分组一票否决稳定性优先、旗舰先看长程编码实测差距、实付按缓存读九成口径折算）；其余 9 条会话内容已由存量记忆或代码/文档覆盖，判 0。dupcheck 无近重复、verify 通过。

登记：2026-11-11 新增 [guard-status-device-discovery-cache](guard-status-device-discovery-cache.md)——用户报工具页下拉加载很久，排查定案 `/status` 偶发 35 秒（设备半掉线时 mDNS 自动重连决策树全串在一次请求里），快慢路拆分后实测 0.25 秒内；busy 现贴、构建安装决策路径仍现场发现。dupcheck 无近重复。

登记：2026-11-11 更新 [guard-app-sessions-and-tools-pages](guard-app-sessions-and-tools-pages.md)——新增"subagent 子会话＝SUB 标志＋排序垫底"：serve 会话行带 parentID 即子会话，守护 `list_sessions` 回包带 `sub=true` 并整体垫底（App 默认打开最近会话取第一条，垫底后不会误开子会话），App chip 挂「SUB·」前缀、排序单一真相源在守护。dupcheck 无近重复。

登记：2026-11-11 更新 [guard-app-sessions-and-tools-pages](guard-app-sessions-and-tools-pages.md)——新增"压缩完成后水位归零、提示行撤除"：压缩不改任何消息 tokens、serve `/message` 也无压缩记录，`session_message.type='compaction'`（status=completed）的最大时刻与最后一条带用量 assistant 的 `at` 比新旧，压缩更新即 `compacted=True`→`contextPct=0`；端上「正在压缩上下文…」是本地 note，历史指纹闸门看不见它，必须 `dropCompactNote()` 在 ended/failed/idle 显式摘。dupcheck 无近重复。
