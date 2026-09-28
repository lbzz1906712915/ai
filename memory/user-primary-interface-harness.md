---
name: user-primary-interface-harness
description: 用户主打用 Harness 而不是 Goose；模型与供应商配置统一通过守护 upsert 写入并自动投影到两端
type: user
scope: global
created: 2026-09-27
updated: 2026-09-27
---

用户日常使用的是 Harness（DeepSeek Harness Web GUI，本机 3080），不是 Goose。Goose 只是某些场景下的备用/底层执行通道，不是用户界面层；提到"模型配置"或"工具配置"默认指 Harness 看到的视图。

**配置写入口是守护工具面，所有模型/供应商/参数都从这里走，不要直接改本地文件：**
- 模型清单 + 参数：`POST http://127.0.0.1:8888/api/v1/harness/models/upsert`，写库→同时投影到 Harness `~/.dsh/settings.yaml` 与 Goose `ai/GOOSE/config/custom_providers/*.json`。
- 启停开关：`POST /api/v1/harness/models/toggle`，库里没有的模型要先 upsert。
- 删除：`POST /api/v1/harness/models/remove`，默认模型与每组最后一个启用模型不能删（要先关掉再删）。
- 删改后 Goose 由守护自动重启重读。

**Why:** Harness 与 Goose 是同一份真相（`~/.dsh/models.db`）的双投影，配置只有一份；手改任一端的本地文件都会被守护的 `_absorb` "配置赢"机制吸收回旧值。2026-09-07 已出过这类回归：b.ai 四个模型的 maxTokens 一直锁在当初配的 8192 而非上游实测的 131072。

**How to apply:** 改模型前先实测上游（列元数据 + 最小请求验参数），用 upsert 写入；不要 edit settings.yaml、不要 edit Goose 端 JSON、不要 sqlite 改 models.db。验证步骤固定：upsert 后查 `GET /api/v1/harness/models` 看投影、再查 `sqlite3 ~/.dsh/models.db "SELECT * FROM models WHERE model_id=…"` 看库，最后 grep 一下 settings.yaml 对应段是否同步——三条对得上才算落定。