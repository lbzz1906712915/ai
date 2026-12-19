---
name: opencode-runtime-upgrade-direct
description: OpenCode 运行时升级直接切新版并重启生效，旧版留回滚点，不做独立目录灰度验证
type: feedback
scope: global
layer: active
created: 2026-12-19
updated: 2026-12-19
---

<!-- claim: id=C-bd06bb kind=judgment since=2026-12-19 links=- -->
### 运行时升级直接切新版，旧版留回滚点
守护的 OpenCode 运行时升级不做独立目录、独立端口的灰度验证：直接把运行时指到新版，重启 serve 生效，旧版留作回滚点；用户接受切换窗口内方寸短暂断开。

**Why:** 用户两次表态「直接更新」「直接切新的」，否掉先在新目录跑一轮冒烟测试再切的建议。

**How to apply:** 下次升运行时按此执行：换版本、重启、保留旧版可回滚；不用再提分阶段验证方案。

