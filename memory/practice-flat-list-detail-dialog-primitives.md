---
name: practice-flat-list-detail-dialog-primitives
description: Practice 前端共享件：.list-flat 平铺列表、PracticeShell.infoBox 详情弹窗、PracticeShell.ico 图标按钮、窄栏一行一动作与手机壳页头「工具」入口的约定
type: project
scope: repo
created: 2026-09-13
updated: 2026-09-14
---

Practice `practice-front/` 两个共享件（都在 `public/`，全站加载，新页面直接用，不要再各写一套）：

1. `public/js/shell.js` → `PracticeShell.infoBox({title, html, foot, onClose})`：单例详情弹窗（`.dlg.dlg-info`），返回 `{update(title,html,foot), close()}`。遮罩点击 / `×` / Esc 关闭，关闭时回调 `onClose` 并摘掉 `body.dlg-open`（`overflow:hidden` 锁滚动）。同一时刻只开一个，重复调用只换内容。
2. `public/css/redesign.css` → `.list-flat`（挂在列表容器上）：行圆角归零、`.swipe-card` 去 border/padding/min-height，分隔线由 `.list-flat .swipe + .swipe .swipe-card{border-top}` 提供，`.task` 自带 border-bottom 要显式关掉；hover 变底色仅在 `@media (hover:hover)` 里。详情正文排版类：`.info-box`（宽 560，`max-height:min(78vh,640px)`，标题与底部固定、`.info-bd` 自己滚）、`.info-sec`+`h5`、`.info-dl`（dt 标签 / dd 值）、`.info-tb`（数字表，`tabular-nums`）、`.info-log`（`div.warn/.error` 着色）、`.info-list`+`.info-sub`、`.info-sum`。

调用方约定（见 `pages/generation.js`）：整行 `.swipe-card` 带 `tabindex/role=button`，点击/回车打开弹窗；行内 `<a>`、`<button>`、左滑 `.act` 一律先 `closest('a,button,.act')` 早退，且要跳过 `justDrag` 与 `open` 状态（左滑刚结束/展开时的那一次 click 是手势副产物，不能开弹窗）——长按菜单同理靠 `justDrag` 屏蔽。弹窗底部按钮和列表行内按钮共用 `.act-cancel/.act-retry` + `data-task="<id>"`，置灰要按 `data-task` 全局选（`markBtn`），否则只锁一处。轮询重绘列表后调 `refreshDetail()` 更新弹窗，并先记下、后回写 `.info-bd.scrollTop`，否则每轮跳回顶部。

**上下层（2026-09-13 踩过的坑）**：`.swipe` 结构是「删除动作层在底、`.swipe-card` 在上（z-index:1）」，静止态全靠卡片的不透明底色把红层盖住。扁平化时只许去掉圆角、描边和内边距，**必须保留 `background:var(--surface)`**；把 `.list-flat .swipe` 和 `.swipe-card` 一起改成 `background:none` 会让「删除」红层静止就透出来。验证不能只看样式属性，必须重新截图再跑红像素扫描（`redscan.py` 传新图，用旧图会误判 PASS），并实测一次拖拽确认 `translateX(-84px)` 后红带出现。

**图标（2026-09-14 补）**：第三个共享件是 `PracticeShell.ico(name)` ⇒ 一行产出 `<svg aria-hidden="true"><use href="#name"/></svg>`，符号全部来自 `public/js/load-icons.js` 注入的精灵（新语义只在那里补 `symbol`，描边风格照抄：`fill=none stroke=currentColor stroke-width=1.8`）。按钮套 `.btn.ico` / `.btn.sm.ico`（宽=高、padding 归零、svg 15/14px），页面不再手写 `<svg>` 也不写一次性尺寸。同一个动作全站只用一张脸：打印 = `printer`（答题页两处原用 `document` 已改）、只看错题 = `funnel`、答题回顾 = `pencil`。按下态复用 `.btn[aria-pressed="true"]` 的底色即可；`stroke-width` 改不动符号内部（`<symbol>` 自带该属性，继承不进去），别指望它做激活态。

**窄栏排布（2026-09-14）**：答题页右栏净宽只有 183px，「计时+暂停」和「交卷+函数图+打印」硬塞一行会把倒计时压到 40px、按钮互相贴边。约定：`.quiz-side-controls` 一行一个动作族——`.tp{flex:1 1 100%}`（计时胶囊独占一行、高 32 与按钮对齐、`.tm` 加 `white-space:nowrap` 防 `MM:MM:MM` 折行），动作行里主按钮 `#submitBtn{flex:1}`、图标按钮固定 32。改完在 1200/900/860/780/761 都量一遍 `scrollWidth-clientWidth=0`；手机端（≤760）右栏隐藏、按钮在题号导航抽屉里，366px 不挤，不用改。

**手机壳（2026-09-14）**：手机端「工具」入口只在学习进度一个页面，且不悬浮——nav.js 里建浮层之前先 `if(page !== 'progress') return;`，所以 mask / `.tool-sheet` / `.hd-tool` 三样在其余页面（仪表盘、题库、练习记录、资料）连 DOM 都不存在；进度页则造一个 `.btn.sm.hd-tool`（双火花图标 + 文字）插进 `.page-hd .hd-right`（页头本来吸顶，右上角就是列表的右上角）。`.fab` 与为它打的 `fab-tuck` 滚动收起补丁一起删除。因为 `PracticeShell.head()` 每次重绘都会换掉整段 innerHTML，挂载函数暴露成 `window.__navToolMount` 由 head() 渲染完调一次，重绘后入口自己回来（只在 nav.js 里插一次不够）。`.hd-tool` 默认 `display:none`，只在 `<600px` 媒体查询里显形（与 `.mobile-nav/.tool-sheet` 同一组），桌面端仍走左栏的 AI 出题。顺带修掉一条老 bug：`.md-page .mn{padding:0}` 时页头还带着 `margin:0 -16px` 的出血外边距，整条页头比屏幕宽 32px（标题贴左边缘、右上角按钮被切出屏幕），手机媒体查询里给主从页补 `.md-page .page-hd{margin-left:0;margin-right:0}`；页头内边距 16 与行内文字 16 对齐，`scrollWidth==394` 无横向溢出。

**侧栏（2026-09-14）**：`public/js/nav.js` 渲染的左栏不放品牌位——用户要求「删掉左上角的 Practice，以及前面的蓝色图标」，`.ns-brand`（文字 + 蓝色渐变方块）整块删除，配套 CSS、`--brand-x` 变量和折叠态选择器里的引用一起清掉，不留死引用；顶距沿用 `.ns` 原有 `padding:var(--s4) var(--s3)`，第一个菜单项落回 16px。可见文案里全站不再出现产品名（`<title>` 的「— practice」保留：那是标签页文字，APP 内看不到）。

约束：这些改动只在静态前端，`practice-back` 不动 ⇒ 不重启服务（重启会杀掉用户正在跑的出题任务）；前端文件 no-cache，刷新即生效。
