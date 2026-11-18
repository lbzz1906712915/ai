---
name: runtime-assets-layout-and-switching
description: Python/Node 等运行时统一收进 ~/AI/assets/runtime（版本目录＋current 软链＋runtime.json 登记，二进制不入库）；Homebrew 产物不能单拷、换版本要重授完整磁盘访问
aliases: 运行时, runtime, 环境目录, current 软链, runtime.json, 解释器切换
type: project
scope: global
created: 2026-11-19
updated: 2026-11-19
---

# 运行时资产收进 ~/AI/assets/runtime

## 事实（2026-11-18 用户定）

- 解释器与工具链统一放 `~/AI/assets/runtime/<组件>/<版本>/`：实体目录带版本号（如 `python/cpython-3.14.10`），对外入口是同级的固定名 `current` 软链，不带版本号。守护只把 `current` 当入口，升级＝落新目录＋切软链，配置一个字不改。
- 同目录放 `runtime.json` 登记表，一条记录写 id、kind（python/node/jdk/gradle/android-sdk/frpc/uv/ffmpeg/zstd/opencode）、version、来源、真实 bin 路径、current、依赖方、授权时间。守护只读这张表，不扫目录猜。
- 二进制本体走 `.gitignore`，仓库里只留登记表，别把几十上百 MB 的包推上去。
- 已登记但未切换的条目标注「未切换、未授权全盘访问」，守护实际仍在用系统那份；切换要单独一轮验证。

**Why:** 运行时散落 Homebrew、系统 CLT、包内三处时，升级和回滚没有单一入口，换机器还得重猜路径；版本号写进配置又会让每次升级都要改 plist 和 service.json。

**How to apply:** 新增或搬迁运行时按「版本目录＋current 软链＋runtime.json 一条」落位，不改写守护配置里的绝对路径。切换前先读 runtime.json 确认目标版本与依赖方，切换后实测解释器版本、/status 与依赖服务健康，再谈删旧版。

## 搬运的硬限制

- Homebrew 产物不能只拷单个二进制：node 链 llhttp/libuv/abseil、ffmpeg 链 Cellar 里几十个库、zstd 同理；要么换官方独立包（node 官方 tarball、platform-tools zip、Temurin、Gradle、Android cmdline-tools），要么把整棵依赖一起搬并改写库路径、重新签名。ffmpeg ARM 自包含版实测 28 个文件约 58MB，转码验证通过。
- evermeet 只发 ffmpeg 的 x86_64 静态包，在 Apple Silicon 上直接跑会 bad CPU type，别当 arm64 用。
- 下载缓存放 `~/AI/.tmp/` 会在零点日常清理时被清空；只丢压缩包，解压后的版本目录不受影响，要留备份就落 `assets/` 或 `output/`。
- 换版本必须重新授一次完整磁盘访问：TCC 认的是真实二进制路径（软链解析后），授权不能跟随软链，也没有界面可代替这一步。

**Why:** 直接拷 brew 二进制的失败不报缺库名，只报 bad CPU type 或符号找不到，最容易误判成包坏了。

**How to apply:** 搬之前先 `otool -L` 看依赖落在哪；有 /opt/homebrew 依赖就换官方独立包或整棵搬＋改路径＋codesign。切换后第一件事是实测能否读受保护目录，挂死就当场切回。
