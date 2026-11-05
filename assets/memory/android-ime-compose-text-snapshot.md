---
name: android-ime-compose-text-snapshot
description: WebView 发送时要处理输入法组合态，避免发送旧文本或清空未上屏内容
type: project
scope: global
created: 2026-09-08
updated: 2026-10-10
---
拼音组合态、语音识别等异步输入尚未完成上屏时，网页读取到的 value 可能是旧快照；发送后立即整体清空又会抹掉随后上屏的内容。发送逻辑要先处理当前组合态，再发送和清空，并让输入法退出组合状态。

**Why:** 该问题在不同输入法和语音输入中重复出现，表现为发出旧内容、首字被截断或发送后又冒出文字。

**How to apply:** 再遇输入偶发丢失先查 IME composition 时序，不要先归因于网络；在真机上验证发送、清空和回填顺序。
