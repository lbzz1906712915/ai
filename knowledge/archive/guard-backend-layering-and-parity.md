---
name: guard-backend-layering-and-parity（已退役）
description: 方寸后端分层范式（api 只做 HTTP、services 纯函数、ports 出站、workers 长任务，Python 之间不 subp
aliases: 后端分层, 重构, services ports, 分层范式
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-6c6f17 kind=fact since=2026-11-15 links=- -->
### 方寸后端的分层范式（2026-11-15 落地）
**方寸后端的分层范式（2026-11-15 落地）**：`api/<域>.py` 只做 HTTP 面（入参、响应映射），`services/` 是纯业务函数（不读 argv、不 print），`ports/` 统一出站适配（行情抓取、adb、隧道、LLM 各一个 adapter，httpx 取代 curl 子进程），`workers/` 放长跑线程。Python 之间不再起 subprocess，剩下的外部进程只有 adb、gradle、node、frpc 这类真外部工具。能力契约单一来源：能力清单派生路由、自述与 OpenAPI，不再四份手写字符串互相比对。

<!-- claim: id=C-a48081 kind=judgment since=2026-11-16 links=- -->
### 不引 Web 框架是现状边界
**不引 Web 框架是现状边界**：计划书里写的 FastAPI 最终没有落地，实际是标准库 `http.server` 加自建分层；这台机器上没有 pydantic，暂时按"不新增依赖"处理。验收按落地形态看，不按计划书里的框架名卡。

<!-- claim: id=C-901a85 kind=rule since=2026-11-15 links=- -->
### 重写口径
**重写口径**：抓取与组织方式可以整段推翻重做，计算结果的口径不许顺手改。口径敏感的脚本只换外壳（argv、print 换掉，函数体原样搬），用 golden 快照逐字段对拍；对拍不过就是重写写坏了，不是口径该改。

**Why:** 用户 2026-11-15 的原话是"以最终的需求为准，如果有更好的方案直接采纳"，同时要求"抓取方式可以改、结论口径不许改"——行情与决策类输出只描述状态、不给买卖指令，口径漂了整套分析就不能用。计划书与落地分叉过一次（FastAPI → 标准库），按文档验收会误判。

**How to apply:** 加能力先在 `services/` 写纯函数、再由 `api/` 包一层 HTTP，出站一律走 `ports/`，不要在 handler 里现写 http_get 或 subprocess；重构计算类脚本前先录 golden，搬完逐字段对拍；引用改造进度时看代码与提交，不看计划书的阶段名。

<!-- claim: id=C-55c123 kind=rule since=2026-11-19 links=- -->
### 能力层与坞位配置解耦（2026-11-19 定）
**能力层与坞位配置解耦（2026-11-19 定）**：`tools.py` 按业务域拆包、dispatch 改注册表，保活/重启/adb 密钥从 `schedule.py` 拆回设备模块，并加导入方向测试（`services`/`ports` 不得反向 import `tools`/`control`）。能力定义只留一个来源：某个功能算不算核心、进不进首页坞、分组与排序属于可热更配置，不能写死在 `tool_manifest.py` 里跟随后端发布；后端只保留 endpoint 登记。用户原话目标是「把散乱的功能模块或插件服务做成系统的能力」——拆包只是实现，能力层才是定义。

**Why:** 核心坞构成由后端代码决定时，调一个坞位就要改代码、重启守护，等于把产品配置锁进发布包；`tools.py` 2679 行、41 条 if/elif 也是同一个病。

**How to apply:** 新增能力先想清「能力是什么、参数、副作用、谁能用」，再落到独立模块与 endpoint 登记；调整首页坞/分组/排序只改热更配置，不改代码。
