---
name: user-storage-and-runtime-boundaries
description: 用户偏好统一受管的配置存档、动态发现连接地址和不改第三方插件源码
 type: user
scope: global
created: 2026-09-06
updated: 2026-09-06
---
用户偏好由守护程序统一管理配置与 secret 存档，调用方只通过工具服务的分类接口读写，不在项目中散落配置文件或明文密钥；Android APP 的连接地址应从守护发现服务动态获取，局域网桥接与公网隧道由守护程序管理，禁止在 APP 中写死运行时地址。涉及第三方插件时优先使用正式设置或外围接入，不直接修改插件源码。

**How to apply:** 只保存抽象配置规则，不写入任何 API Key、令牌或设备密钥；跨运行时先查发现服务，插件能力用适配层接入，保留上游可升级性。
