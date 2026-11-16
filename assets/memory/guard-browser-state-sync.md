---
name: guard-browser-state-sync
description: 内置浏览器范围与状态同步边界（2026-11-17 地址栏搜索引擎由必应改为 Google）
type: project
scope: global
created: 2026-11-13
updated: 2026-11-17
---

**同步范围（2026-11-13 用户定稿）**：只同步 **cookie 与 localStorage**，都以 Mac 为汇聚点（`state/browser-cookies.json`、`state/browser-storage.json`，0600），接口 `/api/v1/browser/cookies`、`/api/v1/browser/storage`，与密钥面同一道闸门（仅回环/局域网，隧道 403）。

**推送时机**（只靠 `onPageFinished` 会漏）：登录多是 XHR 或 SPA 路由，必须再加 `doUpdateVisitedHistory`（pushState 唯一可见的钩子）、加载完成后 4 秒与 10 秒各补推一次、点主页回书签列表前、退页前各推一次。缺任何一个，登录态就推不上去，另一台看到的是旧的（表现为"重新登录后又要登录"）。

**注入侧两条硬规则**：

- **Google 系整站不参与**（`google.com`/`googleapis.com`/`gstatic.com` 及子域，含 `accounts.google.com`、`play.google.com`）：这些 cookie 与"设备 + 单次授权流程"绑定，复制出来是半个会话，症状是 Google 账号选择页卡住或点了没反应。
- **`__Host-` / `__Secure-` 前缀的 cookie 不注入也不推送**：源绑定 + 安全绑定，跨设备复制必然失效（`__Host-console_oidc_flow` 这类 OIDC state cookie 更只对单次流程有效）。

**明确不做**：HTTP 缓存、Service Worker、CacheStorage、IndexedDB。WebView 不提供读写接口；缓存是重下载即得的产物，同步无收益。

**整包同步（把 profile 当内存块全量复制）不可行**：WebView 不让指定 profile 目录；Chromium 的 Cookies 库用设备绑定密钥加密，跨机解不开；整体替换要杀 WebView 进程且无法合并（两台各改一点只能整包覆写）；连 Chrome 自己的同步也只同步结构化数据、不搬缓存。

**功能范围（2026-11-13 用户定稿）**：内置浏览器就是**单页 WebView**——不做多标签、不做历史（退出即清）、不提供电脑模式，链接也不再跳系统浏览器，一律 App 内打开；下载统一进 Mac 侧临时目录（用户自述「老是忘记清理已下载的内容」，下载物用完即弃，不落手机长期目录）；书签走独立接口、书签页只列条目不给文字描述；地址栏只有一个输入框（是网址就直跳，其余内容走必应搜索），主页键关掉当前 WebView 回书签列表。自动填充只作用于网站密码；SSH／设备类密钥与密码同库平级保存、但永不注入网页，密钥功能独立成页。

**系统浏览器身份（2026-11-15 用户定）**：方寸本身可以当系统默认浏览器。`AndroidManifest` 给 `GuardComposeActivity` 声明两组过滤器——`VIEW` + `DEFAULT` + `BROWSABLE`（`http`/`https`）与 `MAIN` + `APP_BROWSER`；少任一条，系统「默认应用 · 浏览器」都不会把方寸列进候选。别的 App 点链接进来（冷启动）按 `external=true` 压 `browser` 路由，内置浏览页直接载该地址，**网页里按返回＝退回点链接的那个 App**（`finish()`），自己在方寸里点开的仍照旧先回书签首页；Activity 重建（旋转/换主题）时系统会把同一个 Intent 再递一次，所以只认冷启动那一次，否则用户会被拽回浏览页。设置页「默认浏览器」卡能走 `RoleManager.ROLE_BROWSER` 就弹系统「设为默认」，RoleManager 不实现该角色（部分定制 ROM）就退回 `ACTION_MANAGE_DEFAULT_APPS_SETTINGS`；状态只给三态（已默认/未默认/判不了），判不了不假报未设置。

**Why:** 用户最初的目标是"多设备无感切换"，先试过整包/代理/静态快照三条路，都卡在加密、交互失效或 OAuth 断裂上；最后确认只有结构化状态同步能稳定落地。中间踩过的真实故障：只推一次导致登录态永不更新、注入 Google/OIDC cookie 导致授权卡死、刚注入就被另一台旧值反推覆盖（现用 10 秒回声保护）。

**How to apply:** 再扩同步面时先问"WebView 有没有原生接口"，没有就走页面上下文 JS（dump/注入），并接受"必须重载一次"的代价；新增站点适配前先确认它的登录态在哪一层（cookie / localStorage / IndexedDB），IndexedDB 型站点直接告诉用户要重登，不给假承诺。密码填充与密钥条目（host 支持逗号分隔多域名）见 [guard-service-slots-and-monitoring](guard-service-slots-and-monitoring.md) 同批改动的 `guard/tools.py` vault items。

**2026-11-17 变更**：地址栏输入非网址内容时的搜索引擎由必应改为 Google（`https://www.google.com/search?q=`），实现在 `fangcun/android/.../ui/feature/browser/BrowserScreen.kt` 的 `browserUrlFor`。上方「走必应搜索」的表述以此条为准。
