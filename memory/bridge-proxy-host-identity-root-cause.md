---
name: bridge-proxy-host-identity-root-cause
description: Android 壳通过 dsh-bridge 访问 3082 时，模型/提供方设置页因代理未声明本机身份而误判为远程浏览器
type: feedback
scope: global
created: 2026-09-05
updated: 2026-09-10
---

**Why:** 通过 Android 壳访问 Harness 时，3082 是 dsh-bridge 的局域网反向代理，实际后端仍是本机 3080。页面根据当前地址判断浏览器是否为本机；代理没有向页面声明它拥有本机 Harness，导致设置镜像使用远程浏览器模式，模型页显示“加载提供方目录失败：settings are unavailable in this browser”。Android ID 校验和守护程序下发的 launchToken 均正常，不是认证根因。

**How to apply:** 不要把 3082 改成 3080，也不要只改手机 Token。修复应放在 dsh-bridge 的网页响应注入/传输声明处，让页面收到 `__DSH_TRANSPORT__.ownsHost = true`，从而使用本机设置通道。当前运行中的插件已验证这一修复；但直接改 `~/.dsh/profiles/web/node_modules` 会在插件升级后被覆盖，因此要长期防止复现，必须把同一改动纳入 dsh-bridge 的正式源码/发布包或稳定的更新后补丁流程，并在插件更新后做模型页回归验证。

> 2026-09-05 终局结论（覆盖本日早先两次误判）：公网隧道 10585 最终拨 **127.0.0.1:3082 桥代理**，不走 3080 直拨——壳 app 无令牌握手机制，3080 直拨会卡 DSH 登录墙；桥代理读本地凭证自动完成认证（这也是"不要把 3082 改成 3080"的第二个理由，此规则继续有效）。
>
> 守护 spawn frpc 卡死的真根因也不是 cwd，而是 **TCC：launchd 环境里 frpc 自己打开 ~/Documents 内的文件（frpc-mac.toml）会撞同意墙，弹窗无法送达，open 永久挂起**（cwd、env、签名、日志位置均实测排除；配置挪到 ~/.dsh/frpc/ 后一次启动成功）。修复已落码：守护拉隧道前把源配置渲染到 `~/.dsh/frpc/frpc-mac.toml`，frpc 只读这份；frpc 日志同理放 `/private/tmp/unified-tunnel.log`（守护 fd 继承写不了 Documents）。守护 spawn/重启/崩溃自拉均已回归通过，无需 shell 代生。任何 launchd 下的第三方二进制要读的文件都别放 Documents。
> 2026-09-09 持久化：修复改走 pnpm 补丁机制——`~/.dsh/profiles/web/patches/@wenbin_wb__dsh-bridge@2.10.8.patch` + pnpm-workspace.yaml `patchedDependencies`（选择器不带版本号），任何 pnpm 重装/市场更新自动重放；上下文失配时 pnpm 明确报错，不再需要手动重打。当日已实测：模拟重装后注入回归，重启后 3082 页面已带 `ownsHost:true`，模型页恢复。
