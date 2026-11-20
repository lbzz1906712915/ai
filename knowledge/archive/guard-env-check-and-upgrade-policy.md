---
name: 守护环境检查与升级口径（已退役）
description: 环境页只读——只留「检查」，更新/回滚/切换通道入口全删、升级由 AI 后台做；上游版本源优先官方，版本比较按主/预发布/构建号分层
aliases: 环境管理, 环境检查, 上游版本, 版本比较, 更新通道, 回滚, env_providers, units.toml
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-53a90a kind=judgment since=2026-11-19 links=- -->
### 环境页只读（2026-11-19 用户定）
**环境页只读（2026-11-19 用户定）**：环境管理子页面去掉「管理」二字，每张卡只留「检查」；更新、回滚、切换通道的入口连同确认弹窗一并删除——更新还是得靠 AI 在后台执行，界面不提供升级动作。

<!-- claim: id=C-0cbd46 kind=fact since=2026-11-20 links=- -->
### 上游查询源优先官方
**上游查询源优先官方**：版本检查优先接官方源，官方没有才用镜像。opencode 的版本取官方 `opencode.ai/update`，安装包走官方 npm `@opencode/cli-darwin-*` 并校验 sha512；GitHub releases 版本落后，不能当版本源。android-sdk 接 Google `repository2-3.xml`、ffmpeg 接 ffmpeg.org releases、zstd 接官方 `meta/zstd`；这三类只登记「查询」能力，安装要 sdkmanager 或源码编译，不登记自动安装。

<!-- claim: id=C-2b3d19 kind=judgment since=2026-11-20 links=- -->
### 版本比较按段分层
**版本比较按段分层**：主版本、预发布标识、构建号分开比，不能拿整串数字直接比大小——`17.0.21.1+2` 比 `17.0.21+9` 新，按字符串比会误判成「上游不更新」还贴「不同源」。未安装的单元不参与「不同源」判定。

<!-- claim: id=C-9fff6f kind=judgment since=2026-11-20 links=- -->
### 安装器的两个坑
**安装器的两个坑**：zip 解包会丢可执行位，冒烟测试报 Permission denied；自装 JDK 需要在冒烟时显式注入 `JAVA_HOME`，否则 Gradle 启动脚本找不到 `java`。失败清理会删掉已下载的包导致重下，校验通过的安装包要缓存。

**Why:** 用户不接受界面里出现「看起来能升级、其实还要 AI 兜底」的按钮；`+构建号` 直接比数字让 JDK 长期误报「不同源」，版本源指 GitHub 又让 opencode 停在旧版本。

**How to apply:** 改环境检查走 `Core/catalog/units.toml` 的 provider 与 `guard/env_providers.py`；新增运行时先确认有官方查询口径，没有就标人工维护并在页面说明，不要编一个「不同源」。
