---
name: user-system-boundaries
description: 主力 CLI 边界要清楚（PI 已删、待换 OpenCode），配置与运行时边界要清楚，第三方能力不直接改安装产物
type: user
scope: global
created: 2026-10-10
updated: 2026-11-05
---
DeepSeek Harness（2026-10-29）与 PI coding agent（2026-11-05，连根删除见 `ai-asset-single-source`）均已被用户删除；当前桌面主力是 TRAE，用户计划后续引入支持更好的 CLI（OpenCode）替代 PI。模型库（额度页数据源）由守护侧 `~/.guard/models.db` 单独维护，不与任何 agent 的模型配置互相投影或回写。

配置与 secret 由受管服务保存，客户端连接地址动态发现，不写死运行时地址。第三方插件优先走正式设置或外围适配，不直接改安装包或插件源码；密钥只记录存放位置，不写进记忆。

**Why:** Harness 是历史主力，其模型分组、agent 预设与安装树都已随产品删除；留着旧边界会让 agent 去找不存在的入口。

**How to apply:** 涉及模型、分组、agent 预设时看守护侧模型库与当前 agent 配置两条线，不复活 Harness/PI 的安装路径与预设入口。
