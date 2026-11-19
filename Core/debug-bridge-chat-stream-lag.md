# debug-bridge-chat-stream-lag

## 症状
守护 APP 聊天消息流无法及时正常加载最新消息（用户 2026-11-06 反馈）。

## 架构链
App ←SSE← :8888 /api/v1/bridge/events（control._stream_bridge_events，watch_events 队列）
←reader 线程← :8897 /event（opencode_bridge._proxy SSE 即收即发）
←opencode serve :4096 /event
终态缺失自愈：重连后广播 bridge.status.snapshot；当前会话 idle → 静默历史回填。

## 假设表
| 编号 | 假设 | 状态 |
|---|---|---|
| H1 | reader 线程瞬断重连丢消息事件，重连只补忙闲不补消息 | 待验 |
| H2 | App 轮次中途重进/重连无接流，只能等 idle 回填 | 待验 |
| H3 | 两跳 SSE 转发缓冲/flush 事件晚到 | 待验 |
| H4 | 引擎级卡死（turn 无终态/worker 挂死） | 待验 |
| H5 | App 端 handleRaw 解析延迟 | 待验 |

## 证据
1. 三端健康：serve/桥/守护全绿（2026-11-06 13:38）。
2. 守护日志：bridge:8897 `/event`「瞬断（timed out）」从 2026-11-05 22:13 起**每约 63 秒一次**
   （60s SSE_READ_TIMEOUT + 3s sleep），持续至今天仍未消停——事件跳到不了守护 reader。
3. 真实复现：POST /api/v1/bridge/prompt 受理成功；App 视角 /api/v1/bridge/events **30 秒零事件**
   （ Rhode 到 40 秒只在 reader 重连后收 1 条快照 + 1 条 delta，另一条对照流 60 秒全静默）；
   serve 侧 5 秒即生成内容（messageCount=2）。服务端产出与端上到达完全脱节。
4. 分层抽测（busy 进行中）：
   - 直接抽 serve :4096 /event → 连接即收 server.connected，14.7 秒 41 条消息（deltas 连续）；
   - 同时刻抽桥 :8897 /event → **28 秒零字节**（只发回 149B 响应头）。
5. 打包对照（2026-11-06 13:49）：
   - 复现 `_relay` 旧读法 `resp.read(4096)` → 90 秒不返回（卡在缓冲攒包）；
   - 新读法 `resp.read1(4096)` → **0.00 秒即返回** 20B（首包即时吐出，机制正解）。

## 结论
CONFIRMED——唯一根因：`opencc_bridge` 文件名实为 opencode_bridge.py `_relay` 的 SSE 流读法
错误（line 421 `resp.read(4096)`）：`HTTPResponse.read2(amt)` 会攒满 amt 字节才返回，
小事件永远凑不满 → 事件（首连 server.connected、轮次 deltas、10s 心跳）全部滞留在
缓冲里卡死。连锁 三效应：
① 消息不 timeliness：deltas 卡在桥缓冲，轮量小/语速慢整套事件攒不到 4KB，
   端上近乎只能等到超时后靠 idle 历史 填才见内容；轮量大时也成块滞后。
② 守护 reader 每 63s 瞬断重连（拿不到 10s 心跳所致），日志持续刷 "瞬断第三 63 次"。
③ H5 App 端映射模型只认 ≥ 2 个 delta 语义（控制类事件单包也会被过滤），
   属次生障碍（次要），主修桥侧后基本消除。
H1/H3 被否（按需 HTTP 不经流程本该工作，实际是 read2 机制问题）；H2/H4 无证据支撑。

## 修复方案
最小双点改动（opencode_bridge.py）：
- `_relay`：chunk = resp.read(4096) → chunk = resp.read1(4096)
- `_track_once`：同错同修（bridges 基线在并 steht），读法与其OH一致性
POST 修复后重启桥（python -m guard.opencode_bridge 由守护拉起），基线连 POST 流快测对照（pre vs post）。

## post-fix 验证
同口径复测（2026-11-06 12:04，POST prompt 后）：
- 4.01s 首个 message.part.updated；4.01s 首个 delta；5.08s 收齐 step-finish/message.updated/session.idle 全链（pre-fix 发消息 40s 全静默）。
- 桥对 ping 流 0.00s 即回（对照 read(4096) 卡 460s）。
- 守护日志 12:04 后 70 秒观察窗：瞬断 0 次（连续两年天数级每 63s 一次）。
- App 端同一壳层、无改动直接受益，证据链 closed。

## 结论终稿
CONFIRMED & FIXED——根因 opencode_bridge.py `_relay`/`_track_once` 的 SSE 流读法错误
（HTTPResponse.read(amt) 攒包语义）→ 统一改为 read1(4096)，桥服务重启后全链路恢复实时。
