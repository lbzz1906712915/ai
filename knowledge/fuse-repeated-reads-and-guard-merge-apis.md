---
name: fuse-repeated-reads-and-guard-merge-apis
description: 熔断要覆盖同文件反复读；接口重复就合并、不用就删
aliases: 熔断, 反复读, 接口合并, 写入自带查重
type: feedback
scope: global
created: 2026-11-22
updated: 2026-11-22
---

<!-- claim: id=C-fe8543 kind=judgment since=2026-11-22 links=- -->
### 熔断按重复特征拦；接口重复就合并、不用就删
熔断要能识别「同一文件/同一目标被反复读取」这类打转特征，而不只是调用次数；接口层面：功能重复的两个接口只留一个，没人用的接口直接删掉，写类接口自带查重与校验，不再单独先查后写。

**Why:** 用户多次反馈「随便一个小改动几百轮工具调用」「这次是我主动中断的，并没有熔断」，并拍板「Memory search 和 Search All 功能重复只保留一个，未用到的几个接口直接删掉」「记忆写入时就应该自动查重，而不是写入前查一次」。

**How to apply:** 改熔断先看有没有重复读取维度；设计接口先合并同类，别为了兼容留着没人用的。

