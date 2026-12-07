---
name: user-thirdparty-model-minimal-blast-radius
description: 接第三方模型只改该 provider 一条链路，不动 hosts/默认模型等全局设置；上游故障先等它修
aliases: 影响面最小, 别搞坏其他地方, 接入模型, 转发口, hosts, 全局设置
type: user
scope: global
created: 2026-12-08
updated: 2026-12-08
---

<!-- claim: id=C-5c0fc6 kind=judgment since=2026-12-08 links=- -->
### 接第三方模型只许动这一条链路，不改全局
接入新模型/新供应商时，改动只能落在该 provider 自己这一条线上，不许动系统级设置（改 hosts、改默认解析、换默认模型、碰其他 provider）。上游自己坏（证书过期、节点失效）先不动等它恢复，可选的兜底只做单绑回环的转发口。

**Why:** 用户原话「不要因为这个模型把我其他地方搞坏了，我不接受这种」「尽量把影响压到最小，只要能够使用这个模型就行了」「最安全的做法是什么，我只是想要使用这个模型而已」——为 TOKENHUB 换边缘的两条路（改 hosts、钉 IP）都被否，最后只用了只服务 tokenhub 的本机转发口。

**How to apply:** 给方案先报影响面与回滚方式；能等上游修就等，别为单个模型引入全局改动。

