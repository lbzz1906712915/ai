---
name: feedback-probe-tools-must-be-verified
description: 子 agent 的执行自述不能当证据，必须用可核验产物复现
type: feedback
scope: global
created: 2026-10-04
updated: 2026-10-10
---
子 agent 可能没有 bash、文件或网络工具，返回的“已执行、已读取、已修复”不能直接采信。只有接口原始响应、文件原文、命令输出或可重复的测试结果才算执行证据；主会话应在写方案或改数据前自行最小复现。

**Why:** 最终文本不包含完整工具调用，曾出现看似完整但实际零请求的伪进度。

**How to apply:** 派探针先验证工具能力；真实执行由主会话完成，无法核验就明确报告缺口。
