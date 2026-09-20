---
name: practice-print-entry-archived-only
description: Practice 打印入口只给已归档记录套题，纸面必须复用记录页那套共享版式，不许另起版式或改共享件
type: feedback
scope: repo
created: 2026-09-20
updated: 2026-09-20
---

**Fact:** 用户 2026-09-20 就答题页顶栏工具定口径：「打印按钮在 未作答交卷的套题里不展示，在已形成记录归档的套题里要显示 现在搞反了 打印页要使用之前的打印页 不能轻易去修改」。落法：打印键放在顶栏工具胶囊末位，HTML 里默认 `is-hidden`，只在 `QuizState.isHistoryMode` 为真时 `classList.toggle('is-hidden', !isHistoryMode)`（与隐藏交卷/暂停/计时器同一分支）；点击走 `printRecordPaper()`，用 `PracticeRender.paperQuestionHtml` 拼 `.print-paper`，交给 `PracticeShell.printPage(title,prepare,cleanup)`，打完自动恢复主题。

**Why:** 答题中途打印没有意义（还没作答的记录不该出纸），归档后打印才是回查手段；而纸面版式在记录页已经验收过（只印题面和作答，不印解析与界面），答题页自己那套"把 `.qz-*` 整卷铺开"的旧版式与之并存会让同一页出现两种纸面。答题页旧的 `preparePrintLayout`/`beforeprint` 展开逻辑保留给系统菜单打印，页内入口一律走共享纸面。

**再补刀（同日，Round 13）:** 用户口径升级为三条：「菜单里的答题记录页点打印」「答题页记录（回顾）页的打印要用外面那套打印布局」「打印页面始终只能有一个」「底部加载容器还在」。真相：纸上唯一漏出的屏上元素是 `#ptrIndicator.ptr-indicator`（`position:fixed;left:0;right:0;top:0;display:flex;justify-content:center` + 转圈），base.css 只在 `body.quiz-page` 关过它，记录页没关 → 打印时被摆到页边中间，看着像"底部加载容器"。落法：`public/js/shell.js` 新增 `PracticeShell.printPaper(title, html)`——**全站唯一挂纸面的地方**（先 sweep 再挂一张、加 `printing-paper`、切浅色、`ensureKatex` 后 `printPage`、收尾还原），带 `paperBusy` 重入锁（上一份没收尾时重复点按返回 false，绝不出第二张；不加锁会出现外层存 dark、内层存 light 导致收尾后主题停在 light）；`pages/quiz.js` 的 `printRecordPaper()` 与 `pages/records.js` 的 `printRecord()` 都只拼 html 后调它，两处不再有各自的 prepare/cleanup。隔离规则搬到 `print-compact.css` 末尾（该文件全站最后加载，同权重后写者胜）：`html.printing-paper` 关 `#mainLayout/.ly/.ns ~ .ly/.list-pane/.detail-pane/#recFoot/.qz-*/.overlay/.dlg/.toast/.img-lightbox/.function-plot-modal/.draft-overlay/.sk-bone/.spinner/.spin`，并给 `html.print-ready`+`@media print` 各补一条 `.ptr-indicator{display:none}`。print-compact.css 本轮 +40/-0 纯新增，`.print-paper` 版式与 render-content.js 一行未改。自检工装新增 `.tmp/records-print-check.swift records --w=794|412`（mock `/records?` 列表 + `/records/:id`，r1-r5；口径：`纸面外仍可见叶子=0`、`纸面数=1`、连点两次仍 1、收尾主题回 dark）。

**收口（同日，Round 15）:** 用户最终口径：「在答题页的打印按钮 还是使用的另外一个打印样式 已经改了很多次了…如果实在改不了 就将这个功能删掉 只保留外部的打印」→ **直接删掉作答页的打印入口**，不再第五轮对齐两套入口。落法：`pages/quiz.html` 移除 `#printBtn`，`pages/quiz.js` 移除 `$printBtn` 声明/取值、回顾态 `is-hidden` 切换、`#printBtn` 点击委托、`printRecordPaper()`；顶栏工具胶囊只剩 草稿/函数图/复制。保留 `beforeprint → PracticeShell.paperMount(paperHtml)` 兜底（系统或原生直接打印答题页时仍挂同一张共享纸面，屏上那层被 `printing-paper` 关掉，绝不出第二种样式），`printPaperModel/paperHtml` 只为这个兜底存在。唯一用户可见的打印入口＝「答题记录」页的打印键 → `PracticeShell.printPaper`。自检工装随之改口径：`h11-打印键已删除` 断言 `打印键=无 可见键=copyBarBtn`；h12/h15/h19/h25 与 `probeT1.js` 的按钮点击改成 `window.dispatchEvent(new Event('beforeprint'))`（此路不调 `window.print`，`print调用=0` 属预期）。实测：答题页回顾 794/412 屏上题卡始终 1、纸面 20 块、`katex=25 纸上仍有$原文=false`、`纸面外仍可见节点=0`、收尾主题回 dark；记录页 794 仍 `纸面数=1 纸面外仍可见叶子=0`。`#printer` 图标留在 `load-icons.js` 共享注册表未删（其他页可能引用）。

**再补刀（同日，Round 14）:**
 用户仍看到两个打印页，且「打印页里公式没有成功渲染出来」。两条根因：① 作答页 `pages/quiz.js` 还留着第二套打印层 `preparePrintLayout/cleanupPrintLayout/printQuiz/window.printQuiz/renderAllCards` + `beforeprint/afterprint` 监听——浏览器/WebView 在真正出纸时会补发 `beforeprint`，于是纸面之外又把整卷 20 题铺进 `.ly`，一次打印出两套页；现在整套删掉，`beforeprint` 只留一个"补挂同一张纸"的钩子（`PracticeShell.paperMount(paperHtml)`，已有纸就返回 false），系统菜单打印、原生桥 `prepareNativePrintLayout`、页内按钮三条路都出同一张纸。② 公式必须**现拼**：`render-content.js` 的 `renderContent` 在拼 HTML 那一刻就调 `katex.renderToString`，`window.katex` 没到位时退化成 `$...$` 原文；Round 13 把 html 改成调用方先拼好再传进 `printPaper`，等于永远在库就绪前拼 → 纸上全是原文。改法是 `printPaper(title, build)` / `paperMount(build)` 收函数，由 shell 在 `ensureKatex().then()` 之后挂纸时调用；`paperMount` 里若 `!window.katex` 再补一次异步重建。`quiz.css` 的 `@media print` 与 `html.print-ready` 两组"整卷铺开"规则（`.ly/.mn/.quiz-area{display:block!important;overflow:visible;position:static}`）一并删除，黑白覆盖与 `.qc/.opt` 字号规则保留（纸面共用）。自检 mock 题干加了 LaTeX，探针新增断言：`屏上纸面数=1`、`纸面公式 katex=25 纸上仍有$原文=false`、`展开卡片=1`（证明作答页不再自己铺开）。

**补刀（同日）:**
 用户报「打印页第一页下边缘中间有加载状态」。根因：走纸面时屏幕层只关掉了顶栏/草稿条/底部条/记录抽屉，`.ly` 里的当前题卡与屏上任何加载态（骨架 `.sk-bone`、`.spinner`）仍跟着上纸，纸面被顶到题卡之后。修法是给纸面打印加一个隔离类 `html.printing-paper`（prepare 时加、cleanup 时摘），在 `quiz.css` 里用 `html.printing-paper #mainLayout,.ly,.qz-bar,.qz-sub,.qz-dock,.qz-panel,.qz-scrim,.mobile-nav,.overlay,.dlg,.toast,.img-lightbox,.function-plot-modal,.draft-overlay,.sk-bone,.spinner,.spin{display:none!important}` 一次关掉——`#mainLayout` 必须带 id 选择器，否则被 `print-compact.css` 里 `html.print-ready .ns.cl ~ .ly{display:block!important}`(0,4,1) 顶回去。自检口径：`纸面外仍可见节点=0`、`.print-paper` rect 从 y=0 开始、纸面内 `.sk-bone/.spinner` 计数 0、afterprint 后 `#qContainer .qc` 回到 1 且 `.ly` 回到 block。

**How to apply:** 新增打印入口（未来其它页面同理）时不做第二套纸面 DOM、不改 `print-compact.css`、`PracticeRender.paperQuestionHtml`、`PracticeShell.printPage`；若页内对象字段是短名（`q/oa/ok/my`），写一个 `printPaperModel()` 一次换算成接口原字段再喂给共享件。自检口径：点打印后 `html.print-ready` 存在、`.print-paper` 卡数等于整卷题数、状态标记数等于题数、主题切 light，`afterprint` 后 `print-ready` 清除、纸面移除、主题还原。
