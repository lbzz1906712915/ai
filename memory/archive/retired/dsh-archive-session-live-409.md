---
name: dsh-archive-session-live-409
description: dsh-better 对挂载会话 409 session-live 的真实根因：detach 失败而非 running 检查；正确编排是先删、被拒才 cancel、最后才重启
type: project
scope: global
created: 2026-09-09
updated: 2026-09-10
---

dsh-better 删归档会话报 409 session-live 有两种原因：agent 真在 running，或"detach 失败"——会话挂在进程内存里但插件无法安全卸载它时，一律宁可拒删也不硬拆（409 复用同一错误码）。未挂载的会话 delete 直接成功（`detached:false`）。session/list 列出 ≠ 挂载；归档会话平时不占进程内存，只有被注入/打开过才挂进来。

**Why:** 2026-09-10 实测：7 个 409 会话经 session/list 全部 `running:false`，拒的不是 running 检查而是 detach 失败；Harness 重启后同一 delete 接口全部成功且 `detached:false`，证明文件层从未坏，坏的只是进程内挂载状态。旧结论（"注入使会话永久驻留、409 是保护、必须重启"）错误：重启只是清掉了挂载，接口本身从未要求重启。

**How to apply:** /v1/archive/purge 编排（2026-09-10 定稿）：先 delete（未挂载直接成功，挂载未运行走插件官方 dispose 卸载后删）；仅当 delete 被拒才 cancel+重试；仍拒才排后台 worker（延迟 20 秒 kickstart 重启 Harness，轮询恢复——401 也是"活着"，token 门也算——再逐个补删）。反面教训：把 cancel 放删除前面会让未挂载会话因 cancel 报错被误判"删不掉"（cancel-failed），且对挂载会话提前 cancel 可能把 fiber 打死反而加剧 detach 失败。手动删除可直接 `POST http://127.0.0.1:3080/api/dsh-better/delete {"sessionId":"..."}`，先删，别先 cancel。
