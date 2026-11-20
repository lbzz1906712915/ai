---
name: runtime-assets-layout-and-switching（已退役）
description: 运行时统一收进 ~/AI/assets/runtime/<组件>/<版本>/，runtime.json 只记 id/version/path
aliases: 运行时, runtime, 环境目录, runtime.json, 解释器切换, assets/runtime, brew清空
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



# 运行时资产收进 ~/AI/assets/runtime

<!-- claim: id=C-dc0514 kind=judgment since=2026-11-19 links=- -->
## 事实（2026-11-18 定，2026-11-19 修正）
- 解释器与工具链统一放 `~/AI/assets/runtime/<组件>/<版本>/`，实体目录带版本号（如 `python/cpython-3.14.10`、`node/v26.13.1`、`jdk/temurin-17.0.21+9`）。
- **不建 `current` 软链**（2026-11-19 用户定）：软链省不了 TCC 重授那一步（授权按真身路径绑定），全仓也没有消费者，属于重复记录，已全部删除。要临时指某版就当场 `ln -sfn`，用完不留。
- `runtime.json` **只记地址**：每条 `id`、`version`、`path`（版本目录）、`bin`（真实可执行文件）四个字段，不写来源、备注、体积、依赖方、授权时间这类内容。版本以目录名为准，不额外造「当前版本」字段。
- 二进制本体走 `.gitignore`，仓库里只留登记表。
- 装失败或空目录不留登记：2026-11-18 的 opencode 2.3.2 安装被 SIGTERM 打断、目录 0B，登记随目录一并删除。

**Why:** 运行时散落 Homebrew、系统 CLT、包内三处时升级和回滚没有单一入口；但软链和备注字段一旦没有消费者，就只是需要同步的第二份真相，反而容易过期失真。

**How to apply:** 新增或搬迁运行时按「版本目录 + runtime.json 一条四项地址」落位；登记前确认 `path`/`bin` 都存在，否则不入表。切版本改 plist 里的真身路径，不用去找软链。

<!-- claim: id=C-ec4ca2 kind=rule since=2026-11-19 links=- -->
## 搬运的硬限制
- Homebrew 产物不能只拷单个二进制：node 链 llhttp/libuv/abseil、ffmpeg 链 Cellar 里几十个库、zstd 同理；要么换官方独立包（node 官方 tarball、platform-tools zip、Temurin、Gradle、Android cmdline-tools），要么把整棵依赖一起搬并改写库路径、重新签名。ffmpeg ARM 自包含版实测 28 个文件约 58MB，转码验证通过。
- evermeet 只发 ffmpeg 的 x86_64 静态包，在 Apple Silicon 上直接跑会 bad CPU type，别当 arm64 用。
- 下载缓存放 `~/AI/.tmp/` 会在零点日常清理时被清空；只丢压缩包，解压后的版本目录不受影响，要留备份就落 `assets/` 或 `output/`。
- 换版本必须重新授一次完整磁盘访问：TCC 认的是真实二进制路径（软链解析后），授权不能跟随软链，也没有界面可代替这一步。

**Why:** 直接拷 brew 二进制的失败不报缺库名，只报 bad CPU type 或符号找不到，最容易误判成包坏了。

**How to apply:** 搬之前先 `otool -L` 看依赖落在哪；有 /opt/homebrew 依赖就换官方独立包或整棵搬＋改路径＋codesign。切换后第一件事是实测能否读受保护目录，挂死就当场切回。

2026-11-19 切换：bridge 与 opencode serve 已从 brew 的 2.2.6 换成 assets/runtime/opencode/2.3.2/bin/opencode（config.BRIDGE_BIN 默认值已改，改回去再重启守护即回滚）。2.3.2 是原生 arm64 二进制、不再需要 node；接口契约与 2.2.6 一致，/api/session、/api/config、/api/agent、/api/provider、/api/project 状态码相同，会话增删查与 /api/event 正常，桥代码未改。换 serve 二进制必须先杀 4096 上的旧进程，否则新桥会认领旧 serve。

2026-11-19 全量迁移（Practice 除外）：guard/config.py 不再有 HOMEBREW_PREFIX，NODE_BIN=v26.13.1、ADB_BIN/ANDROID_HOME_DEFAULT=android-sdk/15641748、GRADLE_BIN=8.14.4、JAVA_HOME_DEFAULT=temurin-17.0.21+9、FRPC_BIN=0.72.0、ZSTD_BIN=1.5.7、WEBSEARCH_NODE 默认跟随 NODE_BIN，全部落在 assets/runtime 下；tools.run 的 PATH 改追加 BIN_PATH_DIRS（adb、node 目录）。opencode.json 的 guard-hub MCP 命令从 /usr/bin/python3 换成 assets python 3.14 + PYTHONPATH=.venv314s，mcp-hub 进程随之换新。Practice 后端仍用 CLT Python 3.9（service.json 显式指定，按用户要求不动）。

2026-11-19 Practice 后端也迁到 3.14：service.json 的 interpreter 改成 practice-back/.venv/bin/python（venv 由 assets/runtime/python/cpython-3.14.10 创建），后端无第三方依赖（requirements.txt 随函数绘图一起删除，venv 里 numpy/matplotlib 也已卸掉）。迁移时跑 unittest：3.9 与 3.14 同为 11 条 schema 错误（s.kind 列缺失，既有问题），3.14 无新增；tools/self_check.py 对 72 条路由全通过。

2026-11-19 函数绘图功能整体删除（用户已弃用）：后端删 pycore/plot.py、mixins/plot.py、GET /plot/function 路由与对应测试，前端删 public/js/function-plot.js、答题页函数图弹窗与样式、api.plotFunction；`questions.plot_expressions` 列与 DTO 字段保留（历史数据、AI 出题导入仍会写），schema 迁移不回滚。

2026-11-19 外围也全部切完：`~/.zprofile` 的 JAVA_HOME/ANDROID_HOME/gradle/node/python/opencode 全指向 assets（`brew shellenv` 只留给 brew 自己），assets SDK 补装 platforms;android-34 与 build-tools;34.0.0 供 Practice 壳脚本；fangcun 两个构建脚本与 practice 的 build-macos-install.sh 默认值改为 assets；vog README/hand_tracker 改用 assets python 3.14 + mediapipe 1.2（0.10 无 3.14 轮子）、launchd PATH 兜底去掉 brew；agents/mcp/guard-hub.json 模板命令改 assets python；guard/config.py 的 PYTHON_BIN 默认值与 README 环境表同步；opencode_bridge 的 PATH 兜底只留 assets node；brew 全局包 @opencode/cli 2.2.6 已卸载。guard/.venv314（brew 回滚 venv）已删。

注意：不要用 `opencode serve --service` 重建 49374——service 模式会抢占并重启其它 serve，连 4096 上的会话服务器一起被踢；原 49374 服务已停且无客户端连接，不再需要。

2026-11-19 Homebrew 侧已按正常卸载通道清空：python@3.14/node/ffmpeg/uv/zstd/openjdk 先卸，再 autoremove 收依赖；jadx/apkeep/dotnet/icoutils/blueutil/switchaudio-osx/unar/7z/p7zip/bash/sqlite 与 cask（android-platform-tools、maccy、upscayl、block-goose）一并卸掉，`brew list` 与 `brew list --cask` 均为 0。旧版残留（share/android-commandlinetools 818M、opt 下的 gradle-8.13 与 temurin-17.jdk 悬挂目录、旧 frpc 二进制）直接删除，缓存与日志清空；/opt/homebrew 只剩 Homebrew 本体约 234M。此后本机 Python/Node/Java/Android SDK/ffmpeg/zstd/uv 全部只来自 assets，装第三方 CLI 一律进 assets/runtime 或用 assets 版 npm/pnpm 装全局。
