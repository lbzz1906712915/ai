---
name: dsh-open-design-profile
description: OpenDesign 接入本机 Harness 的形态：@open-design/dsh-runtime 装在独立 open-design profile，tgz 备份在 ~/.dsh/plugins，探针 --probe/--models 验证
type: reference
scope: global
created: 2026-09-07
updated: 2026-09-07
---

OpenDesign（nexu-io/open-design，开源 Claude Design 替代品）驱动本机 Harness 的方式：它的守护进程调用 `dsh --profile open-design --stdio`，走严格 JSONL 协议。接入组件是 `@open-design/dsh-runtime`（Cordis 插件包，声明 `dsh.bundle`），npm 上未发布，需从仓库 `packages/dsh-runtime` 构建。

本机安装态（2026-09-07，仓库 commit 46700f6，包版本 0.1.0）：

- profile：`~/.dsh/profiles/open-design/`，bundle 层 = dsh-base + @open-design/dsh-runtime（`dsh plugin add` 自动挂载，自动初始化 profile，不碰 web profile，不影响 3080 主站）。
- tgz 备份：`~/.dsh/plugins/open-design-dsh-runtime-0.1.0.tgz`（profile 的 file: 依赖指向这里，删了会导致 pnpm install 断链）。
- 验证：`dsh --profile open-design --probe`（打印一行 JSON probe 帧）和 `--models`（模型目录来自 Harness 已配置的 providers）。CLI 入口：`/Users/mac/Documents/dsh/node_modules/.bin/dsh`（不在 PATH）。
- pnpm 的 peer-dependencies 警告是预期噪音：插件 peer 的 @deepseek-ai/* 由启动时的 dsh-base 内置解析，pnpm 静态检查看不到。

升级路径：重新克隆仓库 → `pnpm install --filter @open-design/dsh-runtime... --ignore-scripts`（workspace 根 postinstall 会因 release 包缺依赖失败，必须 ignore-scripts）→ `pnpm build` → `pnpm pack` → `dsh plugin add` 新 tgz。

桌面端已装（2026-09-07）：`/Applications/Open Design.app`（0.21.1 arm64，签名已验）。App 走官方 bootstrap 托管工具链：`~/.local/bin/dsh`（dsh 0.1.2-rc.1 + 独立 Node 24，脚本来自 `tools/release/resources/dsh-bootstrap/install-dsh.sh`），与 Documents/dsh 里的 0.1.2-alpha.5 并存互不影响；App 扫描 `~/.local/bin` 发现 dsh，不改 shell 配置。App 内置同版本 tgz（agent-runtimes/deepseek-harness/，manifest 带 sha256）——升级 profile 包时优先用 App 内置那份，保证与 App 期望一致。两套 dsh 启动同一个 open-design profile，探针均通过。
