---
name: dsh-memory-recall-architecture
description: 记忆文件是唯一真相源，系统负责确定性检索和注入，避免依赖 agent 自觉
type: reference
scope: global
created: 2026-09-06
updated: 2026-10-10
---
长期记忆采用“索引只放指针、事实各自成文档”的结构。系统按用户输入确定性检索相关记忆，并在需要时注入 persona；普通回答不应依赖 agent 自己记得先读索引。工具接口和实时状态仍以服务自描述为准，不复制进记忆。

记忆整理时只保留已确认、可跨任务复用且无法由代码或接口直接提供的事实；完成的项目状态、临时排查过程和接口清单应退出激活记忆。
