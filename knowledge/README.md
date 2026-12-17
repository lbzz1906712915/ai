# 记忆目录

> 人工目录兼 verify 登记簿。AI 侧定位记忆用 grep 本目录或读这份索引，正文各自读文件；`GET /v1/search/all?source=memory`（`kind=index` 全目录、`file=` 取原文）保留给 App 与人工排查。每篇的一句话摘要以 frontmatter `description` 为准。

## 用户与协作方式
- [user-working-preferences](user-working-preferences.md) — 工作方式硬偏好
- [user-knowledge-delivery-targets](user-knowledge-delivery-targets.md) — 知识产出落点
- [user-llm-channel-selection-policy](user-llm-channel-selection-policy.md) — 模型与通道选择口径
- [feedback-no-narration-in-deliverables](feedback-no-narration-in-deliverables.md) — 交付物不写解释与铺垫
- [feedback-ui-preview-before-component-library](feedback-ui-preview-before-component-library.md) — UI 先落效果再入组件库
- [user-prefers-rebuild-over-patching](user-prefers-rebuild-over-patching.md) — 结构性问题用户接受推倒重来，不认在旧结构上加边加字段的补丁
- [ui-draft-no-build-until-user-approves](ui-draft-no-build-until-user-approves.md) — 用户只要草稿时只交草稿页与图，不说「落地」就不碰代码、不打包发版
- [user-algorithm-learning-shape-over-code](user-algorithm-learning-shape-over-code.md) — 用户是软件工程出身，学算法只要认问题形状、挑算法族和验收，代码交给 AI 写

## 执行纪律
- [agent-execution-discipline](agent-execution-discipline.md) — 执行纪律汇总
- [agent-runaway-loop-fuses](agent-runaway-loop-fuses.md) — 跑飞熔断
- [memory-recall-discipline](memory-recall-discipline.md) — 记忆结构与检索口径
- [ai-behavior-rules-must-be-mechanically-decidable](ai-behavior-rules-must-be-mechanically-decidable.md) — AI 规则要写成可判阈值
- [skill-store-directory-must-stay](skill-store-directory-must-stay.md) — 技能存储源
- [feedback-memory-ingest-rules](feedback-memory-ingest-rules.md) — 记忆准入门槛与冲突裁决口径
- [android-build-via-plain-http](android-build-via-plain-http.md) — 安卓构建安装/配对/重连只走普通 HTTP 接口，不进 MCP 工具上下文
- [agent-context-budget](agent-context-budget.md) — 执行熔断按客观重复特征拦而非调用次数；定位阶段连查几十次不拦
- [feedback-test-requires-explicit-permission](feedback-test-requires-explicit-permission.md) — 无用户当次明确许可不做任何测试；构建安装不算测试，装完交验收
- [search-not-in-mcp](search-not-in-mcp.md) — 检索接口不进 MCP：AI 定位内容用 grep 与 README 索引，/v1
- [dev-api-tunnel-switch-server-side](dev-api-tunnel-switch-server-side.md) — 接口外网开关在服务端：/api/v1/tunnel/route 写 tunnel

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
- [investment-window-extension-relative-strength](investment-window-extension-relative-strength.md) — 到期未减的持仓窗口只按收盘相对强度延长，最多两次，盘中读数与资金承接叙事不算

## 未分组

- [agent-md-single-entry](agent-md-single-entry.md) — Agent MD 是唯一入口：不引用其他文件，其余信息一律按需检索
- [mcp-single-gateway-non-mandatory](mcp-single-gateway-non-mandatory.md) — MCP 只保留单一网关且非强制调用
- [ui-glass-drawer-spec](ui-glass-drawer-spec.md) — 抽屉统一走组件库液态玻璃：深色黑雾、浅色白雾，弃用自调透明度
- [min-consumption-reuse-existing](min-consumption-reuse-existing.md) — 最小消耗达标：先用现成项目或组件二次开发，未经允许不从零搭建
- [app-ui-component-library-only](app-ui-component-library-only.md) — App 界面一律用组件库现成组件，子页面不显示描述信息
- [agent-scan-isolation-system-hook](agent-scan-isolation-system-hook.md) — 跨项目/跨系统乱读靠系统级集中拦截器拦，不靠 Agent MD
- [guard-search-scoped-by-type](guard-search-scoped-by-type.md) — 检索一律带类型，不提供一次查全量的入口
- [ui-parallel-not-serial](ui-parallel-not-serial.md) — 同类检查/批处理默认并行，不做串行
- [guard-tools-assist-not-replace](guard-tools-assist-not-replace.md) — 守护工具只辅助 AI 不替代其能力：去重/截断/精简/能力隐藏一律移除，清单只留
- [memory-dream-no-report-on-disk](memory-dream-no-report-on-disk.md) — 夜间记忆整理照常跑，但不再产 Dreams 报告；台账等每日无用产物不落 Git
- [ui-sidebar-fullbleed-rim](ui-sidebar-fullbleed-rim.md) — 侧栏通高贴边盖顶栏、只描朝向正文一侧边光；子页面不挂侧栏把手
- [security-baseline-no-vpn](security-baseline-no-vpn.md) — 单用户后端只做基本安全：不装 VPN、不做指纹令牌，用局域网自动开关公网隧道
- [desktop-app-must-repackage](desktop-app-must-repackage.md) — 桌面 App 改完必须重新打包并覆盖安装位置才算交付，前端 dist 不算
- [guard-connected-devices-partial-stale](guard-connected-devices-partial-stale.md) — connected_devices 只在设备列表全空时才重连，掉一台会让装机静默
- [music-source-engine-quickjs](music-source-engine-quickjs.md) — 聆音源引擎与换源口径
- [frp-node-daily-patrol-policy](frp-node-daily-patrol-policy.md) — 隧道节点巡检与切换口径
- [user-third-party-app-picks](user-third-party-app-picks.md) — 第三方客户端与搜索引擎取向
- [ui-danger-hold-to-trigger](ui-danger-hold-to-trigger.md) — 危险按钮按住触发口径
- [browser-icon-saturn-spec](browser-icon-saturn-spec.md) — 方寸浏览器图标定稿
- [ui-panel-inner-elements-follow-glass](ui-panel-inner-elements-follow-glass.md) — 玻璃面板内元素的材质归属
- [ui-light-theme-three-way-switch](ui-light-theme-three-way-switch.md) — 主题切换三档口径
- [android-build-auto-install-after-change](android-build-auto-install-after-change.md) — 改完默认构建安装
- [fangcun-model-picker-folding](fangcun-model-picker-folding.md) — 模型选择改为悬浮面板平铺（折叠栏已弃用）；额度只显示本周与本月
- [music-desktop-shortcuts](music-desktop-shortcuts.md) — 聆的长按快捷方式：收藏音乐在上、每日推荐在下，点击都后台起播；列表统一叫收藏音乐
- [ui-back-key-pops-inner-level](ui-back-key-pops-inner-level.md) — 系统返回在子页面里先退页内层级，到最上层才退出子页面
- [user-prefers-newest-tech](user-prefers-newest-tech.md) — 选技术不迁就老方案，有更新更好的直接用上
- [ocr-scan-benchmark-camscanner](ocr-scan-benchmark-camscanner.md) — 文档扫描与 OCR 效果验收以扫描全能王同页输出为对照基准
- [scan-stack-self-built](scan-stack-self-built.md) — 扫描链路不买商业 SDK：DocAligner+手动旋转+原生 PDF；OCR 入口已从 AI资产 整体移除
- [ocr-tuning-in-chat-before-app](ocr-tuning-in-chat-before-app.md) — 图像算法调参期在会话里直接出对比图，定稿后才改 App 装机
- [fangcun-asset-app-division](fangcun-asset-app-division.md) — 方寸只留聊天与定时任务入口，文件/日志/指标归 AI资产仪表盘；方寸保留聊天内文
- [camera-purchase-mature-parts-only](camera-purchase-mature-parts-only.md) — 硬件采购只提市售成熟方案、只用供应商原厂配套，不自购接圈组装
- [vendor-spec-sheet-params-only](vendor-spec-sheet-params-only.md) — 给供应商的参数表只写硬件参数：不带实验对象、软件、机械与交付条款，表头直起不加标题
- [no-reverse-engineering-commercial-apps](no-reverse-engineering-commercial-apps.md) — 不逆向破解商业 App 取算法与会员；给红果这类套壳改包去广告走不通，最终装回官方原版
- [fangcun-share-quote-to-chat](fangcun-share-quote-to-chat.md) — 方寸分享面板取消「传到电脑」，改为「引用到聊天」多选进待发送附件条
- [ui-sidebar-swipe-direction](ui-sidebar-swipe-direction.md) — 侧栏手势统一：右划开左栏、左划开右栏，由组件库一个入口供给所有 App
- [ui-popover-motion-fade-shift](ui-popover-motion-fade-shift.md) — 就地浮层用淡入淡出＋小位移，玻璃模糊随透明度收缩；弹簧改高度与缩放已弃用
- [ui-file-batch-bar-single-row](ui-file-batch-bar-single-row.md) — 文件长按批量操作栏改一排：左侧「N 项」＋右侧六个小按钮，两排方案已弃用
- [ai-asset-app-no-search-page](ai-asset-app-no-search-page.md) — AI资产 App 不做搜索页与命中段页，检索只留给 AI 侧接口
- [fangcun-thinking-effort-labels](fangcun-thinking-effort-labels.md) — 思考强度档位直接照抄 OpenCode 官方 variant id，不翻成中文、不写死档数
- [schedule-nightly-chain-grouping](schedule-nightly-chain-grouping.md) — 定时任务按「要模型的独立、纯脚本并进夜间固定链」合并，少开任务卡
- [schedule-card-and-log-dialog](schedule-card-and-log-dialog.md) — 定时任务卡直接显示完整用途描述，点开的弹窗只留运行日志，不重复时间与标题
- [api-semantics-single-source](api-semantics-single-source.md) — 一个功能点只许在一个文件描述、索引入口只准一个；接口语义唯一源为 OpenAPI
- [ai-asset-graph-four-domains](ai-asset-graph-four-domains.md) — 资产全景图分知识/能力/接口/运行四域，数据由守护统一拼一次，入口在 AI资产侧
- [chime-per-turn-once](chime-per-turn-once.md) — 任务完成提醒由守护侧发声，整轮任务只响一声，失败音优先，打断不响
- [ui-motion-vibrate-at-effective-moment](ui-motion-vibrate-at-effective-moment.md) — 点击展开与悬浮弹窗触发都要带震动，震动对齐动作实际生效时刻；这类动效要写进组件库
- [fangcun-build-thinking-icon-motion](fangcun-build-thinking-icon-motion.md) — 思考图标定为天平并与齿轮同规格，灯丝灯泡、云气泡、无限符号已弃用
- [fangcun-chat-stream-char-by-char](fangcun-chat-stream-char-by-char.md) — 聊天流式输出要逐字平滑写出，不能成块突兀出现；历史消息整段直接显示不重播
- [ai-asset-mac-volume-slider-placement](ai-asset-mac-volume-slider-placement.md) — AI资产 Mac 指标卡卡面只放 CPU/内存/磁盘/电量，音量滑块放在点开后的
- [browser-download-progress-notification-only](browser-download-progress-notification-only.md) — 浏览器触发下载后地址栏下方不留任何提示容器，进度与结果只在通知栏常驻通知里显示
- [install-other-channel-apk-keep-data-if-possible](install-other-channel-apk-keep-data-if-possible.md) — 把另一渠道的同一 App 装到已有官方版的设备上，先试保数据覆盖安装，签名冲突就
- [camscanner-scan-chain-adapted](camscanner-scan-chain-adapted.md) — 扫描王的效果直接跑它自己的代码（app_process 加载 APK）；增强权重
- [guard-share-link-default-24h](guard-share-link-default-24h.md) — 用户要文件时直接生成守护的分享链接，默认 24 小时自然过期，不需要白名单设备
- [fangcun-voice-call-pipeline-choice](fangcun-voice-call-pipeline-choice.md) — 语音通话方向仍未拍板：端到端只支持 OpenAI 且不能用工具，分段模式任意模型
- [fangcun-voice-first-token-latency-budget](fangcun-voice-first-token-latency-budget.md) — 语音通话要求首字 300–500ms 才像对话，DeepSeek Flash 各
- [fangcun-chat-composer-opencode-card](fangcun-chat-composer-opencode-card.md) — 方寸输入框按 OpenCode 移动版做成卡片（文字＋底部按钮条），默认按住说话
- [fangcun-asr-ondevice-pipeline](fangcun-asr-ondevice-pipeline.md) — 方寸语音链路在 Mac 端，用户维持 Qwen3-ASR-1.7B；热词靠 logits 偏置，准确率收益在提示词
- [fangcun-asr-midstream-words-only](fangcun-asr-midstream-words-only.md) — 方寸语音输入录音与转写都不显示文案，只用点阵；转写期间点阵区拦截触摸
- [user-reply-under-200-chars](user-reply-under-200-chars.md) — 所有给用户的汇报、结论、解释一律压到 200 字以内，汇报也算，超了先砍再发
- [android-predictive-back-effect](android-predictive-back-effect.md) — 自家 Android App 统一开启预测性返回特效：返回手势按住时整页缩成圆角
- [fangcun-voice-dot-cancel-line](fangcun-voice-dot-cancel-line.md) — 方寸语音点阵铺满输入卡并跟随主题前景色，仅上滑过取消线时点阵与边框变红；取消按按
- [fangcun-process-panel-expand-app-only](fangcun-process-panel-expand-app-only.md) — 方寸过程面板逐行展开全文只改 App 侧，历史回放思考仍按摘要显示
- [agent-md-rules-page-root-only-plaintext](agent-md-rules-page-root-only-plaintext.md) — 规则页只读 AI 根目录的 AGENTS.md，且该文件用纯文本、一条规则一段、
- [skill-descriptions-chinese-ids-english](skill-descriptions-chinese-ids-english.md) — 技能描述用中文、技能 id 保持英文；与内置重复或属通用常识的自建技能删掉
- [manju-follow-openhongguo-thirdparty](manju-follow-openhongguo-thirdparty.md) — 红果漫剧追更走第三方 openhongguo，取数只在守护；卡片三列，集数压封面左下角、状态压右下角、长按封面出移除
- [ui-pull-to-refresh-at-app-top](ui-pull-to-refresh-at-app-top.md) — 下拉刷新层要包住整页含页头，指示器从 App 最上方滑出；页面内层不再重复让状态
- [fangcun-transcribe-dot-scan-stars](fangcun-transcribe-dot-scan-stars.md) — 转录中点阵保留音波扫描＋扫过区域小星星，弃用复用「在听」双迹线版；周期2秒/余辉
- [fangcun-chat-switch-loading-orb](fangcun-chat-switch-loading-orb.md) — 方寸加载态与新会话空态都是整屏烟花点阵，只画点亮过的点；小火箭与大括号图标已弃用
- [fangcun-session-drawer-layout](fangcun-session-drawer-layout.md) — 方寸侧栏新建会话独占最上方、下方 2×2 紧凑宫格无卡片壳，归档压灰；平板点会话
- [ai-asset-dashboard-card-layout](ai-asset-dashboard-card-layout.md) — AI资产首页卡统一「首排图标＋名、次排数字＋描述」，平板三列铺满；设置卡无描述、
- [agent-tool-output-and-fuse-direction](agent-tool-output-and-fuse-direction.md) — 单次读取上限拍板 50KB/2000 行不取 64KB；熔断按改判据不按放宽次数
- [fangcun-audio-generation-ark](fangcun-audio-generation-ark.md) — 生成音频直连火山方舟接口，Key 在配置库 voice.ark，按分钟计费
- [fangcun-message-revert-quote](fangcun-message-revert-quote.md) — 长按自己气泡出横排「撤回/引用」：撤回真删引擎上下文，引用原文进待发送附件
- [browser-bookmark-icon-card](browser-bookmark-icon-card.md) — 方寸浏览器书签改为图标为主的小卡网格，不再一条占一整行
- [fangcun-wartime-anniversary-broadcast](fangcun-wartime-anniversary-broadcast.md) — 军队时政早听稿只讲整数周年考点：不念年份、不寒暄、不加衔接
- [fangcun-morning-audio-local-speaker](fangcun-morning-audio-local-speaker.md) — 早听走 Mac 本机扬声器；小爱音箱 DLNA 投播已弃用（回 200 不等于出声）
- [fangcun-popup-actions-no-glass](fangcun-popup-actions-no-glass.md) — 气泡长按弹层按钮背板只留淡色+边光，不铺白底白雾，也不改窗口模糊
- [fangcun-process-ending-copy-button](fangcun-process-ending-copy-button.md) — 方寸撤掉「已结束」标记，改为每轮正常收尾在正文末尾放裸复制图标
- [fangcun-chat-list-spring-entrance](fangcun-chat-list-spring-entrance.md) — 方寸聊天新消息弹簧进场（自己右侧、AI 左侧），历史回填与整表替换不弹；文字露脸
- [user-no-ops-alerts](user-no-ops-alerts.md) — 用户不要证书临期、出口不通这类运维告警，直接忽略；链路风险只记事实不加告警
- [user-thirdparty-model-minimal-blast-radius](user-thirdparty-model-minimal-blast-radius.md) — 接第三方模型只改该 provider 一条链路，不动 hosts/默认模型等全局
- [use-existing-system-before-new-structures](use-existing-system-before-new-structures.md) — 用户要求沿他已设计的体系补判据，不许为单个需求另造新结构或新闸门治标
- [agent-shallow-calls-weak-model-guard](agent-shallow-calls-weak-model-guard.md) — 弱模型几百次浅调用：默认 plan 与全局加闸都不要，按档位设步数并做批量取数入
- [fangcun-empty-state-no-weather](fangcun-empty-state-no-weather.md) — 方寸空态不再跟随天气：定位与天气特效体系已删，空态只做点阵特效
- [music-search-page-no-glass](music-search-page-no-glass.md) — 聆搜索页容器用普通半透底不用玻璃，只有贴底播放控制器做通栏直角玻璃底栏
- [fangcun-voice-transcribe-target-session](fangcun-voice-transcribe-target-session.md) — 方寸只在录音时压低播放、转写不压；转写结果发回发起时那条会话，不落当前会话
- [print-handout-layout-and-single-sided](print-handout-layout-and-single-sided.md) — 打印稿去封面目录、各章连续排版；单面打印拆奇偶页两份，偶数页倒序
- [music-share-netease-public-link](music-share-netease-public-link.md) — 聆的歌曲分享用网易云公开链接，不指向自家 App、不自建分享页
- [browser-password-fill-app-owned-vault](browser-password-fill-app-owned-vault.md) — 方寸浏览器登录填充自己做：App 密钥库注入 cookie 并填口令，不走系统自
- [dev-docs-folded-into-skill-and-components](dev-docs-folded-into-skill-and-components.md) — 不再有独立开发文档
- [dsh-integration-surface-vs-opencode](dsh-integration-surface-vs-opencode.md) — DSH 对外三条口子（Python SDK stdio JSON-RPC、Cordis 插件、a…
- [feedback-abr-manual-decoupled-from-source](feedback-abr-manual-decoupled-from-source.md) — ABR 算法说明书只讲算法本身，不提来源软件与版本号，与旧材料脱钩
- [feedback-memory-auto-forget-direct-retire](feedback-memory-auto-forget-direct-retire.md) — 记忆删除直接走 retire，不设待删除/防误删层；自动遗忘两级转归档与到期删
- [feedback-eclipse-abr-report-nn-annotation](feedback-eclipse-abr-report-nn-annotation.md) — Eclipse ABR 报告只在建议用神经网络的环节标注可替代，其余章节不出现神
- [reimb-doc-format](reimb-doc-format.md) — 报销用途说明的固定版式与生成脚本位置，用户要求以后报销统一照这个格式

## 已退役（已删，勿重建）

- dev-docs-single-module（已删，勿重建）：规范类 md 与 App 文档板块一起退役，做法写进 dev-docs 技能
- diagram-base-deprecated（已删，勿重建）：架构图曾做图表底座（插件页+图库接口+渲染工具），用户嫌麻烦弃用，改直接出图、App 预览
- doc-content-manifest-deleted（已删，勿重建）：接口内容清单与功能模块完全重复，已弃用删除；查接口改走 /help 逐级下钻
- drama-app-self-dev-abandoned（已删，勿重建）：自研短剧 App「果子」已整工程删除；红果接口与自实现签名随时被服务端换代封掉，不自研播放链路
- memory-dream-view-removed（已删，勿重建）：梦境只在后台执行，App 里的梦境查看入口已删干净，不再加回
- install-all-connected-devices（已删，勿重建）：已并入 android-build-auto-install-after-change：装机仍装全部已连接设备
- guard-rules-belong-to-backend（已删，勿重建）：规则归守护的内容已并入 use-existing-system-before-new-structures
- memory-cross-machine-ingest（已删，勿重建）：跨机记忆只走 /v1/memory/ingest：专用 token、只写不删，其余 /v1/* 仍限回环
- dev-api-tunnel-access-default-deny（已删，勿重建）：中枢每条接口的隧道开关默认全关，只给 App 自己会用的接口放行；只给 AI/脚本用的接口不暴露公网
