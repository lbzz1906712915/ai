---
name: android-app-update-in-app
description: 两个 App 的应用内更新契约——设置页「检查更新」点一下直接下载（不二次确认、移动流量照下）、dataSync 前台服务挂通知栏进度与取消、sha256 校验、前台自动拉起系统安装器后台只发通知、方寸用 ControlLink 解析地址而聆写死两个基址、版本比对读 /dl/versions.json 的 versionCode
type: project
scope: global
created: 2026-11-14
updated: 2026-11-15
---

**入口与交互**（2026-11-15 用户定，简化到底）：方寸与聆的设置页各有一张卡，**只有一行**——左边「版本」、右边版本号；整张卡就是按钮，点一下直接检查并下载，**不再二次确认**（「要不要下」「是否用流量」都删了，移动流量照下）。卡片里**不写说明文案、不显示状态、不摆右侧按钮**；检查结果统一用**屏幕下侧的提示条**弹一句（正在检查 / 已是最新 / 失败原因 / 已下载），停留约 2.6 秒自己退场，进页面时不重复弹旧状态。下载进度仍以通知栏为主。

**下载与安装**：走 `dataSync` 型前台服务（`update/UpdateService.kt`），通知用 `setProgress` 原地更新、`setOnlyAlertOnce`、`setSilent`，带「取消」动作；下载完成后按 `/dl/versions.json` 里的 sha256 校验，不匹配就删包报错重下。**App 在前台时直接拉起系统安装器；在后台只发「新版本已下载 · 点此安装」通知**——Android 10 起禁止后台启动 Activity，`startActivity` 会被静默丢弃，所以通知点击用 `PendingIntent.getActivity` 直达安装器（12+ 不带这个会被蹦床拦截）。

**地址来源**：方寸本来就连守护，复用 `ControlLink.base()`（局域网 `192.168.1.65:8888` 优先、隧道 `8.137.213.214:16178` 兜底）。聆没有服务器依赖，只能写死这两个候选基址按顺序探活，代价是电脑换 IP/隧道换地址后这个 App 自己就没法更新，只能手动重装一次（用户已知并接受）。

**版本比对**：读 `GET /dl/versions.json` 的 `items[]`，按 `packageName` 找到自己那项，`versionCode <=` 装机版本即「已是最新」。清单里的 versionCode/versionName/size/sha256 全部由构建发布时从 APK 本体读出（见 `android-device-ops-and-verify`），App 侧不猜、不手填。

**Why:** 用户只有自己用、不上架商店，接第三方更新库（Bugly/蒲公英等）要额外依赖与账号，收益为零；安装包已经在既有隧道上自动发布，直接读清单就能闭环。进度必须放通知栏，是因为 20MB 走一分钟、用户点完就切走，盯着 App 内进度条不现实。不做断点续传：中断就整包重下，但进度必须如实归零，不能停在假百分比上骗人。

**How to apply:** 新 App 接同一套更新，就复制 `update/UpdateCenter.kt` + `update/UpdateService.kt`，Manifest 加 `REQUEST_INSTALL_PACKAGES`、`FOREGROUND_SERVICE_DATA_SYNC`、`.update.UpdateService`（`foregroundServiceType="dataSync"`）与 FileProvider（`file_paths.xml` 给 `cache-path "."`），Activity 在 `onResume/onPause` 同步 `UpdateCenter.foreground`，设置页在 Android 13+ 首次点击时申请 `POST_NOTIFICATIONS`（拒了也照下，只是没有进度条）。结果提示走各自已有的底部提示：方寸用共享组件 `GuardNoticeHost` + `rememberGuardNotice()`（`components/.../NoticeComponents.kt`，已登记 GuardCatalog），页面在 `GuardSubPage` 里包一层 `Box(fillMaxSize)` 再 `align(BottomCenter)` 摆它；**不要 `import android.widget.Toast`**，设计闸门会拦。聆没有共享组件库，复用 `AppState.showToast()` 那套根层 `state.toast` 提示条。bump versionCode 后走 `guard_android_build_install`，回包 `published` 有值即已上架；要验证新包链接就下 `/dl/<project>-latest.apk`。
