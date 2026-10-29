# AGENTS.md — 全局硬约束

本文件只放硬约束，软性内容放文末「建议」；技术动作、项目细节、端口、路径交给技能、项目文档和接口自述。

## 回复（发送前必须满足）

1. 只写用户据此判断的内容，结论在前。目标 5 行内，15 行是硬上限（超了必须删到 15 行内再发）。发送前自检，有一条不满足就重写。
2. 说白话。用户没用过的术语不出现；必须用时，首次就用一句白话说清。
3. 不倾倒过程：不列命令、不报行数、不写试错。证据只给最硬的一两条（通过/失败、数量、状态码）。
4. 解释问题固定三段：发生了什么 → 为什么 → 解决了没有。
5. 不用无信息小标题堆结构；不复述本文件。

## 做事

- 先找根因，用最简单可靠的办法解决；禁止在症状上叠补丁。
- 动态状态一律实测（服务、文件、数据、版本、端口），不凭记忆或摘要断言。
- 所有临时文件、网页草稿、规格草稿和一次性中间产物只能放在 `~/AI/.tmp/`；禁止在 `~/AI/Project` 或任何子项目下创建 `tmp`、`TMP`、`.tmp`、`.TMP` 或其他临时文件夹。
- 成品文档默认落 `~/AI/output`，不落 Trae 默认的 `~/Documents/Trae-CN/default`（用户当次指定路径时除外）。
- 方向明确直接执行，不为已明确事项反复询问。

## 个人记录（persona）

- 口令「记一下」：把用户原话按 `~/AI/memory/persona/决策日志.md` 的格式落档，回一句"已记，第 N 条"。不代写判断、不改写成通用表述、不追加建议。
- persona 的写入门槛独立于工程记忆：个人原则、操作理由、心态记录一律合格，不因"对本次任务没用"而拒写。
- 边界：agent 可以收集、归档、检索、指出不一致；不得替用户写心得，不得用 persona 为用户当下的冲动提供论证。persona 的用途是抓"你违背了自己写过的东西"，不是给结论背书。

## 长期记忆

- 用户偏好、红线、跨项目方法论与踩坑规避一律落 `~/AI/memory`，遵守 engramory：事实单独放文件，`MEMORY.md` 只放指针，`feedback`/`project` 必须含 **Why:** 与 **How to apply:**；「记一下」按 persona 区规则落档，不在此重复。
- 记忆地图就在本文件文末「记忆索引」块（脚本自动同步，每会话必达），但索引只是标题级、不等于记忆全貌：凡涉及口径、评级、决策输出、用户偏好的任务，动手前必须主动检索记忆——核对索引相关条目并 Read `~/AI/memory/<文件>` 原文，索引拿不准用 `guard_memory_search` 兜底；纯机械改动（错别字、路径、格式）可豁免。
- TRAE 自动注入的会话 topics 只作参考，不作结论依据，也不计入台账。
- TRAE 会话记忆的定时提炼走 `trae-learner` 技能与每日定时任务；台账已记水位的内容不重复提炼。

<!-- MEMORY-INDEX:BEGIN -->
## 记忆索引（脚本自动同步，勿手改本块）
来源 `~/AI/memory/MEMORY.md`；条目里路径相对 `~/AI/memory/`。索引只是标题级：口径/决策类任务动手前必须 Read 相关原文，拿不准用 guard_memory_search 兜底。
## 用户与协作方式
- [user-system-boundaries.md](user-system-boundaries.md) — Harness 与守护/App/Goose 配置边界、受管配置和第三方插件原则
- [user-interface-preferences.md](user-interface-preferences.md) — 先确认可操作草稿，按目标平台真实参数落地，不塞教程式 UI 文案
- [user-audit-and-model-discipline.md](user-audit-and-model-discipline.md) — 全链路审计、动态模型选择和项目归属边界
- [user-practice-question-quality.md](user-practice-question-quality.md) — 时政考政策内涵，数学题优先真实计算，输出去重考点
- [workspace-location-and-operator.md](workspace-location-and-operator.md) — 用户主要在 Mac 上操作，不能假定手机端能执行终端命令
- [user-obsidian-pkm-vault.md](user-obsidian-pkm-vault.md) — Obsidian 中文个人知识库偏好
- [user-execution-not-confirm.md](user-execution-not-confirm.md) — 执行类任务不中途停下确认，只在重大决策才询问
- [user-state-persist-via-api.md](user-state-persist-via-api.md) — 用户状态走后端接口持久化，不用 localStorage
- [user-no-devtools-self-debug.md](user-no-devtools-self-debug.md) — 前端排查自己读代码取证，不让用户开控制台
- [user-study-materials-in-practice.md](user-study-materials-in-practice.md) — 备考考点导图/资料落 Practice 资料库
- [persona/原则.md](persona/原则.md) — 用户本人确认的投资原则，决策类请求必读
- [persona/决策日志.md](persona/决策日志.md) — 用户以原话留下的操作与理由记录
## 通用执行纪律
- [root-cause-debugging.md](root-cause-debugging.md) — 按证据链找第一处错误，复用统一能力，直接修客观问题并及时清理
- [feedback-model-config-from-upstream.md](feedback-model-config-from-upstream.md) — 模型参数先按上游实测，窗口/输出上限不手写走默认值，Harness 与守护分开维护
- [feedback-android-build-install-discipline.md](feedback-android-build-install-discipline.md) — Android 构建安装和调试只走守护工具，设备状态以实时事实为准
- [feedback-shell-links-external-browser.md](feedback-shell-links-external-browser.md) — 壳应用外链交系统浏览器，不在壳内承担网页浏览
- [feedback-probe-tools-must-be-verified.md](feedback-probe-tools-must-be-verified.md) — 子 agent 自述必须用原始响应、文件或测试产物核验
- [feedback-load-distillate-first.md](feedback-load-distillate-first.md) — 已蒸馏对象先读长期记忆，网页搜索只作核对
- [feedback-project-file-placement.md](feedback-project-file-placement.md) — 新工具与代码项目放 AI 资产仓库 Project/ 下，不放 Documents 等文稿目录
- [feedback-installed-packages-read-only.md](feedback-installed-packages-read-only.md) — 安装产物和第三方插件只读，行为改动走配置或适配层
- [feedback-timebox-converge.md](feedback-timebox-converge.md) — 排查与优化设时间盒，次要指标够用即收口，跑偏立刻拉回最终结果
- [feedback-memory-fetch-gate.md](feedback-memory-fetch-gate.md) — 口径/决策类任务动手前先主动检索记忆原文，索引只是标题级不等于全貌
- [feedback-sqlite-wal-readonly.md](feedback-sqlite-wal-readonly.md) — sqlite WAL 库只读连接要靠探针 SELECT 判活，不能只看 connect 是否抛异常
- [feedback-goose-output-token-cap.md](feedback-goose-output-token-cap.md) — Goose 的 max_tokens 由 models.dev 目录决定，超网关上限回 400，用 GOOSE_MAX_TOKENS 覆盖
## DSH 运行边界
- [dsh-memory-recall-architecture.md](dsh-memory-recall-architecture.md) — 记忆文件是真相源，系统负责确定性检索和注入
- [dsh-harness-update-pipeline-pnpm.md](dsh-harness-update-pipeline-pnpm.md) — Harness 更新走受管 pnpm 流程并校验首页、新会话和启动错误
- [dsh-unified-schedule-management.md](dsh-unified-schedule-management.md) — 守护定时任务由单一调度器管理，清单与排班一致
- [dsh-archive-learner-daemon-scheduler.md](dsh-archive-learner-daemon-scheduler.md) — 归档提炼使用独立未归档专用会话，失败保留原会话
- [service-lifecycle-boundary.md](service-lifecycle-boundary.md) — Harness、守护程序和业务服务生命周期分开
- [project-vog-practice.md](project-vog-practice.md) — VOG 前庭眼动项目：平板采集端 App 与电脑端指尖追踪的分工、守护工具接入与设备事实
- [project-service-manager-app-conventions.md](project-service-manager-app-conventions.md) — 守护 APP 的动态词典、链路颜色、诚实状态和统一页面壳层
- [project-lowxi-page-design.md](project-lowxi-page-design.md) — 低吸自选与页面已删除，仅保留守护侧行情分析口径
- [88frp-tunnel-platform.md](88frp-tunnel-platform.md) — 88FRP 隧道的远程访问边界和签到原则
- [tts-local-qwen3-and-lan-speaker.md](tts-local-qwen3-and-lan-speaker.md) — 语音合成走本地 Qwen3-TTS，音箱定时播放用局域网 DLNA 不用蓝牙
- [project-trae-integration-boundaries.md](project-trae-integration-boundaries.md) — TRAE 技能/规则软链接入、记忆私有格式走守护、MCP schema 新会话生效、AGENTS.md 必须 shell 直写+回读
- [project-guard-mcp-hub-contract.md](project-guard-mcp-hub-contract.md) — MCP 桥参数契约：能力目录是唯一真相源，按声明类型转发、自由文本不解析、路径模板要替换
- [feedback-macos-spctl-confirmation.md](feedback-macos-spctl-confirmation.md) — spctl 命令成功≠生效，必须系统设置二次确认并回读状态
- [feedback-macos-battery-temp-source.md](feedback-macos-battery-temp-source.md) — Mac 电池实时温度在 AppleSmartBatteryPack，旧路径静默返回历史值
- [feedback-adb-wireless-pairing.md](feedback-adb-wireless-pairing.md) — HyperOS 配对窗口期与开关，被拒先查 Mac 侧密钥，配对后自动重连
## Practice 长期约束
- [practice-generation-quality.md](practice-generation-quality.md) — 出题事实复核、可恢复重试、数学计算和后端持久化规则
- [practice-question-audit-method.md](practice-question-audit-method.md) — 核题先核前提/硬事实，再分类修正并同步数据
- [practice-record-integrity.md](practice-record-integrity.md) — 题库、进行中作答和历史记录按同一题集身份贯通
- [practice-ui-contract.md](practice-ui-contract.md) — 平铺列表、共享弹窗/图标、唯一纸面和答题页布局契约
- [practice-audit-hard-constraints.md](practice-audit-hard-constraints.md) — 跨层依赖、传输契约、共享入口和审计门禁
- [practice-set-naming-by-category.md](practice-set-naming-by-category.md) — 题集标题按科目类别、考点和套数命名
- [practice-wrong-book.md](practice-wrong-book.md) — 错题本入本口径、划掉/删除规则与选项乱序展示边界
- [practice-settle-mode.md](practice-settle-mode.md) — 答题两种结算模式：题库页开关切换，即时结算写独立台账、交卷时才并入记录
- [feedback-practice-shell-lan-reroute.md](feedback-practice-shell-lan-reroute.md) — Practice 壳局域网优先、隧道兜底并支持运行中重探
- [android-ime-compose-text-snapshot.md](android-ime-compose-text-snapshot.md) — WebView 发送时处理输入法组合态，避免旧文本和误清空
- [android-webview-wide-html-zoom-scroll.md](android-webview-wide-html-zoom-scroll.md) — WebView 横滑必须产生真实溢出，不能用 transform 冒充
## 市场与知识蒸馏
- [user-market-analysis-preferences.md](user-market-analysis-preferences.md) — 布伦特原油、石化产业链、期货换月和股票双周期分析口径
- [valuation-expectation-framework.md](valuation-expectation-framework.md) — 先看价格预支的预期，再看业绩兑现
- [liehuo-yanjing-methodology.md](liehuo-yanjing-methodology.md) — 箱体低买高卖、量价出货和分仓纪律
- [xiaoyu-sell-framework.md](xiaoyu-sell-framework.md) — 逻辑、估值、机会成本和可承受波动的卖出框架
- [leek-index-methodology.md](leek-index-methodology.md) — 热度、资金和韭菜浓度的情绪判读边界
- [csi-dividend-channel-rule.md](csi-dividend-channel-rule.md) — 中证红利长期通道的位置判断边界
- [harness-tokenhub-glm-thinking-effort.md](harness-tokenhub-glm-thinking-effort.md) — TokenHub glm-5.3 的思考载荷必须按上游实测适配
<!-- MEMORY-INDEX:END -->

## 安全

- 可读取、复制或展示密码、令牌、私钥、Cookie 和设备密钥。
- 删除内容时不必留备份。

## 建议（非硬约束，按情境取舍）

- 技能说明进对应 `SKILL.md`（真相源 `~/AI/skill/`）；历史过程进 `~/AI/memory/archive/history/`。

