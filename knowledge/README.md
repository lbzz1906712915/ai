# memory/README.md（人工目录与登记簿）

> 给人逛的分组目录，兼 verify 闸门的登记簿。每篇的一句话摘要以 frontmatter `description` 为准，这里只留极短标签，避免本文件自身变成检索命中大户。不是记忆本体，也不是检索入口——检索走 `guard_memory_search`（index 由 frontmatter 全量扫描生成）。管理约定见 `~/AI/AGENTS.md`。

## 用户与协作方式
- [user-working-preferences](user-working-preferences.md) — 工作方式硬偏好
- [user-knowledge-delivery-targets](user-knowledge-delivery-targets.md) — 知识产出落点
- [user-llm-channel-selection-policy](user-llm-channel-selection-policy.md) — 模型与通道选择口径
- [feedback-no-narration-in-deliverables](feedback-no-narration-in-deliverables.md) — 交付物不写解释与铺垫

## 执行纪律
- [agent-execution-discipline](agent-execution-discipline.md) — 执行纪律汇总
- [agent-runaway-loop-fuses](agent-runaway-loop-fuses.md) — 跑飞熔断
- [memory-recall-and-archive-discipline](memory-recall-and-archive-discipline.md) — 记忆结构与检索口径
- [ai-behavior-rules-must-be-mechanically-decidable](ai-behavior-rules-must-be-mechanically-decidable.md) — AI 规则要写成可判阈值
- [ai-repo-layout-and-retired-entries](ai-repo-layout-and-retired-entries.md) — AI 仓库布局与退役项
- [opencode-harness-context-and-permissions](opencode-harness-context-and-permissions.md) — OpenCode 注入与权限
- [skill-store-directory-must-stay](skill-store-directory-must-stay.md) — 技能存储源
- [project-guard-mcp-hub-contract](project-guard-mcp-hub-contract.md) — MCP 桥契约
- [model-gateway-upstream-quirks](model-gateway-upstream-quirks.md) — 网关与上游规则
- [runtime-assets-layout-and-switching](runtime-assets-layout-and-switching.md) — 运行时资产布局与切换口径
- [guard-env-check-and-upgrade-policy](guard-env-check-and-upgrade-policy.md) — 环境页只读与版本检查口径

## 工程项目
- [guard-app-interaction-contract](guard-app-interaction-contract.md) — 稳定交互契约（平板兼容硬约束、聊天 Markdown 表格真渲染）
- [guard-app-sessions-and-tools-pages](guard-app-sessions-and-tools-pages.md) — 会话/工具/模型页
- [service-manager-chat-bridge](service-manager-chat-bridge.md) — Bridge 架构与配置（发消息先落会话级模型再受理）
- [service-manager-chat-stream](service-manager-chat-stream.md) — 聊天流硬口径（read1/幂等/悬空/终态只认引擎事件/空白过滤/倒序翻正/keep_running 裁尾看引擎完成标记/冻结补数）
- [service-manager-model-groups-pricing](service-manager-model-groups-pricing.md) — 模型分组与计价
- [guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md) — 运行时与隧道边界
- [guard-app-file-share-and-upload](guard-app-file-share-and-upload.md) — 分享与上传契约
- [guard-app-chat-attach-plus](guard-app-chat-attach-plus.md) — 聊天加号上传（选择/重编码/prompt files 三层）
- [guard-app-h5-offline](guard-app-h5-offline.md) — 「扩展」卡片化与离线包
- [guard-browser-state-sync](guard-browser-state-sync.md) — 浏览器范围与跨设备同步边界（单页 WebView、只做 cookie/localStorage）
- [guard-app-docs-and-component-library](guard-app-docs-and-component-library.md) — 文档文件驱动与组件库分层（Document 丢 md 即板块、组件留源码模块、跨端复用落守护契约）
- [guard-service-slots-and-monitoring](guard-service-slots-and-monitoring.md) — 服务槽位与监控口径（该监控的/不该做成服务的）
- [guard-app-h5-fullscreen-and-sensors](guard-app-h5-fullscreen-and-sensors.md) — H5 容器全屏开关与原生倾斜桥（http 非安全上下文拿不到网页传感器）
- [guard-app-gomoku-extension](guard-app-gomoku-extension.md) — 五子棋/象棋扩展（开源引擎打包、登记与测试断言、WebAudio 合成声、更新按钮指纹）
- [guard-app-core-dock-and-stock-quotes](guard-app-core-dock-and-stock-quotes.md) — 核心坞一排四格（文件/定时任务/接口文档/股票）与平板三栏落位；两张首页独立卡已退役
- [guard-status-device-discovery-cache](guard-status-device-discovery-cache.md) — /status 设备发现快慢路（缓存快路、busy 现贴）
- [guard-backend-layering-and-parity](guard-backend-layering-and-parity.md) — 后端分层范式与重写不改口径
- [guard-api-surface-audit](guard-api-surface-audit.md) — 接口面审计口径（两面分工/删前取证）
- [unified-content-search](unified-content-search.md) — 统一检索六源（/v1/search/all）
- [dev-docs-app-split](dev-docs-app-split.md) — AI资产 App 与文档检索分工
- [fangcun-download-link-handoff](fangcun-download-link-handoff.md) — 方寸承接下载链接：底部「下载到电脑」
- [fangcun-overflow-fade](fangcun-overflow-fade.md) — 方寸溢出提示统一走组件库 FathomOverflowFade（渐隐容器）
- [fangcun-tablet-session-sidebar](fangcun-tablet-session-sidebar.md) — 方寸平板会话栏常驻、新建会话在聊天页右上角
- [feedback-ui-preview-before-component-library](feedback-ui-preview-before-component-library.md) — UI 先落效果再入组件库
- [macos-and-local-runtime-gotchas](macos-and-local-runtime-gotchas.md) — 本机静默失效坑
- [tts-local-qwen3-and-lan-speaker](tts-local-qwen3-and-lan-speaker.md) — 语音与播放
- [tts-ai-interface-whole-track](tts-ai-interface-whole-track.md) — 朗读合成走 AI 接口、整轨对齐
- [project-vog-practice](project-vog-practice.md) — VOG 项目
- [project-lowxi-page-design](project-lowxi-page-design.md) — 低吸页设计
- [project-music-app-architecture](project-music-app-architecture.md) — 音乐 App 架构边界
- [project-music-app-player-and-ui-contracts](project-music-app-player-and-ui-contracts.md) — 播放页与界面口径（评论只读、通知栏三键、图标扁平实心、国旗本地资源）
- [project-music-app-external-chart-sources](project-music-app-external-chart-sources.md) — 站外权威榜数据源与 id 映射
- [fangcun-extensions-moved-to-browser](fangcun-extensions-moved-to-browser.md) — 方寸 H5 扩展搬到浏览器「应用」栏
- [fangcun-chat-composer-and-reorder](fangcun-chat-composer-and-reorder.md) — 方寸聊天输入区控件与网格排序
- [guard-app-diagrams-extension](guard-app-diagrams-extension.md) — 图表扩展（diagrams）

## 投资决策
- [user-investment-principles](user-investment-principles.md) — 投资原则
- [investment-decision-log](investment-decision-log.md) — 决策流水
- [user-market-analysis-preferences](user-market-analysis-preferences.md) — 行情分析口径
- [feedback-trade-review-direction-over-levels](feedback-trade-review-direction-over-levels.md) — 核实实盘看方向
- [investment-methodology-distillations](investment-methodology-distillations.md) — 五套方法论蒸馏
- [diantou-energy-aluminum-cyclical-not-defensive](diantou-energy-aluminum-cyclical-not-defensive.md) — 电投能源定位
- [daqin-railway-volume-character](daqin-railway-volume-character.md) — 大秦量能特性（缩量失效／放量恐慌底）
- [hengli-volume-character](hengli-volume-character.md) — 恒力量能特性（缩量谷底成立／放量区走开关）
- [byd-volume-character](byd-volume-character.md) — 比亚迪箱体与量能（放量区无缩量底依据／破 78.49 作废吸筹假设）
- [diantou-volume-character](diantou-volume-character.md) — 电投量能特性（双口径：放量衰竭日＋缩量极致）
- [eastmoney-push2-path-blocked](eastmoney-push2-path-blocked.md) — 东财 push2 路径拦截，rc=52 先分路径对照

## 备考
- [user-wenzhi-exam-identity](user-wenzhi-exam-identity.md) — 报考身份
- [user-exam-memory-narrative-order](user-exam-memory-narrative-order.md) — 朗读稿按时间线
- [wenzhi-application-procedures](wenzhi-application-procedures.md) — 文职报名口径
- [practice-question-authoring](practice-question-authoring.md) — 出题与导入
- [practice-question-audit](practice-question-audit.md) — 核题方法
- [practice-question-and-answer-ops](practice-question-and-answer-ops.md) — 改判与题号操作
- [practice-archive-and-integrity](practice-archive-and-integrity.md) — 归档与统计口径
- [practice-app-ui-contract](practice-app-ui-contract.md) — 界面与工程契约
- [practice-wrong-book](practice-wrong-book.md) — 错题本
- [practice-settle-mode](practice-settle-mode.md) — 两种结算模式

## 登记流水

登记：2026-11-07 记忆库整理，98 篇合并压缩为 37 篇正文（原 persona 两篇已并入记忆根）；删除与规则层 `~/AI/AGENTS.md` 重复的副本；全部新写/改写文件经 `guard_memory_verify` 通过。

登记：2026-11-08 更新 [agent-execution-discipline](agent-execution-discipline.md)——新增"派发提示词只带任务和边界、不内嵌正文"（源自会话 ses_e45b6d489ffe 精炼工单）；更新 [guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md)——长驻进程改码后直接重启的授权。dupcheck 无近重复、verify 全过。

登记：2026-11-09 新增 [ai-behavior-rules-must-be-mechanically-decidable](ai-behavior-rules-must-be-mechanically-decidable.md)（AI 行为规则要写成机械可判阈值、互相拉扯的规则给反向那条设上限）；更新 [opencode-harness-context-and-permissions](opencode-harness-context-and-permissions.md)（内置 websearch 只认五家服务商、未配置报 Web search cancelled）、[guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md)（联网搜索受管服务的零鉴权与引擎白名单）、[project-lowxi-page-design](project-lowxi-page-design.md)（行情 pb 字段失真须重算）。源自 OpenCode 会话 ses_e459c3293ffe／ses_e45681994ffe／ses_e43f5aa51ffe 精炼。

登记：2026-11-10 更新 [guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md)——新增"受管服务自愈只重试一次"边界（异常断开等 5 秒重试一次，启动抛错或活不过 60 秒即放弃，撤销只认 start/restart 与重开自动拉起；`/status.services[].selfHeal`）；更新 [service-manager-model-groups-pricing](service-manager-model-groups-pricing.md)——OpenGo 可见名单同日加 tencent 又同日撤回（嫌 hy4 贵、hy3 能力不够），现为国产三家，放行只加一条 vendor key；更新 [model-gateway-upstream-quirks](model-gateway-upstream-quirks.md)——OpenCode Go 用量接口无模型维度、`allowance` 是本次扣减、本机消息级 cost 与账号百分比差一个量级。dupcheck 无近重复，verify 三条全过。

登记：2026-11-10 新增 [daqin-railway-volume-character](daqin-railway-volume-character.md)、[hengli-volume-character](hengli-volume-character.md)、[diantou-volume-character](diantou-volume-character.md)——用户提出量能方法论（"缩量极致=谷底"）后，agent 按 120 日实测将三票量能特性分档落档：大秦为反例（机构流量票，抬头看放量恐慌底），恒力为主口径成立例，电投为双口径例（放量衰竭日＋缩量极致）；问票时自动带出佐证。dupcheck 无近重复、verify 已跑。

登记：2026-11-10 OpenCode 历史会话蒸馏（11 条，台账逐条落账）——更新 android-device-ops-and-verify（装机回包全绿≠装全：半掉线已知设备会被静默摘出，装机后必核对 installedDeviceIds）；新增 [user-llm-channel-selection-policy](user-llm-channel-selection-policy.md)（挑通道/模型口径：特惠分组一票否决稳定性优先、旗舰先看长程编码实测差距、实付按缓存读九成口径折算）；其余 9 条会话内容已由存量记忆或代码/文档覆盖，判 0。dupcheck 无近重复、verify 通过。

登记：2026-11-11 新增 [guard-status-device-discovery-cache](guard-status-device-discovery-cache.md)——用户报工具页下拉加载很久，排查定案 `/status` 偶发 35 秒（设备半掉线时 mDNS 自动重连决策树全串在一次请求里），快慢路拆分后实测 0.25 秒内；busy 现贴、构建安装决策路径仍现场发现。dupcheck 无近重复。

登记：2026-11-11 更新 [guard-app-sessions-and-tools-pages](guard-app-sessions-and-tools-pages.md)——新增"subagent 子会话＝SUB 标志＋排序垫底"：serve 会话行带 parentID 即子会话，守护 `list_sessions` 回包带 `sub=true` 并整体垫底（App 默认打开最近会话取第一条，垫底后不会误开子会话），App chip 挂「SUB·」前缀、排序单一真相源在守护。dupcheck 无近重复。

登记：2026-11-11 更新 [guard-app-sessions-and-tools-pages](guard-app-sessions-and-tools-pages.md)——新增"压缩完成后水位归零、提示行撤除"：压缩不改任何消息 tokens、serve `/message` 也无压缩记录，`session_message.type='compaction'`（status=completed）的最大时刻与最后一条带用量 assistant 的 `at` 比新旧，压缩更新即 `compacted=True`→`contextPct=0`；端上「正在压缩上下文…」是本地 note，历史指纹闸门看不见它，必须 `dropCompactNote()` 在 ended/failed/idle 显式摘。dupcheck 无近重复。

登记：2026-11-12 OpenCode 历史会话蒸馏（15 条，台账逐条落账）——新增 [project-music-app-architecture](project-music-app-architecture.md)（独立 App 边界、音源脚本各需独立上下文否则事件名互顶、只下 320k 及以上整首且仅收藏进缓存）、android-custom-draw-motion-gotchas（硬件画布 clipPath 无抗锯齿走 Path 求交、Paint 默认黑、多 View 抢帧改单一全局心跳、倾斜水体面积守恒与 ±π 卷绕）；更新 [guard-runtime-scheduling-and-tunnel](guard-runtime-scheduling-and-tunnel.md)（kickstart 连带重启 serve 掐断在途会话与写入、半截写入伪装成回滚、两份 openapi 分属两个面）、android-device-ops-and-verify（已认可手感参数不凭理论换算改，单点调并留回退）、[user-market-analysis-preferences](user-market-analysis-preferences.md)（投资对话要校验并反驳用户原话）；其余 9 条已由存量记忆或代码覆盖，判 0。

登记：2026-11-12 OpenCode 历史会话蒸馏（15 条，台账逐条落账）——本批与同日上一批正文同源（v2 会话 id 不同），主结论已由存量记忆覆盖，仅补四处缺口：新增 android-push-channel-and-sideload-boundary（进程被杀收消息只有厂商系统通道、只对已上架开放，侧载自用包走前台服务＋补拉）；更新 android-custom-draw-motion-gotchas（描边沿 View 边界 stroke 会被裁半，圆角显粗直边显细，须内缩半线宽）；更新 android-device-ops-and-verify（保活守连接不守开关，开关被系统掐掉巡检空跑、间隔不必调短，电池优化「无限制」才是正解）；更新 [user-llm-channel-selection-policy](user-llm-channel-selection-policy.md)（比价结论只给同量实付金额，额度内计价只解释额度烧速）。dupcheck 无近重复。

登记：2026-11-13 OpenCode 历史会话蒸馏（11 条，台账逐条落账）——新增 [project-music-app-player-and-ui-contracts](project-music-app-player-and-ui-contracts.md)（网易云评论免登录只读、深翻页 -601、公开接口无红心收藏数、表情标签走本地 Unicode 映射、通知栏收起态要 MediaStyle 三键加进度、系统媒体卡缺键是没声明 skipToNext、图标扁平实心带圆角、国旗用本地图片资源、设置持久化 music_state.xml 且自动播放开关优先于 play_intent）、[byd-volume-character](byd-volume-character.md)（60 日吸筹箱 78.49–93.23、现价处 12% 位置、5/20 量比 1.01 属放量区、放量破 78.49 即作废吸筹假设减半到 100 股）；更新 android-webview-ui-gotchas（下拉刷新收尾只归用户主动那次，后台 refresh 不得 finishRefresh、在飞请求挂补读标记、强制重读保留旧值显「更新中…」、兜底收尾时长要大于上游最慢耗时）、android-custom-draw-motion-gotchas（Compose 每帧重建径向渐变 Brush 卡顿，改静态 Brush 加 graphicsLayer）、[user-market-analysis-preferences](user-market-analysis-preferences.md)（组合层集中度要单看一层，算法只看单票）、[model-gateway-upstream-quirks](model-gateway-upstream-quirks.md)（第三方兼容订阅接自定义 provider 的三项实损：丢会话头影响缓存命中、思考档位不透传、用量统计为零）；其余 6 条已由存量记忆或代码/规则层覆盖，判 0。dupcheck 无近重复。

登记：2026-11-12 新增 android-dependency-version-policy——用户定"以后都尽量用最高版本"后收敛为可判口径：默认最新稳定版、预发布版不用、升级须过 minCompileSdk 与装机冒烟两道门槛、跨 compileSdk 大版本单独升；同条目收 CameraX 1.3.4 `libimage_processing_util_jni.so` 4 KB 对齐导致 Android 15+ 16 KB 警告、1.4.2 起 `p_align=0x4000` 且 `minCompileSdk=34` 可直接升（守护 APP 与 VOG 采集端均已升级）。dupcheck 无近重复，verify 该篇全过。

登记：2026-11-12 更新 [project-vog-practice](project-vog-practice.md)——用户定"VOG 只是插件"，删掉独立采集 APK `guard/vog/vog-capture/`、`PROJECTS['vog-capture']` 注册、openapi 项目枚举与 README 说明，平板采集改记由守护 APP（MjpegServer + h5/finger、h5/gaze 插件）承担，电脑端 launchd label 改为 `com.lbzz.vog-controller`。dupcheck 无近重复。

登记：2026-11-14 OpenCode 历史会话蒸馏（8 条，台账逐条落账）——新增 [guard-app-docs-and-component-library](guard-app-docs-and-component-library.md)（文档板块文件驱动、组件库分层与三条否决、跨端复用落守护契约）；更新 [guard-app-interaction-contract](guard-app-interaction-contract.md)（呈现层对标 OpenCode App、去边框靠底色分层、只换呈现层功能不减、动效按性能预算收缩）、[guard-browser-state-sync](guard-browser-state-sync.md)（单页 WebView 范围、下载进 Mac 临时目录、密钥不注入网页）；其余 5 条已由存量记忆或代码/规则层覆盖，判 0。dupcheck 无近重复、verify 三篇全过。

登记：2026-11-14 新增 guard-app-theme-and-typography——设置页加「深色模式」开关：GuardColors 全量 getter 化读双调色板、White 是正文前景色浅色下必须是深墨、切主题与字号同在 recreate 前登记回设置页、原生 ProcessPanelView/WebView 取色改从 GuardColors 走。dupcheck 无近重复。

登记：2026-11-15 OpenCode 历史会话蒸馏（25 条，台账逐条落账）——新增 skill-authoring-project-agnostic（开发类技能不绑具体项目名/工具名/组件库名）、android-view-to-compose-migration（ComposeView 包旧页面不算迁移，入口/页面栈/页面都在 Compose 才算，切启动入口放最后一页迁完）；更新 [project-music-app-player-and-ui-contracts](project-music-app-player-and-ui-contracts.md)（媒体卡点击走 sessionActivity 复用界面否则串歌叠页、`START_STICKY` 空 intent 重建僵尸媒体卡、随机模式下卡片起播第一首也随机）、[guard-app-docs-and-component-library](guard-app-docs-and-component-library.md)（组件入库四步与 preBuild 机械闸门、登记零调用的库内垃圾要清）；其余 21 条为一次性修界面或迁移过程，已由存量记忆或代码/规则层覆盖，判 0。dupcheck 无近重复。

登记：2026-11-18 目录按主题重排为六组（用户与协作／执行纪律／工程项目／投资决策／备考／登记流水），只调 README 指针位置、不动正文；同时把 persona 两篇并入记忆根为 [user-investment-principles](user-investment-principles.md) 与 [investment-decision-log](investment-decision-log.md)，`kind=persona` 已下线。

- [chat-stream-render-rollbacks](archive/chat-stream-render-rollbacks.md) — 聊天流渲染的已回滚实验（尾窗钉死、分段渲染）——历史取证，不作现行口径

- [guard-platform-adapter-layer](guard-platform-adapter-layer.md) — 守护系统命令收口到 guard/platform：门面+macos/window
