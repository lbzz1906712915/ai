---
name: guard-browser-state-sync（已退役）
description: 平板无下拉菜单，下载管理入口改为平铺 GlyphButton（修正上条）
aliases: 浏览器 App, 侧边栏, 站点图标, 抽屉宽度, 无痕标签, 加载条
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-634e1f kind=judgment since=2026-11-17 links=- -->
### 跨设备登录态同步（2026-11-17 用户定：整套删除，不再做）
**跨设备登录态同步（2026-11-17 用户定：整套删除，不再做）**：cookie 与 localStorage 跨设备共用被判定"太不专业"——会干扰正常浏览，还可能让页面元数据失效。端上已删掉全部推送/注入/reload 逻辑与 `click.log` 诊断；服务端删掉 `/api/v1/browser/cookies`、`/api/v1/browser/storage` 的 GET/POST 四条路由、`browser.py` 的实现与 `state/browser-cookies.json`、`state/browser-storage.json` 快照，openapi、/help、api-docs、契约测试一并跟上。**不要再恢复**；要跨设备登录就各自重登。

<!-- claim: id=C-14a162 kind=judgment since=2026-11-13 links=- -->
### 密钥库填充仍然保留
**密钥库填充仍然保留**：密码类条目在页面加载完后由 JS 直接填输入框，绝不 submit；`kind=cookie` 条目只把 cookie 写进 `CookieManager`（下次请求生效），**不再为它 reload 页面**——为补 cookie 把用户刚打开的页面刷掉，正是上面那次故障的来源。异步回来的填表动作落地前先比 `navTicket`，用户已经点走就只跳过、不动旧页面。

<!-- claim: id=C-e623a7 kind=judgment since=2026-11-13 links=- -->
### 功能范围（2026-11-13 定稿，2026-11-17 修订）
**功能范围（2026-11-13 定稿，2026-11-17 修订）**：内置浏览器**支持多标签**（口径见下一段），不再是单页；不做历史（退出即清）、不做电脑模式；下载统一进 Mac 侧临时目录（`~/AI/.tmp/`，下载物用完即弃）；书签走独立接口、书签页只列条目不给文字描述；地址栏只有一个输入框（是网址就直跳，其余内容走 Google 搜索）；页头房子＝退出这次浏览（关掉全部标签、清历史、清表单、载 about:blank）。SSH／设备类密钥与密码同库平级保存、但永不注入网页，密钥功能独立成页。

<!-- claim: id=C-95b437 kind=judgment since=2026-11-17 links=- -->
### 标签页（2026-11-17 用户定：新窗口不许再叠两层网页）
**标签页（2026-11-17 用户定：新窗口不许再叠两层网页）**：抽屉改成标签列表（`TabDrawer`/`TabDrawerRow`：标题一行、地址一行、当前页高亮、右侧 X 关闭），地址栏多一个「标签页」钮（`ic_menu`，只有网页页有）。每个标签是一个真 WebView 加独立 client；`AndroidView` 的 factory 返回一个 `FrameLayout` 宿主，所有 WebView 都住在宿主里，切标签只改 `visibility`——不重挂、不重建，滚动位置和 JS 状态都留着。`window.open`／`target=_blank` 由 `onCreateWindow` 开成新标签并立刻切过去，`Tab.openerId` 记住是谁开的，关掉子页就回那一个；网页自己 `window.close()` 走 `onCloseWindow` 关对应标签。**WebView 的弹窗子页拿不到 `window.opener`**（实测 `window.opener === null`，`document.referrer` 正常），所以别再声称"保住 opener"；靠 opener 回传结果的 OAuth 站点，本 App 里只能走同窗口流程。

<!-- claim: id=C-199706 kind=rule since=2026-11-17 links=- -->
### Compose 里挂 WebView 必须显式 MATCH_PARENT（2026-11-17 黑屏根因）
**Compose 里挂 WebView 必须显式 MATCH_PARENT（2026-11-17 黑屏根因）**：`AndroidView` 默认按 `WRAP_CONTENT` 挂子 View，WebView 首次测量高度为 0，Chromium 就按这个 0 定死布局视口——页面里的 `100vh` 全算成 0，整页高度塌成 0、只剩 body 黑底，看着就是"登录后主页黑屏"。修法：`newWeb()` 里 `layoutParams = ViewGroup.LayoutParams(MATCH_PARENT, MATCH_PARENT)`。实测对照：裸 WebView 728px、Compose 托管 0、补上 LayoutParams 恢复 728。已排除的无关项：`useWideViewPort`、`loadWithOverviewMode`、`textZoom`、UA 伪装、`attachBaseContext` 的 fontScale/uiMode。

<!-- claim: id=C-7899b6 kind=judgment since=2026-11-17 links=- -->
### 网页字号与深浅跟 App 对齐（2026-11-17 用户定）
**网页字号与深浅跟 App 对齐（2026-11-17 用户定）**：`settings.textZoom = WEB_TEXT_ZOOM`（84：网页 CSS 16px ≈ App 正文 13.5sp）；系统档位 × App 倍率走资源层 `Configuration.fontScale`（`attachBaseContext` 里 `BrowserTheme.scaled`）；深浅按 `BrowserTheme.dark` 调 `setAlgorithmicDarkeningAllowed`（API ≥33）/`forceDark`（29–32），并把 night 位写进 `Configuration.uiMode`，让网页 `prefers-color-scheme` 跟 App 一致。JS 反色已删，不要再加回来。

<!-- claim: id=C-956a73 kind=judgment since=2026-11-17 links=- -->
### 浏览器身份分工（2026-11-17 用户定）
**浏览器身份分工（2026-11-17 用户定）**：默认浏览器是独立「浏览器」App（`com.lbzz.browser`，Manifest 里 `VIEW`+`DEFAULT`+`BROWSABLE` 与 `MAIN`+`APP_BROWSER`）。方寸（`com.lbzz.servicemanager`）的链接过滤器只有 `VIEW`+`DEFAULT`+`http/https`，**故意不带 BROWSABLE**，所以不会成为浏览器候选，只在系统「打开方式」里提供「方寸·下载到电脑」（文件落 `~/AI/.tmp/`）。方寸里点任何链接统一走 `openInBrowser()`：点名 `com.lbzz.browser` + `FLAG_ACTIVITY_NEW_TASK`，开成独立任务、可来回切，不挂进方寸任务栈。

<!-- claim: id=C-9bd5aa kind=judgment since=2026-11-17 links=- -->
### WebView 空闲预热（2026-11-17 用户定）
**WebView 空闲预热（2026-11-17 用户定）**：内核与渲染进程都在主线程起，进 App 那一刻就建会把书签首页首帧一起拖慢。现在 `BrowserScreen` 写成「`withFrameNanos` 等首帧提交 → `delay(600)` 让书签卡落地 → `session.warm(context)`」；`warm()` 只在没有任何标签、也没有备用 WebView 时 `newWeb().loadUrl("about:blank")`，已经在看网页就直接返回。回书签首页（`goHome()`）关掉全部标签，留最后一个 WebView 当 `spare` 复用（省掉下一次内核初始化），离开浏览页 `close()` 连 spare 一起 destroy。

<!-- claim: id=C-150ae5 kind=judgment since=2026-11-17 links=- -->
### 刷新不能直接调 `WebView.reload()`（2026-11-17 用户报「搜索中点刷新反而停止加载」）
**刷新不能直接调 `WebView.reload()`（2026-11-17 用户报「搜索中点刷新反而停止加载」）**：`reload()` 重载的是**上一份已提交的文档**，不是正在跑的那次导航。每个标签留一个 `navigating`（`load()` 记目标地址，`onPageFinished` 的真 http 页、主框架 `onReceivedError`、`goHome()` 清掉）；`reload()` 发现它非空就 `loadUrl(navigating)` 重发，为空才 `reload()`。

<!-- claim: id=C-deb637 kind=judgment since=2026-11-17 links=- -->
### 系统返回按网页历史走（2026-11-17 用户报「返回直接跳主页」）
**系统返回按网页历史走（2026-11-17 用户报「返回直接跳主页」）**：页头房子是「退出这次浏览」（`goHome()`），系统返回不能复用它。`BackHandler` 顺序：抽屉 → 设置页 → `canGoBack()` 就 `goBack()` → `tabCount() > 1` 就关当前标签 → 站外入口 `finish()` → 否则 `goHome()`。

<!-- claim: id=C-89e197 kind=judgment since=2026-11-17 links=- -->
### 点击要立刻有加载反馈（2026-11-17 用户定）
**点击要立刻有加载反馈（2026-11-17 用户定）**：等 `onPageStarted` 会让人觉得"点了没反应、半天才跳"。现在手指抬起就亮加载条（`probeTap`：抬起 350ms 内、位移不超过 touchSlop 才算点，滚动/长按不触发），420ms 内没转成真加载就撤；`shouldOverrideUrlLoading` 拦到 http 跳转时 `navTicket++` 并转正为真加载（`beginNavFeedback`，8s 兜底）；`page-start`/`page-finished`/主框架错误都会收尾，不留常亮线。

<!-- claim: id=C-4d6141 kind=rule since=2026-11-17 links=- -->
### 地址栏回填的坑（2026-11-17）
**地址栏回填的坑（2026-11-17）**：`addressFocused` 只在真的点进输入框时为真，且**回书签首页和切标签时必须归零**——页面摘掉时输入框不会再报一次失焦，这一位留成 true 会让下一次 `onAddress` 回填被整段忽略，看起来就是"地址栏卡在旧地址、标签切了也没变"。

**Why:** 当初目标"多设备无感切换"，实测代价是页面被后台同步 reload 拽回上一页、页面元数据失效，用户判定不值得；黑屏那次差点被误判成站点问题，实际是 Compose 挂载尺寸造成的视口塌陷。**How to apply:** 浏览器的状态归各设备自己管，只有书签这类纯结构化数据才跨设备共用；改 WebView 相关代码时先确认它是挂在 Compose `AndroidView` 里还是裸 View，前者必须显式 MATCH_PARENT，且天空是"视口"不是"布局"。以后想加"同步登录态"，先默认答案是不做。

<!-- claim: id=C-babc07 kind=judgment since=2026-11-17 links=- -->
### 2026-11-17 变更
**2026-11-17 变更**：地址栏非网址内容走 Google（`https://www.google.com/search?q=`），实现是 `browser/src/main/java/com/lbzz/browser/ui/BrowserScreen.kt` 的 `browserUrlFor`。诊断期的 `WEB_DEBUG`/`dbg()`/`dump()`/`web-flags.txt` 开关、`VhProbeActivity` 与设备上的 `web-debug.log` 已全部删除，正式包不再写任何调试日志。

<!-- claim: id=C-0da915 kind=judgment since=2026-11-17 links=- -->
### 空白页＝书签首页，且只许有一个首页（2026-11-17 用户定）
**空白页＝书签首页，且只许有一个首页（2026-11-17 用户定）**：新标签不再画任何"底色空白页"（`loadBlank`/`loadDataWithBaseURL` 已删），也不摆一块空 WebView。`url` 与 `pending` 都为空的标签算"空白标签"（`isBlankTab`），会话把它原地代理成书签首页：`newTab()` 只占一个标签位，`parkOnTab(id)` 置 `parked=true`、全部 WebView `GONE`、`publishTabs(inPage=false)`；已经停在首页且当前页就是空白标签时再点「+」直接返回，不生成第二个首页。`selectTab`/`closeTab` 落到空白标签也走同一路径，不翻到网页态。主框架 `onReceivedError` 不再往黑屏上写错误文案（`pageError` 与 `onError` 通道整条删除），改为 `onNotice("打不开：…")` + `park()` 收回首页，地址栏保留用户刚输入的地址可重试。

<!-- claim: id=C-8fe450 kind=rule since=2026-11-17 links=- -->
### 图标只认"这一页自己画的"（2026-11-17 用户报「访问 B 之后 A 的图标被覆盖，再也回不来」）
**图标只认"这一页自己画的"（2026-11-17 用户报「访问 B 之后 A 的图标被覆盖，再也回不来」）**：抓 favicon 是异步的——`evaluateJavascript` 画图后每 600ms 轮询 `window.__fathomIcon`，最多 5 次（约 2.4s）才退到 `站点根/favicon.ico`。旧代码把结果无条件写入 `hostIcons[站点]`，站点校验只放在 `tab.icon` 那一步，于是慢站点的任务在页面切走后回来，会把新页的图画到旧站点名下（`hostIcons[A] = B 的图`），之后 A 的标签与书签永远显示 B 的图标，还存在标签存档里。现在轮询连带问 `[location.href, window.__fathomIcon]`：文档站点与任务站点不一致就整趟作废、一个字节都不写缓存；统一走 `storeIcon()` 落图，写缓存前再核一次 `siteRootOf(tab.url)`；`onReceivedIcon` 额外拒绝"正在跳去别的站"时迟到的图标。标签存档升到 v2（每项带 `v=2`），读档时 v1 的图标一律丢弃（旧代码可能存过跨站的图），地址照常恢复。

<!-- claim: id=C-58a5bf kind=judgment since=2026-11-17 links=- -->
### 标签图标要自带站名（2026-11-17 真机复测）
**标签图标要自带站名（2026-11-17 真机复测）**：`load()` 一进新地址就先把 `tab.url` 改成目标站，`onPageStarted` 里再比 `next` 与 `tab.url` 永远相等，跨站导航清不掉旧图标；`ensureIcon` 又因 `tab.icon != null` 提前返回，新站连抓都不抓——真机表现是从 TokenHub 进 Humble（抓不到图标），抽屉里留着的却是上一站的图。现在 `Tab` 多一个 `iconSite`（`icon` 属于哪一站），`onPageStarted` 比 `siteRootOf(next)` 与 `iconSite` 不等就 `clearTabIcon()`；`ensureIcon`/`waitIcon` 的短路条件改成 `icon != null && iconSite == site`；抽屉快照与标签存档只导出 `iconSite == siteRootOf(url)` 的图，读档恢复时补写 `iconSite`。**抓不到图就显示首字/圆点，不许顶着别的站的图标。**

**Why:** 图标归属不能拿 `tab.url` 当依据，它是「要去的地址」不是「这张图的来路」；两者混用会让换站判定恒假。**How to apply:** 以后给标签加任何随页面变化的附属数据，先确认它有没有自己的归属键，别复用 `tab.url` 做校验。

<!-- claim: id=C-119247 kind=judgment since=2026-11-17 links=- -->
### 站点图标磁盘缓存（2026-11-17 用户要求「标签列表把图标缓存一下」）
**站点图标磁盘缓存（2026-11-17 用户要求「标签列表把图标缓存一下」）**：图标除了会话内存缓存 `hostIcons`，还落一份到 `browser_icons` prefs（`站点 -> base64`，最多 120 站，按 LRU 丢最旧）。查找顺序是内存 → 磁盘 → 才去抓 `/favicon.ico`；抓到统一走 `cacheIcon()`，**无痕页抓到的图不写盘**。重启后书签列表与恢复出来的标签直接出图，不再先闪首字／圆点。

<!-- claim: id=C-efdbdf kind=rule since=2026-11-17 links=- -->
### 侧边栏宽度只有两档，所有 App 必须走组件库（2026-11-17 用户定）
**侧边栏宽度只有两档，所有 App 必须走组件库（2026-11-17 用户定）**：`FathomDrawerWidth.of(屏宽)`——手机 280dp、平板 400dp，按 `FathomBreakpoint.tablet` 分档，极窄屏才按屏宽收紧。已落地：方寸 `GuardApp`、浏览器标签抽屉、组件库文档（`DevDocsApp`、`DocsScreen`、`MdDocScreen` 的目录侧栏，原来写的是「屏宽×0.62 封顶 280dp」，2026-11-17 改掉）。音乐 App 没有侧边栏（设置是底部玻璃卡），练习也没有。**Why:** 按比例算窄屏只够半句标题、平板越算越胖。**How to apply:** 新增侧边栏一律 `width = FathomDrawerWidth.of(LocalConfiguration.current.screenWidthDp.dp)`，不要写字面量或比例。

<!-- claim: id=C-2cf021 kind=judgment since=2026-11-17 links=- -->
### 方寸侧边栏固定 200dp（2026-11-17 用户指定）
**方寸侧边栏固定 200dp（2026-11-17 用户指定）**：只改方寸 App，`GuardApp` 里 `SessionDrawer(width = 200.dp)`，手机/平板同宽；组件库 `FathomDrawerWidth` 的 280/400 两档不动，浏览器与组件库文档照旧。**Why:** 方寸抽屉只有「会话标题 + 时间」两行，200dp 够用且不挡聊天页。**How to apply:** 再调宽度先问清是「单个 App」还是「组件库口径」；方寸在用户改口前就是 200dp。

<!-- claim: id=C-833230 kind=judgment since=2026-11-17 links=- -->
### 平板档改 450dp（2026-11-17 用户指定，替代 400dp）
**平板档改 450dp（2026-11-17 用户指定，替代 400dp）**：`FathomDrawerWidth.tablet = 450.dp`；手机档 280dp、方寸专属 200dp 不变。浏览器与组件库文档（含 `component_doc.py` 说明）已按 450 同步并重新装机。

<!-- claim: id=C-142019 kind=judgment since=2026-11-17 links=- -->
### 侧边栏宽度现行口径（2026-11-17 用户定，覆盖上面 280/400 的记录）
**侧边栏宽度现行口径（2026-11-17 用户定，覆盖上面 280/400 的记录）**：`FathomDrawerWidth` 只剩一个值 `width = 200.dp`，手机与平板同宽；`of(屏宽)` 保留，只做极窄屏兜底（`屏宽-40dp`、下限 160dp）。方寸、浏览器、组件库文档（含右侧目录）全部 `FathomDrawerWidth.of(...)`，没人再写字面量。**Why:** 抽屉内容只有图标＋一行标题＋关闭，200dp 够用，平板档没必要更宽。**How to apply:** 新增侧边栏照抄 `width = FathomDrawerWidth.of(屏宽)`；要换宽度改组件库那一行，别在各 App 里写死。

<!-- claim: id=C-547a90 kind=judgment since=2026-11-17 links=- -->
### 抽屉宽度改回按档（2026-11-17 用户定，覆盖本文件上面所有 200dp 统一、280/400 两档的记录）
**抽屉宽度改回按档（2026-11-17 用户定，覆盖本文件上面所有 200dp 统一、280/400 两档的记录）**：`FathomDrawerWidth.of(屏宽)`——手机 160dp、平板 200dp，按 `FathomBreakpoint.tablet`（600dp）分档，极窄屏才按屏宽收紧（`屏宽-40dp`，下限 140dp）。已落地：方寸 `GuardApp`（手机抽屉与平板常驻栏）、浏览器标签抽屉、组件库文档三个页（`DevDocsApp`、`DocsScreen`、`MdDocScreen`）。**Why:** 手机 200dp 占去 393dp 的一半，正文太窄；平板 200dp 够用，不必跟着变宽。**How to apply:** 新增侧边栏照抄 `width = FathomDrawerWidth.of(屏宽)`，不要写字面量、不要再按屏宽比例算。

<!-- claim: id=C-d87fad kind=judgment since=2026-11-17 links=- -->
### 无痕标签只活在内存里（2026-11-17 用户定）
**无痕标签只活在内存里（2026-11-17 用户定）**：普通标签始终不主动删除——回首页、按返回键都只把网页收起来（`parked`），地址与图标存档，重开 App 恢复成"待载入"列表；无痕模式是另一套独立标签，只在内存、不写盘，关掉 App 随进程销毁，关闭开关即结束这次无痕会话。无痕标签不进密码库自动填充、不弹保存密码。**Why:** 用户拿成熟浏览器的做法对照——"退出时执行删除"根本来不及，软件是随时被系统杀掉的，只能靠不落盘。**How to apply:** 别再给普通标签加"退出/回首页即清空"的逻辑，也别让无痕标签进任何持久化（`browser_icons` 磁盘缓存、标签存档、prefs）。

<!-- claim: id=C-7a5df2 kind=judgment since=2026-11-17 links=- -->
### 加载反馈要画在 WebView 之上（2026-11-17 用户报「点刷新没进度条」）
**加载反馈要画在 WebView 之上（2026-11-17 用户报「点刷新没进度条」）**：WebView 是真子 View，会整块盖住 Compose 内容，进度条摆在页面区里等于看不见，要单独占一条放在页面区上方。点击/刷新立刻亮线（不等 `onPageStarted`），命中缓存一帧就结束时给最短 600ms 保底；不要再用"正在打开…"这类文字提示，状态只靠这条线。**How to apply:** 以后任何叠在 WebView 上的浮层（提示、遮罩、错误条）都要确认在 WebView 之上，不然会被盖掉。

<!-- claim: id=C-4e8445 kind=judgment since=2026-11-18 links=- -->
### 加载条不占位（2026-11-18 用户要求，覆盖上文「单独占一条放在页面区上方」）
**加载条不占位（2026-11-18 用户要求，覆盖上文「单独占一条放在页面区上方」）**：`BrowserScreen.kt` 里进度条从 Column 的一行改为与 `AddressStrip` 同 Box、`align(BottomCenter)` 的 3dp 悬浮细线，`trackColor = Color.Transparent`，加载开始/结束不再把页面区顶一下。WebView 是真子 View、会盖住伸进页面区的那部分，所以只能贴在地址栏自身区域内，别试图覆盖到网页上。

**Why:** 用户明确要「不要占位、悬浮在地址栏下方」。**How to apply:** 以后改加载反馈仍用这条悬浮线，别再加回占位行。

<!-- claim: id=C-4419e2 kind=judgment since=2026-11-19 links=- -->
### 地址条下拉菜单「全屏」（2026-11-19 用户定）
**地址条下拉菜单「全屏」（2026-11-19 用户定）**：手机档地址条最右下拉（书签/刷新那个）多一颗全屏钮（`ic_fullscreen`，Lucide maximize）。点下去同时做两件事：藏掉地址条整行、并用 `WindowCompat` 隐藏状态栏与导航栏（下滑可临时唤出）；退出走返回键或网页右上角那颗半透明浮钮（`ic_fullscreen_exit`）。进全屏时先收侧栏，手机上抽屉把手也一并隐藏；离开网页（`backToBookmarks`）或页面销毁时恢复系统栏。平板档没有下拉菜单，本轮未加平铺按钮。

<!-- claim: id=C-cae9a9 kind=judgment since=2026-11-19 links=- -->
### 地址栏全选只做第一次（2026-11-19 用户定）
**地址栏全选只做第一次（2026-11-19 用户定）**：第一次点进输入框时全选；已经聚焦后再点不再拦点击，交给输入框按系统行为取消全选、把光标落到点中的位置。

**Why:** 外层点击处理原来每次点击都重新全选，还吞掉输入框自己的光标定位，表现是「点哪儿都选不中」。

**How to apply:** 只在未聚焦时补一次聚焦/全选，其余点击交给输入框；别再给地址栏加整段点击拦截。

<!-- claim: id=C-dl0001 kind=judgment since=2026-11-20 links=- -->
### 浏览器「下载管理」页（2026-11-20 用户定）
**浏览器「下载管理」页（2026-11-20 用户定）**：入口只放在地址条手机档下拉菜单（`FathomPopupActions`）里的一颗下载钮（`ic_download`，Lucide download），排在「全屏」之前；点进来是独立盖层页 `DownloadsPage`（`FathomPageLayer`，与设置页同一套转场），列电脑侧代下记录、可复制路径、可删（删记录同时把 `~/AI/.tmp/` 里那个文件移进废纸篓）。平板档这一轮照旧平铺、没加按钮。

数据只认守护台账：每次 `POST /api/v1/browser/download` 成功都往 `state/browser-downloads.json` 追加一条（id/url/name/path/bytes/createdAt，上限 500，新在前）；`GET /api/v1/browser/downloads` 回 `{expiresDays, updatedAt, items[]}`，文件被每日清扫掉的条目标 `missing: true`，端上只把它当"文件已被清理"，不派生态；`POST /api/v1/browser/downloads/delete` 传 `{id}`，条目拿掉 + 文件移废纸篓，只碰临时目录里的路径。

**Why:** 代下落 `~/AI/.tmp/` 是隔夜即清的临时区，端上原来只有一句 notice，用户回头找不到自己下过什么；台账与目录各留一份，清扫后仍能看见"曾经下过、文件已清理"。
**How to apply:** 别再给下载在手机上另存一份清单，也别拿 `/api/v1/files` 列 `.tmp` 反推（分不清哪些是代下）；要加"下载到手机"就接这套台账再走 `MediaStore.Downloads`。

<!-- claim: id=C-dl0002 kind=judgment since=2026-11-20 links=C-dl0001 -->
### 下载管理平板也平铺（2026-11-20 修正上条末句）
**下载管理平板也平铺（2026-11-20 修正上条末句）**：上条写的"平板档没加按钮"作废——平板没有下拉菜单，照旧平铺一颗 `GlyphButton(ic_download)`，位置在书签/刷新之后（`AddressStrip` 的 `else` 分支），否则平板完全进不去下载管理。

**Why:** 平板平铺只是一排图标，少一颗就等于功能在该档缺失；「全屏」当初不给平板是因为它要藏整条地址栏、平板另有系统栏语义，下载管理没有这层顾虑。
**How to apply:** 新加的下拉菜单项都要同时想平板那句 `else`：不需要就在注释里写明为什么。
