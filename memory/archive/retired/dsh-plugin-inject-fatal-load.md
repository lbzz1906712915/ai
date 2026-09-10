---
name: dsh-plugin-inject-fatal-load
description: DSH 插件在启动时读取未在 inject 声明的 Cordis 服务（如 timer）会抛 cannot get property "X" without inject，并因插件树某入口 apply 失败而让整个 Harness web 启动失败
type: reference
scope: global
created: 2026-09-02
updated: 2026-09-10
---

DSH 启动时把 profile 的插件树逐个 apply；某个必需插件入口 apply 失败会直接 abort 整个 boot，Harness web 起不来。典型报错：
`Error: dsh: plugin tree failed to load: failed to apply loader entry <插件名>: cannot get property "timer" without inject`（堆栈指向该插件 `apply()` → `schedule/midnight → arm()`，行内访问了 Cordis 的 timer 服务）。

根因：插件在 `ctx` 上读取某个 Cordis 服务（`ctx.timer`/`ctx.timeout` 等），但没把它写进 `export const inject = [...]`。Cordis 的严格代理对未声明属性直接抛 `cannot get property "X" without inject`。DSH 自带的 `cordis-plugin-development/SKILL.md` 就列出了这条规则：查某服务并把它加入 `inject`。

**Why:** 一个必需插件入口在插件树 build 阶段抛错是 fatal，导致整站启动失败；表象是"Harness 起不来"，根因却在某个第三方/自研插件的 inject 声明，容易在别处找半天。

**How to apply:** 写/改 DSH 插件（`~/.dsh/plugins/<name>/`）时：查 `ctx` 用到的每个服务都要在 `inject` 里声明（如加 `'timer'`），或干脆不用该服务（定时用原生 `setTimeout`）。改完源码后 DSH 重启会把改动打包同步到 `~/.dsh/profiles/web/node_modules/<name>/` 这份副本；若仍报同样错，先 diff 两份副本确认 profile 那份没有残留旧版本。

来源：DSH 启动失败排查 2026-09-02（插件名 dsh-archive-learner；报错副本为 profiles/web/node_modules 下的打包版，已改回 setTimeout 恢复）。
