---
name: reimb-doc-format
description: 报销用途说明的固定版式与生成脚本位置，用户要求以后报销统一照这个格式
type: feedback
scope: global
layer: active
created: 2026-12-17
updated: 2026-12-17
---

<!-- claim: id=C-235c43 kind=judgment since=2026-12-17 links=- -->
### 报销说明固定版式
**报销说明固定版式**：标题「发票报销用途说明」、副题（课题／报销人／日期）、一、用途说明一段带合计、二、明细表（序、项目、金额、用途一句话、日期）、三、票据每笔一页贴截图并标日期与订单号／交易号或发票号；不写备注、不设签字栏，文件落 `output/reimb/`。

<!-- claim: id=C-26fbf7 kind=judgment since=2026-12-17 links=- -->
### 出文档就用这份脚本
**出文档就用这份脚本**：`output/reimb/make_reimburse.py` 改 ITEMS 表与 SUMMARY 即出新文档；手机截图按高度 18.5cm 一页一张，PDF 发票先用 sips 渲成图再按宽度贴。

**Why:** 2026-12-17 用户逐条收紧这份文档：用途只写一句，表里写过的用途不在票据下重复，备注与签字栏都不要，并明说以后报销都走这个格式。

**How to apply:** 先抄脚本与同目录的票据图，替换成新的 ITEMS 数据和截图，金额、订单号照截图原样落，合计写进用途说明，生成后核一遍图片数与金额。

