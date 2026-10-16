---
name: feedback-model-config-from-upstream
description: 模型参数以当前上游实测口径为准，Harness 与守护配置分开维护
type: feedback
scope: global
created: 2026-09-07
updated: 2026-10-10
---
配置模型参数前先查上游当前能力并用目标参数做最小实测，旧配置只作线索，不能把旧默认值当限制。Harness 的模型配置与守护/App/Goose 的模型配置各自维护，不能互相投影或回写；限时试用模型只用于验证，不进入长期默认配置。

**Why:** 旧默认值和已下架模型会造成截断、请求失败或升级后反复复活，且两端互相投影会覆盖用户修改。

**How to apply:** 先确认目标系统，再按该系统的正式设置入口修改；核对真实载荷和回包，不以配置字段名推断上游行为。
