# open-websearch（Open Web Search MCP）核验（2026-11-08 10:5x）

用户在网上看到的"免费的 Open Web Search MCP"，核对结果如下。

## 是什么

- 仓库/包名：**`Aas-ee/open-websearch`**，npm 包 `open-websearch`，最新版 **2.2.0**（发布于 2026-09-28），仓库最近推送 2026-10-08，仍活跃。
- 许可 **Apache-2.0**（可自由内置），**1,900 star / 190 fork / 15 open issues**，npm 月下载 **约 36,000**，被 3 个包依赖，TypeScript 实现，解包约 720 KB。
- 定位（README 原文）：*"现已同时提供 MCP server、CLI 和本地 daemon……用于联网搜索与内容抓取，**无需 API 密钥**"*。
- 免费原理：**不接付费搜索 API，直接爬公共搜索引擎的结果页**（jsdom + cheerio + axios 解析），所以没有额度概念，代价是稳定性取决于对方是否反爬。
- 依赖里有 `@modelcontextprotocol/sdk`（MCP）、`express`+`cors`（HTTP 模式）、`koffi`（原生 FFI）、`request-filtering-agent`+`ipaddr.js`（SSRF/内网地址防护）、`@mozilla/readability`（正文抽取）。有专门的 `url-safety`、`redirect-safety`、`browser-path-guard` 测试，安全设计不是随手写的。

## 能力面

- 搜索引擎（README 与测试脚本里出现过的）：bing、baidu、sogou、360(so.com 系)、duckduckgo、brave、startpage、google、csdn、juejin、hackernews、modelscope 等；用 `DEFAULT_SEARCH_ENGINE` + `ALLOWED_SEARCH_ENGINES` 控制；`SEARCH_MODE` 可切是否走 Playwright 浏览器渲染。
- 除搜索外还带**内容抓取工具**：`fetch_web`（readability 抽正文）、`fetch_csdn`、`fetch_juejin`、`fetch_github`、`fetch_linuxdo`，工具名可用 `MCP_TOOL_*` 环境变量改。
- 可选：`USE_PROXY` / `PROXY_URL` 挂代理；Playwright 相关 `PLAYWRIGHT_*` 变量决定用系统 Chrome/无头/远程 CDP。（README 顶部有代理厂商赞助位，纯商业，不影响开源功能。）

## 本机可用性实测（决定它到底能不能用）

它爬的是公开结果页，所以**必须逐引擎实测**。本机 curl（UA 伪装，10s 超时）：

| 引擎结果页 | 状态 | 判定 |
|---|---|---|
| `cn.bing.com/search` | **200** | 可用，首选 |
| `www.bing.com/search` | 302 | 跳 cn.bing，可用 |
| `www.baidu.com/s` | 302 | 需跟随跳转，可用 |
| `www.sogou.com/web` | 302 | 需跟随跳转 |
| `www.so.com/s`（360） | **200** | 可用 |
| `quark.sm.cn/s` | **200** | 可用 |
| `html.duckduckgo.com` / `lite.duckduckgo.com` | **000 不通** | 不可用 |
| `search.brave.com` | **000 不通** | 不可用 |

结论：**能跑，但必须把引擎锁在国内可达的那几个上**（bing-cn / 360 / quark / 百度 / 搜狗），`duckduckgo`、`brave` 这类默认引擎在你当前网络面里直接连不上。这也意味着结果质量取决于这些站对"脚本抓取"的容忍度，随时可能变。

## 与 OpenCode 内置 websearch 的关系

- 它**不能**替掉内置 `websearch` 服务商（内置只认 Exa/Firecrawl/Parallel/Tavily/TinyFish 五家），只能作为**一个 MCP 工具**出现，工具名类似 `web_search` / `fetch_web`。
- 用法两种：① stdio 模式，`npx open-websearch`（或 `MODE=stdio`），直接进 `opencode.json` 的 `mcp` 段；② HTTP 模式 `open-websearch serve`（express 起本地端口），再按 remote MCP 连。
- 对你这套架构的额外好处：Mac 上起一个 HTTP 模式的 daemon，守护 hub 与手机 App 端都能共用这一个搜索口，符合"MCP 是唯一入口"的约束。

## 实测跑通（本机 CLI，npx 免安装）

```
node v26.13.0 / npm 11.20.0
npx -y open-websearch@2.2.0 status --json      # 正常打印引擎/代理/Playwright 配置，默认 daemon 端口 3210
npx -y open-websearch@2.2.0 search "<查询>" --engine <e> --limit 5 --json
```

查询：`百炼 联网搜索 MCP 免费 2000 次`

| 引擎 | 结果 | 说明 |
|---|---|---|
| `bing`（默认走 cn.bing，REQUEST 模式，不需要浏览器） | 返回 5 条，**但中文长查询严重跑题**（给出阿里云首页/1688/阿里盘这种站点级结果） | 结构化 JSON 正常，`partialFailures: []` |
| `baidu` | 返回 3 条，**相关**：命中"模型上下文协议(MCP)-百炼帮助中心"等 | 坑：URL 是 `baidu.com/link?url=…` 跳转链，要正文得再解一层重定向 |
| `sogou` | **0 条** | 反爬/需要 cookie，实测拿不到 |

所以"免费"是真的：**全程无 API key、无额度、本地直连公开结果页**。代价也是真的：结果质量随站点反爬策略浮动，引擎要挑（当前网络面下 **baidu 最可用**，bing 适合英文/短词，sogou 直接给空；duckduckgo/brave 本机连不上）。

## 结论与建议

- **值得装**：Apache-2.0、1.9k star、活跃维护、有 SSRF 防护与 URL 安全测试，不是野鸡项目；它解决的正是你当前"内置 websearch 没有服务商"的痛点，而且一分钱不花。
- **它替代不了内置 `websearch`**，只能作为 MCP 工具（`web_search` + `fetch_web`）出现在工具清单里，用法上没区别。
- 接入形态选 **本地 daemon（HTTP）模式**：`open-websearch serve` 常驻 3210 端口，OpenCode 走 remote MCP 连它，守护与手机 App 端也能共用这一个搜索口，符合"MCP 是唯一入口"。stdio 模式每次冷启动，且 CLI/daemon 会优先复用同一个进程。
- 默认引擎写死 `baidu`，`ALLOWED_SEARCH_ENGINES` 只放开 `baidu,bing`，避免我去选 duckduckgo/sogou 这类拿不到结果的。
- 定位是"免费够用"：如果哪天它因反爬连续失效，兜底还是百炼那 2,000 次免费额度（29 元/千次）。

## 服务器是谁的？能不能自己部署

**服务器就是这份开源代码本身，不是站点提供的**。作者同时给了三个运行面（仓库根目录实测存在 `Dockerfile`、`docker-compose.yml`、`.github/workflows/docker.yml`）：

| 形态 | 命令 | 端口 | 说明 |
|---|---|---|---|
| MCP stdio | `npx open-websearch@latest`（`MODE=stdio`） | 无（进程管道） | OpenCode/TRAE 直接拉起，冷启动每次都跑一遍 |
| 本地 daemon | `open-websearch serve`（`status` 查状态） | **127.0.0.1:3210**（实测默认） | CLI 与 action commands 会优先复用这个常驻进程，省冷启动 |
| HTTP/SSE MCP | `PORT=3000` + `ENABLE_CORS`/`CORS_ORIGIN` | 3000 | 配置里写的 `baseUrl: http://localhost:3000/mcp` |
| Docker | `docker run -d --name web-search -p 3000:3000 -e ENABLE_CORS=true -e CORS_ORIGIN='*' ghcr.io/aas-ee/open-web-search:latest` | 3000 | 镜像由作者的 GitHub Actions 自动构建发布 |

README 明写："**无需 API 密钥或身份验证**" —— 这既是它免费的原因，也是它的风险：**服务本身零鉴权**，一旦绑到 `0.0.0.0` 或挂进 frp 公网端口，等于任何人可以借你这台机器爬搜索引擎（外带你的出口 IP）。仓库里有 `request-filtering-agent` + `ipaddr.js` 挡内网 SSRF，但挡不住"外人白用你的服务"。所以只绑 `127.0.0.1`；要给手机共用，得自己加一层 token 反代，或让守护在 Mac 侧统一鉴权后再转发。

"站点托管版"确实有两个，但都不是作者自建的服务端，只是把同一份代码挂在别人平台上跑：魔搭 ModelScope `modelscope.cn/mcp/servers/Aasee1/open-webSearch`、Smithery `smithery.ai/server/@Aas-ee/open-websearch`。用托管版=你的搜索出口变成别人的 IP，稳定性和限额都不归你控，中文引擎的可达性反而更差。**建议自建，不要托管。**

本机部署条件：node v26.13.0 可直接 `npx` 跑通（已实测）；本机**没有 Docker CLI**，所以走 Docker 还得先装 Docker Desktop——没必要，`serve` 模式就够。

关键环境变量：`DEFAULT_SEARCH_ENGINE=baidu`、`ALLOWED_SEARCH_ENGINES=baidu,bing`（把 duckduckgo/brave/sogou 这些本机不通或给空结果的关掉）、`SEARCH_MODE`（`request`/`playwright`/`auto`，目前只对 Bing 生效；`playwright` 模式需要本机有 Chromium/Chrome，`auto` 会自动降级）。

## 托管入口现在都不可用（实测）

- **Smithery**：`https://smithery.ai/server/@Aas-ee/open-websearch` 返回 **404**，且页面公告写明 **2026-10-31 起 Smithery 关停 MCP Proxy 与托管连接服务**，只保留公共目录（`run.tools` / `server.smithery.ai` 的 URL 全部失效）。→ 这条托管路已经死了。
- **魔搭 ModelScope**：`modelscope.cn/mcp/servers/Aasee1/open-webSearch` 页面元数据里 `Hosted: true`，但 **`DeployedUrl` 是空串**（`DeployList: null`）——也就是**当前没有可调用的云端实例地址**，要登录魔搭自己点部署才可能拿到。所以"作者那边提供现成服务、你能直接用"这个理解不成立：**作者只发布代码（npm 包 + Docker 镜像），没有自建在线服务**。

推论：**只剩本地部署这一条路**，而它其实不麻烦——`npx open-websearch@2.2.0` 已在本机跑通，升级用 `@latest` 自动取最新（包仅 720 KB + 13 个依赖，无数据库无迁移），全局装的话 `npm update -g open-websearch` 一条命令。

速度方向要反过来理解：搜索是服务端去爬百度/必应，**成败取决于出口 IP**。本机在国内 → 百度/360/quark 直连实测可用；换成海外托管实例爬百度，会被风控返空或触发验证码。所以慢和不可靠的风险在托管端，不在本地。

