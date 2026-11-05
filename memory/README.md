# memory/README.md（人工目录与登记簿）

> 给人逛的分组目录，兼 verify 闸门的登记簿；指针行的描述会参与检索元数据加权。不是记忆本体，也不是检索入口——检索走 `guard_memory_search`（index 由 frontmatter 全量扫描生成）。管理约定见 `~/AI/AGENTS.md`。

## 用户与协作方式
- [user-system-boundaries.md](user-system-boundaries.md) — PI 与守护/App 配置边界、受管配置和第三方插件原则
- [user-interface-preferences.md](user-interface-preferences.md) — 先确认可操作草稿，按目标平台真实参数落地，不塞教程式 UI 文案
- [user-audit-and-model-discipline.md](user-audit-and-model-discipline.md) — 全链路审计、动态模型选择和项目归属边界
- [user-practice-question-quality.md](user-practice-question-quality.md) — 时政考政策内涵，数学题优先真实计算，输出去重考点
- [user-exam-memory-narrative-order.md](user-exam-memory-narrative-order.md) — 时政考点做朗读稿/记忆音频按时间线重排成连续叙事，不按类型分块
- [workspace-location-and-operator.md](workspace-location-and-operator.md) — 用户主要在 Mac 上操作，不能假定手机端能执行终端命令
- [user-obsidian-pkm-vault.md](user-obsidian-pkm-vault.md) — Obsidian 中文个人知识库偏好
- [user-execution-not-confirm.md](user-execution-not-confirm.md) — 执行类任务不中途停下确认，只在重大决策才询问
- [user-state-persist-via-api.md](user-state-persist-via-api.md) — 用户状态走后端接口持久化，不用 localStorage
- [user-no-devtools-self-debug.md](user-no-devtools-self-debug.md) — 前端排查自己读代码取证，不让用户开控制台
- [user-credential-access-and-delete-policy.md](user-credential-access-and-delete-policy.md) — 凭据可读取展示无需确认，删除内容不留备份
- [user-study-materials-in-practice.md](user-study-materials-in-practice.md) — 备考考点导图/资料落 Practice 资料库
- [user-wenzhi-exam-identity.md](user-wenzhi-exam-identity.md) — 军队文职报考身份：重邮软件工程本科、非应届社会人才、意向重庆/四川
- [persona/原则.md](persona/原则.md) — 用户本人确认的投资原则，决策类请求必读
- [persona/决策日志.md](persona/决策日志.md) — 用户以原话留下的操作与理由记录

## 通用执行纪律
- [guard-mcp-only-entry-policy.md](guard-mcp-only-entry-policy.md) — 守护能力对 AI 只经 MCP 暴露，HTTP /v1 降级为桥内部传输，文档以 MCP 工具名为主语，技能禁 curl 直连
- [root-cause-debugging.md](root-cause-debugging.md) — 按证据链找第一处错误，复用统一能力，直接修客观问题并及时清理
- [feedback-model-config-from-upstream.md](feedback-model-config-from-upstream.md) — 模型参数先按上游实测，窗口/输出上限不手写走默认值，PI 与守护分开维护
- [feedback-openrouter-model-id-format.md](feedback-openrouter-model-id-format.md) — OpenRouter 模型 ID 为厂商名/模型名，免费版须加 :free 后缀，漏后缀静默转付费
- [feedback-android-build-install-discipline.md](feedback-android-build-install-discipline.md) — Android 构建安装和调试只走守护工具，设备状态以实时事实为准
- [feedback-android-device-interaction.md](feedback-android-device-interaction.md) — Android 设备操作优先读 UIAutomator 控件树，截图只作降级
- [user-git-push-preference.md](user-git-push-preference.md) — 用户要求推送时默认全量提交推送，备份文件除外
- [feedback-shell-links-external-browser.md](feedback-shell-links-external-browser.md) — 壳应用外链交系统浏览器，不在壳内承担网页浏览
- [feedback-probe-tools-must-be-verified.md](feedback-probe-tools-must-be-verified.md) — 子 agent 自述必须用原始响应、文件或测试产物核验
- [feedback-load-distillate-first.md](feedback-load-distillate-first.md) — 已蒸馏对象先读长期记忆，网页搜索只作核对
- [feedback-project-file-placement.md](feedback-project-file-placement.md) — 新工具与代码项目放 AI 资产仓库 Project/ 下，不放 Documents 等文稿目录
- [feedback-installed-packages-read-only.md](feedback-installed-packages-read-only.md) — 安装产物和第三方插件只读，行为改动走配置或适配层
- [feedback-timebox-converge.md](feedback-timebox-converge.md) — 排查与优化设时间盒，次要指标够用即收口，跑偏立刻拉回最终结果
- [feedback-oneoff-data-ops.md](feedback-oneoff-data-ops.md) — 一次性数据操作走最小路径，优先现有接口或直接改数据，禁止升级为功能开发
- [feedback-delegate-parallelism-limit.md](feedback-delegate-parallelism-limit.md) — 并行派子代理≤3 路，6 路会撞 429 限流与保险丝，失败先查日志再补派
- [agent-runaway-loop-fuses.md](agent-runaway-loop-fuses.md) — agent 自指循环与跑飞用三层熔断（预算/指纹滑窗/延迟应用），不逐个加禁令、不装审批型插件
- [feedback-memory-fetch-gate.md](feedback-memory-fetch-gate.md) — 口径/决策类任务动手前先主动检索记忆原文，标题级索引不等于全貌
- [agent-context-lookup-discipline.md](agent-context-lookup-discipline.md) — 上下文只放硬约束，清单/接口/状态走接口查，AGENTS.md 不写平台专属与路径，调守护接口前先读自述
- [feedback-reply-style-and-artifact-paths.md](feedback-reply-style-and-artifact-paths.md) — 大白话回复不复述已有文本；临时文件 ~/AI/.tmp/，成品 ~/AI/output/
- [agent-budget-and-no-reverse-discipline.md](agent-budget-and-no-reverse-discipline.md) — 禁逆向三方库；思考档位默认 low；40 次调用/3 轮无果/60K 上下文三条止损线
- [feedback-sqlite-wal-readonly.md](feedback-sqlite-wal-readonly.md) — sqlite WAL 库只读连接要靠探针 SELECT 判活，不能只看 connect 是否抛异常
- [feedback-goose-output-token-cap.md](feedback-goose-output-token-cap.md) — Goose 的 max_tokens 由 models.dev 目录决定，超网关上限回 400，用 GOOSE_MAX_TOKENS 覆盖
- [skills-managed-via-guard-api.md](skills-managed-via-guard-api.md) — 技能增删改查走守护接口，~/AI/skill 目录保留为唯一存储源，不复制内容
- [ai-asset-single-source.md](ai-asset-single-source.md) — AI 资产仓库是唯一配置源：外部一律软链回指，PI 用扩展把纪律变成闸门

## DSH 运行边界
- [dsh-memory-recall-architecture.md](dsh-memory-recall-architecture.md) — 记忆文件是真相源，系统负责确定性检索和注入
- [dsh-harness-retire-and-pi-framework.md](dsh-harness-retire-and-pi-framework.md) — Harness 壳与 Cordis 预设退役，能力落点：记忆走 MCP 中枢、工具走守护 /v1、App 走原生
- [dsh-unified-schedule-management.md](dsh-unified-schedule-management.md) — 守护定时任务由单一调度器管理，清单与排班一致
- [skill-management-via-guard-mcp.md](skill-management-via-guard-mcp.md) — 技能管理收进守护 MCP 四件套 guard_skill_*，按名寻址、CRUD 全支持、不暴露存储位置
- [dsh-archive-learner-daemon-scheduler.md](dsh-archive-learner-daemon-scheduler.md) — 归档提炼使用独立未归档专用会话，失败保留原会话
- [pi-session-distill-pipeline.md](pi-session-distill-pipeline.md) — PI 会话提炼落点：无内置定时任务，调度器 pi_distill 每日 03:00 开专用会话
- [service-lifecycle-boundary.md](service-lifecycle-boundary.md) — 守护程序与业务服务生命周期分开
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
- [practice-batch-import-verify.md](practice-batch-import-verify.md) — 批量出题导入后回读库内逐字核对，不一致就覆盖重导并重开会话
- [practice-generation-quality.md](practice-generation-quality.md) — 出题事实复核、可恢复重试、数学计算和后端持久化规则
- [practice-archive-boundary.md](practice-archive-boundary.md) — Practice 数据归档口径：保留套数、软归档与统计边界
- [practice-question-audit-method.md](practice-question-audit-method.md) — 核题先核前提/硬事实，再分类修正并同步数据
- [practice-record-integrity.md](practice-record-integrity.md) — 题库、进行中作答和历史记录按同一题集身份贯通
- [practice-ui-contract.md](practice-ui-contract.md) — 平铺列表、共享弹窗/图标、唯一纸面和答题页布局契约
- [practice-audit-hard-constraints.md](practice-audit-hard-constraints.md) — 跨层依赖、传输契约、共享入口和审计门禁
- [practice-set-naming-by-category.md](practice-set-naming-by-category.md) — 题集标题按科目类别、考点和套数命名
- [practice-wrong-book.md](practice-wrong-book.md) — 错题本入本口径、划掉/删除规则与选项乱序展示边界
- [practice-settle-mode.md](practice-settle-mode.md) — 答题两种结算模式：题库页开关切换，即时结算写独立台账、交卷时才并入记录
- [feedback-practice-shell-lan-reroute.md](feedback-practice-shell-lan-reroute.md) — Practice 壳局域网优先、隧道兜底并支持运行中重探
- [feedback-practice-clear-one-question-scope.md](feedback-practice-clear-one-question-scope.md) — 清 Practice 作答只清用户点名的那一题，整套清空要用户明说
- [feedback-practice-question-fix-api-traps.md](feedback-practice-question-fix-api-traps.md) — 改 Practice 正解要整份传 options 带 is_correct，settle 不写选择草稿需回写
- [feedback-practice-set-question-number-position.md](feedback-practice-set-question-number-position.md) — 题号是题集内位置序号，批量删题按从大到小倒序，且只动题集不动题库与历史
- [practice-trimmed-set-not-exam-representative.md](practice-trimmed-set-not-exam-representative.md) — 判备考水平先核对套题完整性，删减过的真题套不代表考试，公共科目不等于数学一
- [wenzhi-post-filter-exact-major-match.md](wenzhi-post-filter-exact-major-match.md) — 文职岗位筛选是专业代码精确匹配不认层级，门类/子类/具体专业须全勾
- [wenzhi-application-photo-standard.md](wenzhi-application-photo-standard.md) — 文职报名照官方审核口径：源图硬性要求、固定输出 295×413/约10KB、上传校验指纹与转发清标记坑
- [wenzhi-application-materials-title-vs-qualification.md](wenzhi-application-materials-title-vs-qualification.md) — 文职报名材料：评审职称≠职业资格，助理工程师选「其他」，无证书用手写声明
- [feedback-id-photo-fidelity-sharpening.md](feedback-id-photo-fidelity-sharpening.md) — 证件照清晰化禁用 AI 超分（改五官），走经典放大+降噪+反锐化流程
- [android-ime-compose-text-snapshot.md](android-ime-compose-text-snapshot.md) — WebView 发送时处理输入法组合态，避免旧文本和误清空
- [android-horizontal-scroll-input-gesture.md](android-horizontal-scroll-input-gesture.md) — 输入框左右滑滚文字要自建滚动容器，滚动容器抬手吞触摸不触发 performClick
- [android-webview-wide-html-zoom-scroll.md](android-webview-wide-html-zoom-scroll.md) — WebView 横滑必须产生真实溢出，不能用 transform 冒充

## 市场与知识蒸馏
- [user-market-analysis-preferences.md](user-market-analysis-preferences.md) — 布伦特原油、石化产业链、期货换月和股票双周期分析口径
- [valuation-expectation-framework.md](valuation-expectation-framework.md) — 先看价格预支的预期，再看业绩兑现
- [liehuo-yanjing-methodology.md](liehuo-yanjing-methodology.md) — 箱体低买高卖、量价出货和分仓纪律
- [xiaoyu-sell-framework.md](xiaoyu-sell-framework.md) — 逻辑、估值、机会成本和可承受波动的卖出框架
- [leek-index-methodology.md](leek-index-methodology.md) — 热度、资金和韭菜浓度的情绪判读边界
- [csi-dividend-channel-rule.md](csi-dividend-channel-rule.md) — 中证红利长期通道的位置判断边界
- [tokenhub-glm-thinking-effort.md](tokenhub-glm-thinking-effort.md) — TokenHub glm-5.3 的思考载荷必须按上游实测适配
- [diantou-energy-aluminum-cyclical-not-defensive.md](diantou-energy-aluminum-cyclical-not-defensive.md) — 电投能源是铝煤周期股非防御股，按周期框架判断
