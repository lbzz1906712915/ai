---
name: doc-content-manifest-deleted
description: 接口内容清单与功能模块完全重复，已弃用删除；查接口改走 /help 逐级下钻
type: feedback
scope: global
created: 2026-11-25
updated: 2026-11-25
---

<!-- claim: id=C-d5fb2a kind=judgment since=2026-11-25 links=- -->
### 接口内容清单已弃用：与功能模块 100% 重复，整份删除
接口内容清单（原 `_内容清单.md`，已删）的说明文字与功能模块里的 purpose 是同一份字符串，用户判定重复后要求删掉，连生成它的代码一并移除。现在查接口走 `/help` 一级菜单 → `/help?module=X` 该组路由与参数 → `/v1/api-doc/{module}` 正文。

**Why:** 用户先问「不就也就是说内容清单和功能模块是重复的吗」，确认完全重复后拍板删除，依据是「接口前面不是有一个接口目录吗 AI可以自己查」——宁可少一份生成物，也不要两处事实。

**How to apply:** 不要再重建接口清单类生成物；缺字段就补功能模块正文，别恢复第二个接口入口。

