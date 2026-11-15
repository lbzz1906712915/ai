---
name: android-dependency-version-policy
description: Android 构建依赖版本口径——一律取最新稳定版不锁旧版、预发布版不用、升级需过 minCompileSdk 与冒烟两道门槛、跨 compileSdk 的大版本单独升；含 CameraX 1.3.4 的 16 KB 页对齐缺口与库归属
type: feedback
scope: global
created: 2026-11-12
updated: 2026-11-14
---
依赖版本口径（2026-11-12 用户定稿）：Android 项目依赖一律取**最新稳定版**，不锁旧版；alpha/beta/rc 不用于日常构建。升级门槛两道，都过才算数——① 可解析：要升的 AAR 的 `META-INF/com/android/build/gradle/aar-metadata.properties` 里 `minCompileSdk` ≤ 项目 compileSdk、`minAndroidGradlePluginVersion` ≤ 项目 AGP；② 可跑：构建通过并装机冒烟（打开、拍照、进主要页面）。过不了就退回上一版，在 `build.gradle.kts` 依赖旁用注释写明卡住的版本与原因，不留静默降级。**跨 compileSdk 的大版本升级单独开一次、单独验证**，不与功能改动同批——例如 CameraX 1.5.0 起 `minCompileSdk=35`、1.6.x 要 `compileSdk=36` 且 AGP ≥ 8.9.1，跳过去要连 targetSdk 一起顶到 36，Android 16+ 的权限/后台/布局行为变更都会一起进来。

16 KB 页对齐实例（2026-11-12 实测）：nativo 库归属要认准——`libimage_processing_util_jni.so`、`libsurface_util_jni.so` 出自 **`androidx.camera:camera-core`**（不是 camera2/camera-lifecycle/camera-view），只升后三者无效。CameraX **1.3.4** 的 arm64 .so 的 LOAD 段 `p_align=0x1000`（4 KB），Android 15+ 装机/启动弹「此应用不符合 16 KB 对齐要求，ELF 文件对齐检查失败」，与设备实际页大小无关（4 KB 页设备同样弹）。**1.4.2 起四个 ABI 全部 `0x4000`，且 1.4.2 的 `minCompileSdk=34`**，是当前 compileSdk 34 工程的最小修复版；守护 APP（GuardServiceManager）已从 1.3.4 升到 1.4.2（原 VOG 独立采集 APK 已于 2026-11-12 删除，采集能力并入守护 APP 插件，不再单独维护这份依赖）。验证两条腿都要走：解包看 ELF 每个 `PT_LOAD` 的 `p_align ≥ 0x4000`，再看 APK 内 lib 偏移过 `zipalign -c -P 16 -v 4`。删库不是修法：系统只静态扫 APK 里的 .so，删掉提示确实消失，但相机链路（YUV→JPEG 转换、图像 buffer 拷贝）会在运行到该路径时抛 `UnsatisfiedLinkError`。

**Why:** 长期把 CameraX 锁在 1.3.4，结果是用户装机才撞出 16 KB 警告——旧库自己不会在编译期提醒；反过来无脑追最高版又会把 SDK、targetSdk 一起顶上去，把已经稳定的功能扔进大版本行为变更里，两头都是症状驱动。

**How to apply:** 动依赖时先查 `maven-metadata.xml` 定最新稳定版，再读目标 AAR 的 aar-metadata 判能不能在当前 compileSdk/AGP 上直接升；能升就升到"最新且不抬 SDK"的那一档，升完按 ELF 对齐 + `zipalign -P 16` 双验，再走 `guard_android_build_install` 装机交用户冒烟。需要抬 compileSdk 的，单独立项、单独立测，别夹在功能改动里一起装。
