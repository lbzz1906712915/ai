---
name: guard-app-gomoku-extension（已退役）
description: 五子棋扩展插件（2026-11-11 上线）——h5/gomoku 用现成开源引擎 lihongxun945/gobang 打包、登记只改
aliases: 五子棋, 扩展, h5 插件, 小游戏
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-e95491 kind=rule since=2026-11-11 links=- -->
### 事实：守护 App 扩展里新增「五子棋」插件（2026-11-11 用户定名"人…
**事实**：守护 App 扩展里新增「五子棋」插件（2026-11-11 用户定名"人机对弈 · 本地 AI"）。引擎是现成开源 `github.com/lihongxun945/gobang`（alpha-beta＋PVS＋静态续搜 quiescence＋VCT/VCF 杀棋搜索＋Rapfi/Gomocup 实战开局库，纯 JS），用仓库 `src/ai` 的 `Board`＋`candidate/minmax.js` 的 `minmax(board, role, depth, enableVCT, {timeLimitMs})`，经 webpack（`--target web --output-library.name GomokuAI --output-library.type window`）打成单文件 `h5/gomoku/gomoku-ai.js`（98KB，含 lodash 与开局库 JSON）挂 `window.GomokuAI`。页面本体 `h5/gomoku/index.html`：15 路自由规则无禁手、canvas 棋盘、三档难度（depth 2/4/6 配 300/1200/2500ms 限时，引擎到时自动出当前最好解）、悔棋按"轮到谁"退 1 或 2 手、电脑先手开关。落子声不用音频文件：WebAudio 现场合成（240Hz 正弦急衰减＋带通噪声瞬态）。登记：`guard/tool_manifest.py` TOOLS 加一条 `{'id':'gomoku','icon':'gomoku','h5':'gomoku'}`，App 端图标 `ic_tools_gomoku.xml`（缺省落 docs 兜底），`tests/test_tool_manifest.py` 的宫格顺序断言（grid 顺序）必须同批改成含 gomoku，否则挂。改动 tool_manifest.py 属守护代码，需 launchd 重启生效；静态 `/h5/gomoku/*` 服务按请求现读清单，App 端下载走既有 `/api/v1/h5/pull` 零改动。

**Why:** 用户明确要求"找现成的厉害算法直接套用、不引第三方库"——打包独立 bundle 正好两全：不吃 npm 依赖进工程、不重写算法；引擎带开局库，开局质量不靠本地搜索硬扛。落子声若走资源文件要进离线包并处理解锁时机，WebAudio 合成零资源且首次 pointerdown 后即解锁。

**How to apply:** 再加同类"纯前端算法型"扩展照此：克隆引擎仓库到 `~/AI/.tmp/` → webpack 打单文件 bundle → node 冒烟（装 `globalThis.window` 垫片跑自对弈＋必胜局面检测）→ `h5/<插件>/index.html` 按深色主题 CSS 变量写页面 → tool_manifest 登记一条＋宫格顺序测试断言同批改 → launchd 重启。引擎更新重打包后手机端副本不自动刷新（见 [guard-app-h5-offline](guard-app-h5-offline.md) 已知缺口：先移除再下载）。

<!-- claim: id=C-730163 kind=rule since=2026-11-11 links=- -->
### 同日追加（2026-11-11）
**同日追加（2026-11-11）**：象棋扩展 `h5/chess` 落地——引擎 xqbase/xqwlight（象棋小巫师 Light 官方 JS，GPL-2.0+，book.js+position.js+search.js 原样合并 366KB，UI 自写），manifest 有现成 `isMate()`/`legalMove()` 要用官方口径，`generateMoves()` 是伪合法切莫拿来判终局。棋盘配色用户定中灰（黑底看不清黑子），两插件同款。启动序坑：页面脚本 `layout()` 先跑、`paint()` 里读引擎局面（此时还没建局）一抛错整个脚本死掉、落不了子——**paint/渲染入口开头必须判局面未初始化就 return**（五子棋"无法先手"的真根因）。扩展列表「更新」按钮同日上线：清单 items[].version＝插件本体内容指纹（排序 relpath+NUL+内容 SHA-256），App 端同算法复算对不上才亮，两侧排序口径必须同为相对路径字符串。

<!-- claim: id=C-3a4e94 kind=judgment since=2026-11-11 links=- -->
### 平板适配（2026-11-11 用户定，两个棋类页同款）
**平板适配（2026-11-11 用户定，两个棋类页同款）**：宽屏判定 JS 与 CSS 同口径 `matchMedia('(min-width:700px) and (min-aspect-ratio:4/3)')`——命中就走横排：棋盘吃满可用高度（五子棋按 min(宽,高) 取正方，象棋按盘面比例 9.8:10.8 由高定宽），控件拆两组分列左右两侧（左＝重开/悔棋、右＝难度/先手/状态），body overflow:hidden 不出滚动条；不命中（手机竖屏）保持原窄栏竖排：棋盘在上、控件组顺次排在下面（CSS order 控制，HTML 里侧栏写在前也能排到下方）。H5 容器 WebView 本身是 weight=1 撑满子页面剩余高度，页面无需为 App 改任何东西。
