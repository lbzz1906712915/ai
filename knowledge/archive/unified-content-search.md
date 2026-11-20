---
name: 统一检索六源（已退役）
description: 统一检索口径（六源、排序、8000 字封顶、MCP 只回平铺副本）
aliases: 统一检索, search.all, 六源, 全局搜索, 搜索口径, 口语搜索
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



# 统一检索（六源）

<!-- claim: id=C-572dd2 kind=judgment since=2026-11-16 links=- -->
### 想一次拿到「这个项目/我自己怎么规定的、有什么组件和技能、工具怎么调」，调 `g…
想一次拿到「这个项目/我自己怎么规定的、有什么组件和技能、工具怎么调」，调 `guard_search_all`（`GET /v1/search/all`）。`/v1/search` 是联网搜索，两者别混。

<!-- claim: id=C-1fff25 kind=fact since=2026-11-16 links=- -->
## 两个口子，一份实现
| 口子 | 谁用 | 说明 |
| --- | --- | --- |
| `GET /v1/search/all`（MCP `guard_search_all`） | AI | 工具面，仅回环 |
| `GET /api/v1/search/all` | 开发文档 App 首页 | 管理面，走设备白名单 |

两者都调 `guard/search_all.py` 的 `search(q, perSource)`，不各写一份。

<!-- claim: id=C-33ceca kind=judgment since=2026-11-16 links=- -->
## 六源与固定组序
doc（Document/*.md）→ memory（knowledge，不含 archive/ 与 README）→ component（assets/components.json）→ skill（SKILL.md）→ api（assets/api-docs/*.md，按 `<!-- route: -->` 切块）→ tool（工具面能力清单）。

- 空白拆词，每个词都要出现（AND）；中文不分词，所以「字体 倍率」比整句更准。
- 单源至多 `perSource` 条（默认 3，1-10），避免一次塞满上下文。
- 每条只回命中的一段：`title`/`subtitle`/`snippet`/`body`（≤1200 字）/ `ref`。
- 单源坏了只写 `warnings`，其余五源照出。

<!-- claim: id=C-475b19 kind=judgment since=2026-11-16 links=- -->
## ref 是取全文的路
`docs.get(id)`、`memory.search(kind='doc', file=…)`、`components.get(name)`、`skill.get(name)`、`api_doc.get(module)`、`system.help`。命中段够用就别按 ref 摊全文。

<!-- claim: id=C-ab470d kind=judgment since=2026-11-16 links=- -->
## 不接入的东西
定时任务、设备状态、密钥、会话全文、任意文件系统：搜到即过期，或敏感/噪音大。要这些走各自的只读工具。

<!-- claim: id=C-23b634 kind=rule since=2026-11-16 links=C-3605db,C-80087f -->
## App 侧
首页只有搜索框，结果按来源插表头分组；组件先用本地 `FathomCatalog` 摆出来（断网也能搜），网络回来换成服务端结果；点组件进组件页（真样品），其余进 `DocSnippetScreen` 只渲染命中段。

**按类型精确查（2026-11-16 用户要求）**：`GET /v1/search/all` 与 `/api/v1/search/all` 新增 `source`，取值 `doc/memory/component/skill/api/tool`，逗号分隔可多选（`source=doc,skill`），也认中文标签（文档/记忆/组件/技能/接口文档/工具）和常见复数/别名（docs、skills、memories…）；省略＝六源全查。只跑点名的源，`searched` 回固定组序下的子集，`groups` 只出被点名的；未知类型不静默回空——工具面回 400 `INVALID_ARGUMENT` 并列出可选值，App 口回 400 `bad-source`。**Why:** AI 精确查找要先收范围省上下文；静默回空会把「类型写错」误判成「没有这条内容」。**How to apply:** 找记忆直接 `source=memory`、找组件 `source=component`、找用法 `source=api,tool`；新增源时同步 `SOURCES`/`LABELS`/`SOURCE_ALIASES`、两处口子参数说明与两份 openapi。

**多标签同时匹配（2026-11-16 用户要求）**：`GET /v1/search/all` 与 `/api/v1/search/all` 新增 `tags`，逗号/顿号分隔可给多个，命中项必须带齐全部标签（AND）；q 里写 `#标签` 与 `tags=` 等价且可混用（`q=按钮 #表单`）。标签只收窄，q 至少要有一个检索词，只给标签回 400（工具面 `INVALID_ARGUMENT`、App 口 `bad-tags`）；请求的标签在登记表里完全不存在时写入 `warnings`（「没有内容带这些标签」），不报错。标签登记在 `assets/search-tags.json`：`{"tags": {"<source>:<id>": [标签]}}`，id 口径 doc=板块 id、memory=记忆相对路径（含 .md）、component=英文组件名、skill=技能名、api=模块名、tool=能力 id；守护按 mtime+size 热读，改文件下一次检索即生效、不用重启，缺文件＝没有标签不影响检索。带标签过滤时各源先多取 4 倍再筛，避免被 `perSource` 截断。App 搜索框不显示 placeholder（用户要求），`#标签` 直接输在框里，请求前只对 q 做编码；本地组件兜底检索先剥掉 `#标签` 词。**Why:** 字面匹配搜不出语义，多标签交叉能把「哪些组件是表单类」这类选择一次收窄到目标；标签集中登记才不用给每个内容源改 schema。**How to apply:** 新增内容要能被标签筛到就把 key 补进 search-tags.json；给检索加过滤用 `tags`，别往内容正文里塞 `#标签` 当关键词。

**命中段必须有正文（2026-11-16 实测修）**：记忆文档普遍是「# 标题 + ## 若干节」，词只出现在 H1 时 `_best_section` 会挑到只有标题行的空段，App 片段页就只剩一行标题（例：搜「恒力石化」第二条只剩标题）。现在 `_best_section` 用 `_has_content()` 只拿有正文的段，全篇都只有标题才退到全文；文档侧 `documents.search` 早就跳过 `body.strip()` 为空的父标题。**Why:** 只给标题等于没给内容，还会让用户以为搜索坏了。**How to apply:** 改动检索取段逻辑时，任何来源回 `body` 前都要确认除标题行外还有正文；新增用例照 `test_title_only_hit_falls_back_to_section_with_content`。

**接口命中直接跳原生接口页（2026-11-16 用户要求）**：搜到的接口文档原先渲染成片段，与菜单「接口」页不一致，且正文被 1200 字截断。现在 `_api_hits` 每条额外回 `module`/`method`/`path`，接口 `body` 单条上限单独放宽到 `API_BODY_MAX=4000`（通用 `BODY_MAX=1200` 不动）；App 端 `DocHit.apiTarget` → `DevSection.Api(target)`，`ApiDocsScreen` 在清单到齐后展开模块并选中那条接口，正文仍取 `/api/v1/api-docs/md?method&path`（与 `api_doc.get(module)` 同一份），模块/接口解析不到就退模块页；侧边栏进「接口」不带 target，看总览。**Why:** 用户要的是「搜到的就是菜单里那页」且与 AI 能拿到的一致，截断片段两样都不满足。**How to apply:** 改接口命中字段时同步 App `parseGroups` 与 `ApiTarget`；接口正文长度只调 `API_BODY_MAX`，别动通用上限；App 里接口命中别再走 `DocSnippetScreen`。

**关联度排序与弱命中截断（2026-11-16 用户要求）**：六源统一用一套字段优先级算 `score`：标题就是检索词 40 > 标题包含 20 > 副标题 10 > 标签 6 > 片段 4 > 正文每处 1（至多 3）；各源按分从高到低回，搜「按钮」时标题是「按钮」的组件排第一，标题只含的其次。`perSource` 仍限条数；文档与记忆再用各自源分（段权重、记忆检索分）和统一关联度各砍一次弱命中：低于首条 40% 的不回（至少留 1 条）；关联度为 0（只命中不可见元数据，如组件 summary）的直接丢。**Why:** 只按词频排会把「正文顺带提一句」顶到标题命中前面，一次回 5 条挤占上下文。**How to apply:** 调权重改 `search_all.FIELD_WEIGHTS`；新增源要在 `_hit()` 传 `terms=` 才会算分；改阈值改 `STRONG_RATIO`，两处截断都靠它。

**总量封顶与噪音词（2026-11-16）**：一次检索的总长度按 8000 字封顶（有命中的源平分，每组至少留 1 条，从组尾裁），想看某源更多就 `source` 收窄；单字符的英文/数字词直接忽略——App 逐键输入拼音时 `hen l` 的 `l` 会命中所有英文标题。**Why:** 六源 × perSource=5 时单次曾到 55–75KB，AI 一次就吃掉大半上下文。**How to apply:** 改预算改 `search_all.TOTAL_CHARS`，改词规则改 `_drop_noise_terms`；MCP 工具清单在会话启动时缓存，新加的工具要新会话/重连 MCP 才出现在工具表里。

**MCP 只回一份（2026-11-16）**：工具面响应把 payload 同时放在 `data` 和顶层，MCP 桥原来原样透出，AI 每次读两遍；现由 `mcp_hub._compact` 去掉 `data`，只送平铺那份，搜「按钮」单次 20.9KB → 11.9KB。**Why:** 双份纯属白烧 token。**How to apply:** 改工具面响应结构时别指望 MCP 侧再压缩，体积以 `/api/v1` 裸 payload 为准。

**工具表缺 search.all 是 serve 连接过期（2026-11-16 实测）**：守护能力清单里早有 `search.all`（44 条），`python scripts/mcp_hub.py` 手工握手也能列出 `guard_search_all`，但正在跑的那轮会话工具表只有 38 条、调用报 Unknown tool——openocde serve 的 MCP 连接在启动时缓存了旧清单，新会话不刷新，只有 `POST http://127.0.0.1:8897/internal/serve/restart`（停 5 秒→重拉）后新进程重新握手才有。**Why:** 以前记的「新会话/重连 MCP 就出现」不准，实测新会话照样缺，白绕一圈。**How to apply:** 工具表里搜不到刚上线的能力，先 `pgrep -f 'opencode serve'` 看启动时间，早于代码改动就重启 serve，别改用别的只读工具凑合。

**口语化的检索词（2026-11-18 定）**：记忆源不再要求检索词整词字面出现——中文长词按二元组覆盖六成即算命中，问句里的填充字（的了吗呢怎么在哪之类）先剔掉；关联度打分同步用同一口径（字面命中优先，二元组只兜「换个说法」）。其余五源维持字面 AND。**Why:** 用户不会按标题原话提问，「跑飞了怎么办」「音乐播放页」这类问法此前一条记忆都搜不到，最该回的那条以关联度 0 被丢掉。**How to apply:** 改这块先看 `_mentions` 一处通吃闸门、命中段挑选与关联度打分三处调用，别在某一处单独放宽；新增源若也是自然语言形态，照记忆源接同一套，别复制份字面 AND。
