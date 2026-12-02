---
name: android-predictive-back-effect
description: 自家 Android App 统一开启预测性返回特效：返回手势按住时整页缩成圆角卡片、露出后一屏，松手才退
aliases: 预测性返回, 返回特效, 按住返回, predictive back, 页面缩小
type: feedback
scope: global
created: 2026-12-02
updated: 2026-12-02
---

<!-- claim: id=C-1c4a6f kind=rule since=2026-12-02 links=- -->
### Why: 2026-12-02 用户在红果短剧（com.apex.apexdua…
**Why:** 2026-12-02 用户在红果短剧（com.apex.apexduanju）里看到返回手势按住不放时的系统特效，要求保留并用到所有自家 App。这是 Android 13+ 自带的预测性返回，不是 App 自己画的动画，targetSdk 36 起系统强制开启。

**How to apply:** 各 App 的 AndroidManifest `<application>` 加 `android:enableOnBackInvokedCallback="true"`（targetSdk 34 必须手动开，36 起自动生效）。返回统一走 OnBackPressedDispatcher / Compose BackHandler，不要重写 onBackPressed。已开：方寸、浏览器、音乐、AI资产。

<!-- claim: id=C-f11347 kind=judgment since=2026-12-02 links=- -->
## 实现口径（2026-12-02 落到组件库）
`FathomPageLayer` / `FathomBottomDrawer` 传 `predictiveBack` 即接管返回手势，预览由组件库统一画：只缩放 0.9、右移 10%、圆角 28dp，**不淡出、不加透明**（用户明确要求纸卡是实的）。方寸、浏览器、AI资产已接；音乐子页是玻璃抽屉，不适用。
