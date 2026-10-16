---
name: user-system-boundaries
description: 用户主要使用 Harness，配置与运行时边界要清楚，第三方能力不直接改安装产物
type: user
scope: global
created: 2026-10-10
updated: 2026-10-10
---
用户主要使用 DeepSeek Harness；Harness 自己的模型、分组和 agent 预设与守护/App/Goose 的模型库分开维护，不能互相投影或回写。用户只使用「狗蛋」agent preset，修改默认值要走正式设置入口并核验运行结果。

配置与 secret 由受管服务保存，客户端连接地址动态发现，不写死运行时地址。第三方插件优先走正式设置或外围适配，不直接改安装包或插件源码；密钥只记录存放位置，不写进记忆。
