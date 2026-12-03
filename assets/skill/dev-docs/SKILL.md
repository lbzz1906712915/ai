---
name: "dev-docs"
description: "在本机改代码、装机、改界面、排查构建或依赖问题前先读：本仓库工程做法（装机与设备、无线调试、依赖、WebView、应用内更新、设备在线）与界面取值（配色、token、字号、动效、组件入库）。按关键词定位到那一条照着做，不凭记忆猜规矩。"
---

# 本仓库工程做法

跨项目的硬纪律在 `AGENTS.md`（每次注入，这里不重复）。下面每条都是踩过的坑，动手前按关键词定位，别整篇背。

## 设备与装机

- 构建、安装、校验走 `POST /v1/android/build`，不手敲 Gradle/ADB；改完默认直接装，装完交用户验证，不自动启动 App。
- 构建安装不改用户系统设置；厂商安装器动了横竖屏开关，只恢复安装前原值。构建前清残留。
- 装机包默认 `isDebuggable = false`（缺省值在 `app/build.gradle.kts` 的 `buildTypes.debug`，读 `-Pdebuggable`）；要断点才临时 `-Pdebuggable=true`，用完按默认重装。冷启动头几秒发涩先查这一项；`ui-tooling` 不进装机包。验收看 `aapt2 dump xmltree --file AndroidManifest.xml` 里 `<application>` 不带 `debuggable`。
- 实测前核对版本：`dumpsys package <pkg> | grep lastUpdateTime` 与构建产物时间、git 工作区状态对一下，核心文件有未提交改动就是装机落后，先装再测。
- 回包 `ok:true` ≠ 装全：必须核对 `installedDeviceIds` 等于全部目标设备；半掉线设备两个清单里都不出现，差一台就重连再点名补装。
- 目标设备以守护实时发现、设备卡授权、`debugTarget`、物理序列号为准，不猜旧地址或别名；定位 App 先核对显示名，不凭包名关键词猜。
- 端上读数优先控件树 `text` / `content-desc` / `resource-id` / `bounds`，动作后再读一次验证；截图只在控件树判不了时用，尽量缩小范围。读不到的指标显示「读取中 / 不可用」，不编造。真机操作许可只对当次有效，不随任务继承。
- 行为变化按「正式配置 → 用户外围插件/适配层 → 上游反馈」顺序落；用户自写插件源码除外。不改 `node_modules`、安装包、第三方插件源码。
- 发布由 `guard/tools.py` 的 `publish_apk` 自动覆盖 `/dl/<project>-latest.apk` 并刷新 `versions.json`；确认上架读 `versions.json` 比 `versionCode`，不凭文件时间猜。
- 外网下载地址是 `http://<frpc serverAddr>:16178/dl/<project>-latest.apk`，地址以 `Core/state/frpc/frpc-mac.toml` 的 `serverAddr` 为准（面板换节点会重写），隧道开着、Mac 不睡眠才有效。

## 无线调试

- 重连三级：mDNS → 持久化端口池（`Core/state/android-endpoints.json`，每台最近 5 个）→ force 限时全端口扫描；命中都写回池子。
- 无线调试重启后连接端口必变；Bonjour 缓存可能永远停在死端口，排查先看重连回包的 `stage` 与 `mdnsStale`。
- 全端口扫描前先抬 `RLIMIT_NOFILE`：软限 256 下几百路并发会全被吞成「端口关闭」。
- 配对码只在对话框开启的几十秒内有效；同码同端口直连被拒，先查 Mac 侧 adb 密钥，与手机授权无关。
- HyperOS 需开「USB 调试（安全设置）」；无线调试子页没有直达 URI/action（几条都落回列表页），只能进设置搜索页搜「无线调试」。
- 设备卡开关只反映繁忙保护位，与无线调试、连接状态无关；未连接时点设备卡触发守护重连。
- 保活守「连接」不守「开关」：开关被系统关掉后 Mac 无远程手段重开，只能人工打开；降低被掐概率靠把 App 电池优化设「无限制」。
- App↔Mac 业务数据（聊天/文件/控制面）走 App 自有 HTTP，与 adb 无关。

## 依赖版本

- 依赖取最新稳定版，不锁旧版、不用 alpha/beta/rc；升级先查 `maven-metadata.xml`，再读目标 AAR 的 `aar-metadata.properties`（`minCompileSdk` ≤ 项目 compileSdk、`minAndroidGradlePluginVersion` ≤ 项目 AGP）。
- 两道门槛都要过：可解析 + 构建与装机冒烟；过不了退回上一版，并在依赖旁注释卡住的版本与原因，不留静默降级。跨 compileSdk 的大版本单独开、单独验证。
- CameraX 版本门槛（实测 AAR）：1.6.x 与 1.7.x 要 `compileSdk=36`、AGP ≥ 8.9.1；1.5.x 要 35、AGP ≥ 8.6.0；1.4.2 是 compileSdk 34 的最小修复版。
- compileSdk 36 的上限（实测 AAR 元数据）：Compose BOM 到 2026.06.01（Compose 1.11.4）仍是 `minCompileSdk=35`、AGP 8.6；BOM 2026.08.00（1.12.0）起跳到 37 / AGP 9.1。material3 停在 1.4.0（1.5.0 起要 37），lifecycle-runtime-compose 停在 2.10.0（2.11.0 起要 37）。工程现锁 BOM 2026.03.01（Compose 1.10.6），还能再升一个 1.11.x 小版本到 2026.06.01，升之前按上面两道门槛逐档验。
- 16 KB 页对齐：解包看每个 `PT_LOAD` 的 `p_align ≥ 0x4000`，再 `zipalign -c -P 16 -v 4` 查 APK 内 lib 偏移；1.3.4 及更早不达标。删 `.so` 不是修法——提示消失但相机链路运行时报 `UnsatisfiedLinkError`。

## WebView

- 宽内容要横向可拖：`useWideViewPort = true` + `loadWithOverviewMode = false` + `isHorizontalScrollBarEnabled`，让页面自己的 viewport 生效、不自动缩到屏宽；双指缩放靠 `builtInZoomControls`/`setSupportZoom`，不自己拦手势（样板 `ui/feature/reader/ReaderScreen.kt` 的 WebPane）。
- 桌面截图与真机触摸不等价：拖动、命中区、键盘避让必须在真机验。
- 站外链接开在「浏览器」App 自己的任务里：`ACTION_VIEW` 点名 `com.lbzz.browser` + `FLAG_ACTIVITY_NEW_TASK`（不点名会弹选择器、还可能落回方寸自己的下载条；不带 NEW_TASK 会并进方寸任务栈）；没装浏览器再退回任意 `CATEGORY_BROWSABLE`。规则在 `ui/shell/GuardLinks.kt`。
- 壳内只留业务页面 WebView，不做内置浏览页（浏览页已独立成 `:browser`）；底色取 `FathomColors.Bg`。

## 自绘与动效（View 层）

- `clipPath` 在硬件加速画布上没有抗锯齿、`setAntiAlias` 也不管用；要平滑圆角/异形裁切用 `Path.op(..., INTERSECT)` 求交，新建 `Paint` 立即显式设色（默认黑）。
- 自绘 View 的心跳写成单个 `Runnable`（`WorkingOrbView` 是现成样板）：滚动期间只走相位不重绘、`onDetachedFromWindow` 停掉，shader/位图按几何缓存、不每帧 new。
- Compose 渐变不要写在会随进度重建的 composable 里（每帧造着色器），位移用静态 `Brush` + `graphicsLayer`。
- `AnimatedVectorDrawable` 的 alpha/scale 只能挂 `<group>`，`<path>` 没有 setter 会闪退；扩散/脉冲缩放挂内层 group、淡出挂外层，描边粗细才是 path 的可动画属性（样板 `app/src/main/res/drawable/ic_stop_pulse.xml`）。
- 插值器只用公开资源名（`decelerate_quad` 可以，`decelerate_quart` 是 @hide）；要 t⁴ 曲线就在 `res/interpolator/` 自建（现成 `accel_quart.xml`，`accelerateInterpolator factor=2` 即 t⁴）。

## 流式 Markdown 与聊天流

- 定稿段与末尾段按「空行且不在代码围栏内」切（切点避开围栏，否则代码被劈成两半）；解析结果按源文本缓存、同一段返回同一实例，靠参数值相等跳过重组。
- 增量约 90ms 合并写入；拖动或惯性中不落新内容，抬手 250ms 后刷一次，「正在滚」与「最近 250ms 滚过」两条都过才判停。
- 首屏取齐一次性渲染，历史解析放后台预热。跟底只在用户本来就在底部时做，用瞬时滚动；滚动期间「顺手更新」文字是越滑越涩的实测根因。

## 环境管理（App）

- 入口在 AI资产 App 首页仪表盘的「服务」「环境」两张卡：只报汇总数，点开从屏幕底部滑出抽屉（服务含自动重启总开关与逐行启停，环境含版本与检查）。
- 服务清单取 `GET /api/v1/snapshot`，运行时清单取 `GET /api/v1/units?kind=runtime`，版本真相是 `assets/runtime/runtime.json`；启停走 `POST /api/v1/units/{id}/actions/{action}`（服务 start/stop/restart，排班任务 enable/disable）。
- 端上目前只接 `check`（`POST /api/v1/units/{id}/actions/check`，超时放到 30s）；`update/rollback/channel` 接口在守护侧，App 未接入，不许凭空画按钮。
- 排布看实际可用宽度：平板档 `FathomBreakpoint.tablet`（600dp）起，侧栏还要并排后正文仍 ≥600dp 才常驻，否则退成手机档浮层（折叠屏就卡在这一条）。

## 应用内更新

- 「版本」卡只有一行，整卡就是按钮：点一下直接检查并下载，不二次确认；结果用屏下一句提示，进度只在通知栏。
- 下载走 `dataSync` 前台服务 `update/UpdateService.kt`：`setProgress` 原地更新 + `setOnlyAlertOnce` + `setSilent` + 「取消」动作；按 `versions.json` 的 sha256 校验，不符删包重下，不做断点续传。
- 前台拉起系统安装器，后台发「新版本已下载 · 点此安装」；`PendingIntent.getActivity` 直达安装器（12+ 不带会被拦）。
- Manifest 需 `REQUEST_INSTALL_PACKAGES`、`FOREGROUND_SERVICE_DATA_SYNC`、`.update.UpdateService`、FileProvider；13+ 首次点击申请 `POST_NOTIFICATIONS`，拒了照下。
- 比对读 `items[]` 按 `packageName` 找自己，`versionCode <=` 当前即最新。基址：方寸复用 `ControlLink.base()`（局域网优先、隧道兜底）；聆不连守护，只能把两个候选基址写死，隧道换地址后它自己更新不了，要手动装一次新版（用户已知）。

## 推送与侧载边界

- 「App 进程被杀后仍实时收消息」只有厂商系统推送一条路，且只对已上架应用开放；它只保通知栏消息，透传、强停、崩溃后仍要 App 活着。
- 不上架就按「Mac 端经隧道下发 + App 常驻前台服务接收 + 回前台补拉」设计，不评估厂商 SDK。

## 设备在线信号

- 三路互补：App 主动信号（`NetAnnouncer`，30 秒去抖、失败静默）、Mac 侧 mDNS（只认清单序列号，回放前 5 秒不计、同实例 60 秒去抖）、1.5 小时兜底巡检。三路都走 `schedule.run_now('android_keepalive')` 共用任务锁，绝不双跑。
- 自动信号先过 `keepalive_gate()`：都在线或仍在退避就跳过、不写运行记录，用户手点永远真跑。同一台连续失败按 15/30/60/120 分钟翻倍冷却；全端口扫描 30 分钟最多一次。
- 巡检对 adb 里的无线传输先 TCP 探活，死端口先 `disconnect` 再重连；连广播都没有时走 `connect_host(ip)`。广播端口不实按实际记录并带 `mdnsMismatch`。
- 排查「巡检刷屏」先按日志 `[manual]` / `[schedule]` 分触发源统计，再查闸门是否被绕过；调节奏只动 `KEEPALIVE_BACKOFF_*` 与 `KEEPALIVE_SCAN_INTERVAL`。

## 设置与主题落地（App 侧）

- 设置项改完走 `GuardSettings.updateXxx(...)` → `requestReopenSettings()` → `recreate()`：资源级配置只有重建 Activity 才生效，只换状态会出现「Compose 变浅、原生块还黑着」。
- `GuardSettings.init` 在 `attachBaseContext` 里读完立即 `applyDark(...)`；`enableEdgeToEdge` 按 `FathomThemeState.dark` 选 `SystemBarStyle`，窗口底色同步 `FathomColors.Bg`。
- 原生 View 一律 `FathomColors.*.toArgb()` 取色，禁止 `R.color.*`（`colors.xml` 是写死深色值）。持久化在 `SharedPreferences` 的 `guard_settings`，键名与缺省值以 `GuardSettings` 为准。

## 对外接入

- `agents/mcp/guard-hub.json` 是 MCP 标准写法（server 指向 `Core/scripts/mcp_hub.py`），工具清单随能力目录自动跟随；其余业务接口一律走普通 HTTP，同机可直调 `http://127.0.0.1:8888/v1/*`（回环免校验）。
- 聊天接口层叫 **Bridge**（与底层 CLI 无关）：`bridge.py` 协议层，`opencode_bridge.py` 常驻桥（监听 8897，监督 `opencode serve`，守护重启不连坐）；配置真相 `agents/opencode/opencode.json`。

## 平台入口与运行时

- 技能只靠目录软链，增删零登记：`~/.agents/skills`、`Core/state/skills` → `assets/skill`；外部工具装的技能顺着软链直接进真相源。
- 运行时状态唯一在 `Core/state/`（日志、api-logs、签到状态、密钥）；临时文件唯一在 `~/AI/.tmp/`，每晚 4:00 的清理班按 `TMP_MAX_AGE_DAYS`（默认 1，即隔夜即清）删过期项，判据在 `Core/guard/cleanup.py`。记忆唯一在 `knowledge/`。
- 不得重建的旧入口与退役项：`~/.claude/skills`、`~/.config/goose`、`agents/crush`、`agents/goose`、`agents/agent-presets`、`agents/pi`、`~/AI/memory`、`~/AI/skill`、`~/.pi`、`~/.dsh`、`~/.guard/guard.json`、`~/Library/Application Support/{DeepSeekHarness,Goose}`、`/Users/mac/Documents/AI`。
- 守护自启 `~/Library/LaunchAgents/com.guard.daemon.plist`。

# 界面取值（组件库）

组件库在 `Project/fangcun/android/gallery`，宿主 App 只引用不复制。界面知识只在三处：本条技能（硬约束与跨组件约定）、`FathomCatalog.kt`（每个组件的用途/参数/注意事项）、组件页（真样品 + 参数 + 用法）。

## 硬约束（构建闸门会拦）

`tools/check-design-rules.py` 在每次构建前跑，规则改动只改那一个文件：

1. `app/**/ui/**` 不许裸写颜色 `Color(0x…)`，只能取 `FathomColors`。
2. `app/**/ui/**` 不许裸写字号 `13.5.sp`，只能取 `FathomText` 或 `MaterialTheme.typography`。
3. `ui/feature/**`、`ui/shell/**` 不许 import `android.widget.*` / `android.view.View`。
4. `:gallery:components` 里每个公开 `@Composable` 必须在 `FathomCatalog.kt` 登记，gallery 目录除外。
5. 页面里不许出现 `FathomGlassMist.Black` / `White`——玻璃雾一律跟主题（不传 `mist`）。
6. 主题色不许被顶层 `val` 冻结：要用 `get() =` 或在使用处现取，否则切主题不换色。

派生闸门：`tools/gen-component-doc.py --check` 比对 `assets/components.json` 与登记表/源码，过期就构建失败——组件索引是生成物，改源头再生成。

## 归属与入库

- 组件库是公共组件的唯一归属与验收标准；其他 App 只引用，不复制、不另包一层。App 侧只写业务页面与接线。
- 入库四步：实现 → 在 `FathomCatalog.kt` 登记（name/zh/purpose/params/source/usage/arguments/notes）→ 在 `FathomSamples.kt` 摆可点样品 → 页面收敛调用。少一步就是半成品。
- 调试里改的组件落回组件库并重新登记，宿主只留接线。库里没有的按钮、卡片、开关不自造，先按四步入库。
- 组件怎么查（别整篇读）：`python3 tools/component-lookup.py` 列清单，加关键词检索，`--name FathomCard` 取一个的完整口径，`--list-tokens` 看 token。

## 配色

- 三档调色板：深色、浅色、透明（面变薄、前景同深色）。方寸与 AI资产只用深/浅两档（`applyDark`）；聆的深色档走透明（`applyTransparent`），为的是封面沉浸页透出底图。每套只锁 5 个核心色（底、面板、正文、次要、强调），描边、软底、状态色全部派生。
- 语义固定：底色＝整页背景，面板＝卡片与侧栏，正文＝主文字，次要＝说明，强调＝主按钮与高亮。
- `FathomColors.White` 是语义位「正文前景色」，不是字面白色；`AccentInk` 是压在强调色上的字。按语义位对，不按颜色名字直觉对。
- 切档只改 `FathomThemeState.applyDark(Boolean)` / `applyTransparent()`；新增颜色在三套 `FathomPalette` 各加一个语义位，再在 `FathomColors` 挂 getter。浅色不纯白，底与卡面靠层次区分不靠描边。

## Token 与排布

- 取值唯一真相在 `gallery/components/.../FathomTokens.kt`，页面只引名字，不写字面量。间距取 `FathomSpace`（页左右 `pageEdge`、组内 `groupGap`、组间 `sectionGap`），圆角 `FathomRadius`，时长 `FathomDuration`，断点 `FathomBreakpoint`（`tablet`=600dp、`threeColumn`=750dp）。
- 默认按平板做再降级：除非当次明确说「不考虑平板」，每页都要出手机与平板两种排布；只做手机＝没做完。
- 宽度用 `BoxWithConstraints` 读实际可用宽度，不读设备型号、不写字面量。平板只换容器（列数、间距、是否常驻侧栏），不另写一份页面；每列有最大宽，不把手机那行拉满。
- 交互等价：手机上能做的平板上都要能点到，平板常驻栏不许是唯一入口。

## 字号与字体

- 正文 Inter，代码/路径/端口 `FathomFonts.Mono`（IBM Plex Mono）；两套 ttf 内置，不走接口取。
- 页面只取 `MaterialTheme.typography.<槽位>`，不写 `fontSize` / `lineHeight` / `letterSpacing` / `fontFamily`。常用：`titleMedium` 页面顶栏、`titleSmall` 卡片标题、`bodyMedium` 正文与说明（普通页面一律用它）、`bodySmall` 路径/时间/计数、`labelSmall` 角标；标题与分组小标题加 `SemiBold`。
- 字号缩放只有一份 App 倍率（`FathomFontScale`：0.9 / 1.0 / 1.15 / 1.3），最终倍率 = 系统档位 × App 倍率，页面不自己缩；滑条一律用 `FathomFontSizeRow`，拖动只改预览、松手才提交。方寸与浏览器重写 `Configuration.fontScale`，Compose、原生 View 一起换，所以提交后要重建 Activity；AI资产是纯 Compose，直接乘 `LocalDensity.fontScale`，不重建，WebView 里的网页字号不跟。

## 动效

- 参数只有 `Motion` 一套：`spatial` 管位移/缩放/尺寸（约 260ms）、`spatialFast` 管按压这类高频小动作、`fade` 管透明度/颜色（160ms）。页面不写 `spring(...)` / `tween(...)` 数字。
- 浮层（弹出按钮、菜单、就地玻璃浮层）与高度变化直接用组件：高度弹性用 `FathomResize`（`Modifier.fathomResize()`），不裸用 `animateContentSize`；不自己写 Popup、垫层与进出场动画。各组件的手感与禁忌见登记项。
- 已认可的手感参数（惯性、阻尼、跟随系数）就是基准，不按物理公式整体换算；要改只按用户当次描述的偏差单点调一个系数，留可回退旧值。

## 页头与页面骨架

- AI资产 App 的页骨架统一走 `gallery/src/.../docs/DocsChrome.kt`：`DocsPageColumn`（自带 `pageEdge`、系统栏让位）、`DevHeaderRow` / `DevTopBar`、`DocsPageSidePanel`；把手让位、行高与中线对齐的细则在该文件注释里，页面不各写一套 `Row`。
- 子页面（组件详情、记忆整篇、设置、接口地址）不挂把手与侧栏，`startInset` 归零；页面自己的侧栏挂在整页最外层当兄弟层，不塞进 `DocsPageColumn`。
- 一层只包一条 `DocsPageColumn`；要铺满的阅读页给自己那条传 `edge = 0.dp`，页头补回 `pageEdge`。

## 提示与空态

- 结果与失败只走 `FathomNoticeHost`；空态 `EmptyHint`、行内加载 `LoadingHint`、整块 `LoadingBlock`。原生 `Toast` 与自拼提示条不再新增，超时如实改错误文案。

## 草稿口径

- 每个可见元素都落到已登记组件；只引 token 名，不写 hex、不写 dp/sp 字面量。
- 草稿要能点、能滚、能拖，不用动画冒充，不摆常驻无限循环动画。
- 异步数据未返回显示加载态；接口失败与尚未加载分开显示，不拿默认值（`false`/`0`/空串）当业务状态。
- 每个节点标映射：组件名 + 关键参数 + 数据字段 + 空值/加载态。
- HTML 草稿与 `*-spec.md` 写 `~/AI/.tmp/`，文件名带项目名；用户确认前不改正式 App。
