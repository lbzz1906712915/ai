# Harness Android 壳项目资料

这里放 Harness Android 壳的固定信息与日常操作，避免散在聊天记录、临时命令和全局环境笔记里。

## 项目

- **定位**：薄 App 壳，直接加载 macOS 上 Harness Gateway 的 Web 界面；不再自己处理聊天、会话、流式回复或工具内容。
- **页面地址**：`http://192.168.1.65:3082/`（macOS 本机 Harness 网关；`MainActivity.kt` 的 `LAN_GATEWAY_URL`）；公网入口 `http://8.137.213.214:10585/`。局域网 IP 变了要同步改。
- **登录**：`GATEWAY_TOKEN` 已内置（MainActivity.kt），WebView 打开页面后自动注入 token 并连接；换网关/换 token 时同步更新。
- **本机目录**：`/Users/mac/Library/Application Support/DeepSeekHarness/ai/Project/Harness`
- **Android 包名**：`com.lbzz.harness`
- **产物**：`app/build/outputs/apk/debug/app-debug.apk`
- **手机副本**：`/storage/emulated/0/Download/Harness-debug.apk`
- **远程仓库**：私有 GitHub 仓库 `git@github.com:lbzz1906712915/Harness.git`（网页：<https://github.com/lbzz1906712915/Harness>）。

## 构建与安装

APK 构建、打包和安装统一交给 DSH 工具服务，Agent 中使用工具 `dsh_android_build_install`，项目 ID 为 `harness`。需要指定设备时传 `device_serial`；该工具始终构建并安装，不提供只构建选项。

> 当前 App 内直接使用 Harness 页面。后续样式调整应优先从网页端的样式和导航入手，避免重新接管聊天数据。

## 无线调试：动态连接，不记录会过期端口

无线调试的连接端口由 Android 动态分配，不能把例如 `192.168.1.60:32789` 当作长期配置。

安装脚本的选择顺序：

1. 优先使用已经授权、已经连接的设备；
2. 若没有连接，尝试通过 Android 局域网发现（mDNS）找已配对设备的新连接端口；
3. 只有手机关闭无线调试、换网络导致不能发现、或系统清掉电脑授权时，才需要在手机的「开发者选项 → 无线调试」重新配对一次。

当前已实测的设备型号：vivo 25060RK16C（dali）。该信息不是连接地址。

## 本机工具

- ADB：`/usr/bin/adb`
- Gradle：`/opt/gradle/gradle-8.13/bin/gradle`
- 不使用 `./gradlew`。

## 约定

- 每次有改动：单测、构建、静默安装；不自动启动。

## Harness 稳定性约束（2026-08-27）

- `ai-agent` 当前唯一有效的本地工具入口是 `dsh-tool-service.mjs`；已退役的 Practice adapter 必须保持在隔离目录，不得重新加入 `agent.cordis.yml`。
- Harness 由 `com.deepseek.unified-daemon` 唯一管理，核心端口为 `127.0.0.1:3080`，局域网代理为 `3082`；不得再单独启动旧的 `com.deepseek.harness` LaunchAgent。
- 统一守护使用实例锁避免重复进程；配置变更后必须重启守护管理的 Harness 实例，再验证 3080 单实例。
- Android 壳通过 `8888` discovery 动态选择健康路由；FRP 远端端口以 `frpc-mac.toml` 的 `remotePort` 为准（当前为 13981），不能写回旧端口。
- DSH Doctor 当前停用：其安装路径缺失且会产生 `spawn dsh ENOENT`；恢复 Doctor 前必须先补齐可执行文件和 PATH，并通过独立启动验证。
- 动态 IP、端口、PID 不写进这里；运行时探测。
- 私钥、token、账号密码不写进此仓库或本文件。
