---
name: feedback-reply-style-and-artifact-paths
description: 回复用大白话只说有用信息不复述已有文本；临时文件放 ~/AI/.tmp/，成品默认放 ~/AI/output/
type: feedback
scope: global
created: 2026-11-05
updated: 2026-11-05
---
用最简单的大白话回答，只说有用信息，不复述用户已有文本。解释问题时说明发生了什么、为什么、是否解决。面向普通用户的展示内容避免专业术语。

文件落点约定：临时文件（脚本草稿、调试输出、缓存）统一放 `~/AI/.tmp/`；成品交付文件默认放 `~/AI/output/` 下，用户指定路径除外。

**Why:** 冗长复述和散落的临时文件都会稀释注意力、污染工作区。

**How to apply:** 回答前先想"这句有没有新信息"；动手前先确认产物属于临时还是交付，按上述目录落盘。
