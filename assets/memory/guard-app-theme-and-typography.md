---
name: guard-app-theme-and-typography
description: 守护 APP 外观设置口径——深色模式开关与字号滑条都放设置页、都靠重建 Activity 生效、配色统一走 GuardColors 双调色板（White 是正文前景色不是字面白）、主题与倍率持久化在 guard_settings、原生 View 与 WebView 取色必须跟着主题走
type: project
scope: global
created: 2026-11-14
updated: 2026-11-15
---
**深色/浅色双调色板（2026-11-14 用户新增「设置里加入主题切换按钮」）**：`components/.../GuardTheme.kt` 里是 `DarkPalette` / `LightPalette` 两套同构的 `GuardPalette`，`GuardThemeState.applyDark(Boolean)` 用一个 Compose mutableState 切当前套；`GuardColors` 的属性全部改成 getter（`val Bg: Color get() = Palette.bg`），调用点不改一行就自动跟着主题走。Material3 侧配 `darkColorScheme` / `lightColorScheme` 两套，`GuardTheme` 按同一状态选。默认深色＝改造前的原始配色，老用户升级后观感不变。

**浅色不是纯白（2026-11-14 当日二改）**：第一版浅色 `bg=#F6F7F9`、卡面纯白，用户反馈"太白、扎眼睛"，现已压成柔和米灰——`bg=#EDEBE6`、`panel/card=#F7F5F1`、`cardInner=#E9E6E0`、`border=#DAD6CE`、`track=#E0DCD5`。底与卡面只差一档亮度，靠层次区分而不是描边；改浅色时先看长时间阅读是否刺眼，纯白永远不是默认答案。

**`GuardColors.White` 是语义位「正文前景色」，不是字面白色**：深色里是 `#EAF0F6`，浅色里必须换成深墨色 `#121719`，否则整站正文在纸白底上直接消失。同理 `AccentInk`（压在强调色上的字）深色是近黑、浅色是纯白；改浅色配色时按语义位对，别按颜色名字直觉对。

**切换要重建 Activity，与字号同一套口径**：Compose 会重组，但原生 View（聊天「工作过程」面板 `ProcessPanelView`）和 WebView 取的是创建时的颜色，只换状态会「Compose 变浅、原生块还黑着」。所以设置页切开关的流程是 `GuardSettings.updateDark(...)` → `requestReopenSettings()` → `recreate()`，重建后外壳把用户送回设置页。`GuardComposeActivity.onCreate` 里 `enableEdgeToEdge` 的状态栏/导航栏样式也按 `GuardThemeState.dark` 选 `SystemBarStyle.dark` / `.light`（auto 只跟系统深浅色、不认 App 内开关），窗口底色同步设成 `GuardColors.Bg`。

**原生 View 一律从 GuardColors 取色，不许读 `R.color.*`**：`res/values/colors.xml` 是写死的深色值，原生控件读它就会在浅色主题里留一块深色。`ProcessPanelView` 的文字、图标 tint、圆角底盘（原 `bg_process_card` drawable）已全部改成创建时用 `GuardColors.*.toArgb()`，Reader 的 WebView 底色也改成 `GuardColors.Bg`。

**字号用滑条调，不再摆档位按钮（2026-11-15 用户要求「字体大小的调整使用滑块的模式，方寸和聆都要改」）**：设置页「字体大小」是一行标题 + 右侧实时百分比 + 下面一条连续滑条，间距按 5% 取整；组件是 `components/.../GuardComponents.kt` 里的 `GuardSlider`（已在 `GuardCatalog` 登记，轨道/滑块取 `GuardColors.Accent` / `Track` / `AccentHi`），页面不许再自己拼 Slider。取值范围就是 `GuardSettings.MIN_FONT_SCALE..MAX_FONT_SCALE`（0.9–1.3），别再另写死数字。交互：拖动时只更新本地预览值 `preview`（不动 SharedPreferences），`onValueChangeFinished` 才 `updateFontScale` + `requestReopenSettings` + `recreate()`——边拖边重建会打断手势、滑条卡死。

**持久化**：`SharedPreferences` 名 `guard_settings`，键 `dark_theme`（缺省 true）与 `font_scale`。`GuardSettings.init` 在 `attachBaseContext` 里跑，读完立即 `GuardThemeState.applyDark(...)`，保证 `setContent` 之前主题状态就是对的（否则首帧会先按深色画一帧再跳）。字号走资源层 `Configuration.fontScale`，最终倍率＝系统档位 × App 倍率。

**开关尺寸跟字号档位走，不用 Material3 Switch（2026-11-14 用户反馈「开关太大、要跟字体同步」）**：Material3 `Switch` 轨道内部是 `requiredSize(52×32dp)`，外面套 `Modifier.size` 压不下去（早先只能 `graphicsLayer` 缩 0.85 凑），字号调大调小它纹丝不动，比正文还壮。现在统一用 `GuardComponents.kt` 里的 `GuardToggleSwitch`：轨道 38×22dp 基准，乘 `LocalDensity.current.fontScale`（0.9–1.3 钳位），滑块 2dp 内边距、位移走 `Motion.spatialDp` 弹簧；`onCheckedChange` 传 null 就只显示状态不点按（整行已经有点按入口时用）。设置页 `GuardSwitchRow`、首页 `GuardSwitch`、定时任务行三处都走它，别再自己写 `Switch` 或缩放参数。

**Why:** 用户要的是「设置里一个开关、切了全 App 都变」，包括聊天里的原生面板和网页容器——只盖 Compose 一层就会出现两套配色并存的错位（同一坑在字号上已经踩过一次）。默认保持深色是因为改造前全站就是深色，开关只增加浅色选项，不改变既有观感。

**How to apply:** 新增颜色先在 `GuardPalette` 两套里各加一个语义位，再在 `GuardColors` 挂 getter，页面只写 `GuardColors.X`；设计闸门会拦页面里的十六进制。改配色后要重建 Activity 才看得到原生块的变化。
