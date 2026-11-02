---
name: user-system-boundaries
description: 主要使用 PI，配置与运行时边界要清楚，第三方能力不直接改安装产物
type: user
scope: global
created: 2026-10-10
updated: 2026-10-29
---
DeepSeek Harness 已由用户删除（2026-10-29），当前主力 agent 是 PI：配置在 `~/AI/agents/pi`，技能与记忆在 `~/AI` 资产仓库。模型库（额度页数据源）由守护侧 `~/.guard/models.db` 单独维护，不与 PI 的 `models.json` 互相投影或回写。

配置与 secret 由受管服务保存，客户端连接地址动态发现，不写死运行时地址。第三方插件优先走正式设置或外围适配，不直接改安装包或插件源码；密钥只记录存放位置，不写进记忆。

**Why:** Harness 是历史主力，其模型分组、agent 预设与安装树都已随产品删除；留着旧边界会让 agent 去找不存在的入口。

**How to apply:** 涉及模型、分组、agent 预设时看守护侧模型库与 PI 配置两条线，不复活 Harness 的安装路径与预设入口。
