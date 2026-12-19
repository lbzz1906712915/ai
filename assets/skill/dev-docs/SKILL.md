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

- 一套实现，都在组件库 `gallery/components/.../guard/update/`：`GuardChannel`（地址表）、`UpdateCenter`（清单比对与状态机）、`UpdateService`（下载前台服务）、`UpdateUi`（`FathomUpdateCard` / `FathomUpdateGate`）。四个宿主都接同一套：启动页包 `FathomUpdateGate`，设置页写 `FathomUpdateCard(onNotice = { ... })`；原先方寸 `DynamicTunnel`、浏览器 `Tunnel`、聆 `music.update.*` 已删，改网关只改组件库一处。
- 地址表不写死：`GuardChannel` 从 `/api/v1/discovery` 的 `daemon-gateway.routes` 或 `/dl/versions.json` 顶层 `routes` 取「局域网 + frp」整表落盘，局域网优先、隧道兜底；10 分钟限频刷新、失败 1 分钟重试。两条来源都由守护现算，换路由器或换 frp 节点都不用改包；内置种子只在上线后一次都没连上过时兜底。
- 启动即检测：闸门发现本机低于 `minVersionCode` 就直接开始下载（用户 2026-12-18 定，不再多点一次），进度走通知栏；闸门页只留一句「需要下载更新才能直接使用」和下载进度条，不放按钮（失败点整块重试）。下完时 App 在前台就自动拉起系统安装器，在后台只发「新版本已下载 · 点此安装」（Android 10+ 不许后台起 Activity）。
- 下载走 `dataSync` 前台服务：`setProgress` 原地更新 + `setOnlyAlertOnce` + `setSilent`；按 `versions.json` 的 sha256 校验，不符删包重下，不做断点续传。`PendingIntent.getActivity` 直达安装器（12+ 不带会被拦）。
- Manifest 边角由组件库清单统一合并：`UpdateService`、`POST_NOTIFICATIONS`、`FOREGROUND_SERVICE(_DATA_SYNC)`、FileProvider（authority `${applicationId}.fileprovider`，只暴露 `cacheDir/update`）。App 侧只留 `REQUEST_INSTALL_PACKAGES`，别再重复声明服务与 provider。13+ 首次点检查申请通知权限，拒了照下。
- 比对读 `items[]` 按 `packageName` 找自己，`versionCode <=` 当前即最新；启动闸门只认 `minVersionCode`，清单读不到一律放行（断网不锁死 App）。
- 版本号由构建链路自动推：`POST /v1/android/build` 构建前把模块 `build.gradle.kts` 的 `versionCode` +1、`versionName` 按档位进位并把末尾换成 `yyyyMMddHHmm`，装完即发布 `/dl/<project>-latest.apk` 并刷新 `versions.json`，AI 与手写流程都不改版本号。所有 App 改动一律走这条通道（构建 → 发布 → 更新中心），不靠侧载包代替更新。
- 档位默认由守护按本次 git 改动量自动判（`tools._change_stats` / `_decide_level`）：新增源码文件、动了对外契约文件（openapi/schema/contract/protocol）、或源码改动 ≥200 行 → `minor`，否则 `patch`；拿不到 git 信息按 `patch`。主版本位机器判不出「不兼容」，只在请求显式带 `bump: "major"` 时升。回包 `version` 带 `level / levelSource / levelReason / diff`，判得不对就显式传 `bump` 覆盖。
- 判档基准是上次发布：`publish_apk` 成功时把 HEAD 与当时未提交文件的内容哈希写进 `Core/state/build-diff.json`（`_record_build_state`），下次构建哈希没变的文件算「已经发过」不再计入——否则同一天连发两版，同一批未提交改动会一直按新改动算。删掉的文件记 `__deleted__` 标记。
- 大版本按改动量走、不随手加：修 bug / 文案 / 样式只动补丁位；单个模块新增能力或内部重构动次版本位；对外协议、数据结构不兼容才动主版本位。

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

规则只留有闸门的那几条，其余不写；组件的用途、参数、禁忌查登记表，不在这里复述。

- 组件库在 `Project/fangcun/android/gallery`（`:gallery:components`），由 AI资产 App 拥有并在它的「组件库」板块展示，没有独立的「组件库 App」；宿主 App 只引用不复制。
- 设计理念：能直接用现成组件的不要再设计；同类界面（多个子页、抽屉、浮层、列表项）只做一套底子、传不同内容，不复制第二份实现。子页面统一 `FathomSubPage`，抽屉 `FathomBottomDrawer` / `FathomDrawer`，转场 `FathomPageLayer`，列表项 `FathomListCard`；页面只写自己的内容。
- 构建前跑 `tools/check-design-rules.py`，编号与报错文案一致；`POST /v1/android/build` 已自动跑（方寸／AI资产／浏览器／聆四个宿主），不通过就不构建：
  - R1 界面代码不裸写颜色，只取 `FathomColors`；R2 不裸写字号，只取 `FathomText` / `MaterialTheme.typography`。
  - R3 Compose 区（`ui/feature/**`、`ui/shell/**`）不 import `android.widget.*` / `android.view.View`。
  - R4 `:gallery:components` 的公开 `@Composable` 必须在 `FathomCatalog.kt` 登记。
  - R5 玻璃雾跟主题（不传 `mist`）；底面是封面光晕/近黑底时传 `host = FathomGlassHost.Aura`（整块白雾 + `FathomGlass.auraSheetBlurRadius`），页面不许写死 `FathomGlassMist.Black/White`；R6 主题色不许被顶层 `val` 冻结。
  - R7 每个 `<activity>` 必须声明 `android:configChanges`（至少 `orientation|screenSize`）：横竖屏切换只重排、不重建，重建会把用户弹回首页。
  - R8 `ui/**` 下公开 `@Composable` 必须在 `FathomCatalog.kt` 登记，或是页面入口（`Screen`/`Page`/`App` 结尾），或在 `tools/design-gate-allowlist.txt` 里；新写的通用小组件先入库，不在页面里自造。
- 派生闸门：`tools/gen-component-doc.py --check` 比对 `assets/components.json` 与登记表/源码，过期就构建失败。
- 玻璃抽屉只有组件库一份：`FathomBottomDrawer`（`host`／`blurRadius`／`widthFraction`／`scrimAlpha`／`edgeShadow`／`blockGestures`）；列表边缘渐隐用 `Modifier.fathomScrollEdgeFade(listState)`（封面光晕底）或 `Modifier.fathomOverflowFade(listState)`（单一底色）。页面不再自造抽屉与渐隐。
- 登记一条要填齐 name/zh/purpose/params/source/usage/arguments/notes；样品摆在 `FathomSamples.kt`。
- 组件怎么查（别整篇读）：`python3 tools/component-lookup.py` 列清单，加关键词检索，`--name FathomCard` 取一个的完整口径，`--list-tokens` 看 token。
