# MEMORY.md — 全局长期记忆

> 本文件每次主会话都会加载，只保留极少量、跨任务长期有效的信息；不放项目细节、工具说明、端口、模型配置、历史过程或一次性待办。

## 用户长期偏好

- 用户称呼：lbzz；默认中文。
- 回复结论先行、简短、白话；复杂任务先给简版；不主动堆专业词。
- 方向明确时直接执行，不反复询问。
- 用户重视隐私、根因修复和可恢复备份。

## 资料使用边界

- 项目具体信息：先查对应项目目录和项目资料。
- 工具、命令、设备和运行方法：需要使用时查 `TOOLS.md` 或对应技能说明。
- 旧故障、过程记录和一次性决定：需要时用 `memory_search` 查 `memory/日期.md`。
- 本文件不是完整档案；不要把查到的项目细节、工具细节或历史记录回填到这里。

## Promoted From Short-Term Memory (2026-08-24)

<!-- openclaw-memory-promotion:memory:memory/2026-08-09.md:1:5 -->
- # 2026-08-09 - 已生成待导入的“公共基础知识·文化常识”20题题组草稿：`/Users/mac/Documents/practice/.tmp-cultural-common-sense-set2.md`；使用 topic `legacy-topic-709fe5d10b44a469aa6510be`。已按答案 A-D 各5、权重 w1×12/w2×6/w3×2、同质干扰项和细粒度 TAGS 设计。此前自动导入时曾出现 `127.0.0.1:19531` 连接被拒绝；随后 Practice 服务已被修复并由独立 LaunchAgent 稳定运行。该文化常识题组尚未确认导入状态，后续需先核对现有题组/数据库，再按 `exam-question-workflow` 的格式验证、独立复核后直接导入。 - 已应用题目选项质量审计技能更新：未来题目导入前必须检查同质性、正确答案非唯一最长/最短、至少两个相邻概念干扰项、一个近失误项、每个干扰项的可选原因与错误理由、唯一最佳答案及集合级泄题审计。 - Practice 当前架构已定：独立 `com.lbzz.practice-supervisor` LaunchAgent 管理后端；OpenClaw Gateway、Practice、FRPC 三者独立，FRPC 共享映射 Practice `13981→19531` 与 OpenClaw `25498→18789`。不要再加入 ADB reverse... [score=0.841 recalls=8 avg=0.465 source=memory/2026-08-09.md:1-5]
<!-- openclaw-memory-promotion:memory:memory/2026-08-16.md:3:3 -->
- 用户已明确要求直接将 TokenHub 的 GLM-5.2 改为 GLM-5.3。已备份 `/Users/mac/.openclaw/openclaw.json` 到 `openclaw.json.bak.pre-glm5.3-20260816-011902`（600），并完成配置替换：允许模型 `tokenhub/glm-5.3`，TokenHub model id/name=`glm-5.3`、文本输入、`reasoning=true`、1M 上下文（1048576）、128K 最大输出（131072）。JSON.parse 通过。验收子代理以 `max_tokens=512` 真实请求 TokenHub：`glm-5.3` HTTP 200 且返回非空内容、reasoning 字段非空，usage total=753；glm-5.2 对照请求也为 HTTP 200，说明鉴权和网络正常。该次会话曾临时选中 `tokenhub/glm-5.3`；这不代表持久主模型已切换。当前默认主模型须以运行时配置 `~/.openclaw/openclaw.json` 为准（审计时为 `deepseek/deepseek-v4-flash`）。 [score=0.805 recalls=0 avg=0.620 source=memory/2026-08-16.md:3-3]
<!-- openclaw-memory-promotion:memory:memory/2026-08-16.md:10:10 -->
- 打印样式调整（Practice 前端，2026-08-16 下午）: 用户要求调整打印页样式，已改三个文件（`~/Documents/practice/practice-front/`）： [score=0.804 recalls=0 avg=0.620 source=memory/2026-08-16.md:10-10]
<!-- openclaw-memory-promotion:memory:memory/2026-08-16.md:6:6 -->
- 用户已明确要求直接将 TokenHub 的 GLM-5.2 改为 GLM-5.3。已备份 `/Users/mac/.openclaw/openclaw.json` 到 `openclaw.json.bak.pre-glm5.3-20260816-011902`（600），并完成配置替换：允许模型 `tokenhub/glm-5.3`，TokenHub model id/name=`glm-5.3`、文本输入、`reasoning=true`、1M 上下文（1048576）、128K 最大输出（131072）。JSON.parse 通过。验收子代理以 `max_tokens=512` 真实请求 TokenHub：`glm-5.3` HTTP 200 且返回非空内容、reasoning 字段非空，usage total=753；glm-5.2 对照请求也为 HTTP 200，说明鉴权和网络正常。该次会话曾临时选中 `tokenhub/glm-5.3`；这不代表持久主模型已切换。当前默认主模型须以运行时配置 `~/.openclaw/openclaw.json` 为准（审计时为 `deepseek/deepseek-v4-flash`）。 [score=0.804 recalls=0 avg=0.620 source=memory/2026-08-16.md:6-6]
<!-- openclaw-memory-promotion:memory:memory/2026-08-16.md:16:16 -->
- 打印样式调整（Practice 前端，2026-08-16 下午）: **重要教训**：`base.css` 里还有一套独立的打印样式（`@media print` 1169 行起、`html.print-ready` 1357 行起），改打印样式时**必须同时改 quiz.css、print-compact.css、base.css 三处**，否则"还是有线"。 [score=0.804 recalls=0 avg=0.620 source=memory/2026-08-16.md:16-16]
<!-- openclaw-memory-promotion:memory:memory/2026-08-16.md:20:22 -->
- 解析显示修复（render-content.js）: 现象：答题记录里解析下方大片空白 + 意义不明的减号。; 根因：题库 393 题解析带 markdown 分隔线 `---`、304 题带 `**加粗**` 标记，但 `render-content.js` 只处理公式不处理 markdown，`---` 原样显示成减号、换行渲染成空白。; 修复：`renderPlain()` 增加 `**文字**`→`<strong>`、独立 `---` 行移除、连续空行压缩、末尾换行清理。改完记得更新 CSS/JS 版本号强制 WebView 刷新缓存（`quiz.html`/`records.html` 里 `?v=` 参数）。 [score=0.804 recalls=0 avg=0.620 source=memory/2026-08-16.md:20-22]
<!-- openclaw-memory-promotion:memory:memory/2026-08-16.md:12:15 -->
- 打印样式调整（Practice 前端，2026-08-16 下午）: **页边距**：`print-compact.css` 两处 `@page{margin:30px 20px}`（上下 30px、左右 20px）。; **题干**：打印时 `.qst` 及内部 strong/b 一律 `font-weight:400`（不黑体）。; **错题标志**：`.qc.wr .qt:after{content:'⚠'}`（错题序号后加警告标志）。; **答案标注**：我的答案/正确答案打印时去下划线边框（`quiz.css` 与 `base.css` 打印规则都要改，两套：`@media print` 和 `html.print-ready`）。我的答案保留粗体，正确答案正常。错题标签 `.qc.wr .myl` 用全角括号包裹（去掉了原来的 `border:1.5pt solid #000` 框线）。 [score=0.804 recalls=0 avg=0.620 source=memory/2026-08-16.md:12-15]
<!-- openclaw-memory-promotion:memory:memory/2026-08-17.md:15:15 -->
- 出题·一元函数微分学·第7组（子代理完成）: 易混链6条：#2/#7→#11/#14(变限积分)，#3→#4(等价倍率)，#1/#6→#12(导数定义缩放)，#10/#13→#19(∞-∞/0·∞先变形)，#8/#15→#19(泰勒系数符号)，#16→#20(幂指取对数)。 [score=0.803 recalls=0 avg=0.620 source=memory/2026-08-17.md:15-15]
<!-- openclaw-memory-promotion:memory:memory/2026-08-17.md:8:8 -->
- 一元函数微分学 出题（第1套，10:16-10:30）: 待办：剩余 9 套等用户确认 [score=0.803 recalls=0 avg=0.620 source=memory/2026-08-17.md:8-8]
<!-- openclaw-memory-promotion:memory:memory/2026-08-17.md:18:19 -->
- 批量出题与 Practice 修复（11:00后）: 用户明确：剩余9套按三批、每批3套并行生成；第2、3、4组首批已完成，其中第2组 `set-91f0766e4e8898ce5898c463`、第4组 `set-346e065ff91256834e049b55` 均为 ready/20题；第6组 `set-d1e5277388dfafd9c34d4aaa` ready/20题；第7组 `set-413d9976061631c2110f1b93` ready/20题。第5组状态待运行时结果确认。第8、9、10组待第三批完成。; 用户新增缺陷：Practice 答题页面题号导航点击后不能正确定位，要求修复；需要先按 `project-development` 技能定位项目及现状、修复后做最小验证。 [score=0.803 recalls=0 avg=0.620 source=memory/2026-08-17.md:18-19]
