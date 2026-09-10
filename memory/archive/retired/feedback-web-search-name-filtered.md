---
name: feedback-web-search-name-filtered
description: 模型"看不到 web_search 工具"时先怀疑上游网关按名字过滤保留名，改名探针一验即实锤
type: feedback
scope: global
created: 2026-09-09
updated: 2026-09-10
---

会话里 web_search"缺失"的排查结论：请求头里有该工具、适配器不过滤、schema 标准都没问题——最后实锤是 b.ai 上游网关按**名字**把 web_search 丢了（疑似保留名）：同一请求带 glob+web_search 模型只见 glob，把名字改成 web_search_probe 后立即可见。

**Why:** 2026-09-09 排查"会话为什么没有 Web Search"，逐层排除本地配置/预设/适配器/请求头后靠改名探针定案。
**How to apply:** 工具"消失"类问题按证据链走：会话请求头 → 适配器 toolsOf → 上游改名探针；上游网关按名过滤时本地配置无解，别反复改配置。

**终案（2026-09-09，用户定）：** 真正"模型自带"的 Web Search 是 Messages API 的**服务端工具**（`{"type":"web_search_20250305"}`，搜索由服务商服务端执行），DSH 的 web_search 插件只是客户端壳。用户要求放弃改插件/Harness 代码路线：改名补丁全部撤销（tool-web+client-ui-tool 均用 npm 原包覆盖，md5 校验逐字节一致），补丁脚本已删除。搜索后端定 DeepSeek 官方：`web-search-deepseek.baseURL = https://api.deepseek.com/anthropic/v1` + `DEEPSEEK_API_KEY`，实测 200 且真实执行搜索。教训：`web-search-deepseek` 块此前漏配 baseURL，提供方回退官方端点但发的是 META key，401 假象——搜索端点与聊天端点相互独立。

**残留事实（探针实测）：** b.ai 仍按名过滤 web_search（改名探针：仅文本无调用）；meta(gpt-5.6-luna) 和 DeepSeek 官方都正常发起 web_search 调用。即在 b.ai 聊天模型下 web_search 工具照样不可见，换 meta/官方模型才显示——这是网关行为，非本地配置可解。`web_fetch` 不被过滤。
