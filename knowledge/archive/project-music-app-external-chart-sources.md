---
name: project-music-app-external-chart-sources（已退役）
description: 音乐 App 外部权威榜的可落地数据源实测——Circle 官网 JSON 接口、Billboard Japan Hot 100 表格、Bi
aliases: 音乐榜单, Circle, Billboard, 外部榜
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-dc46f8 kind=judgment since=2026-11-12 links=- -->
### 音乐 App 除网易云站内榜单外，要上 Circle / Billboard J…
音乐 App 除网易云站内榜单外，要上 Circle / Billboard Japan / Apple Music / Spotify 这类站外权威榜时，2026-11-12 实测过四条可用直连数据源：

<!-- claim: id=C-c68713 kind=judgment since=2026-11-13 links=- -->
### Circle Chart（韩国）
- **Circle Chart（韩国）**：官网有隐藏 JSON 接口 `POST https://circlechart.kr/data/api/chart/onoff`，参数 `nationGbn / serviceGbn / termGbn / hitYear / targetTime / yearTime / curUrl`；返回 `List` 含 `SONG_NAME`、`ARTIST_NAME`、`ALBUM_NAME`、`SERVICE_RANKING`、`RankStatus`。用站内 `page_chart/onoff.circle?serviceGbn=ALL` 页面里的同名 ajax 调用反推参数即可。
- **Billboard Japan Hot 100**：`https://www.billboard-japan.com/charts/detail?a=hot100`（不是 `/charts/hot-100/日期`，那个 404）。表格在单个 `<table>` 里，标题取 `class="musuc_title"`，艺人取 `class="artist_name"`，实测 100 行。
- **Apple Music**：官方 RSS `https://rss.marketingtools.apple.com/api/v2/{cc}/music/most-played/{50|100}/songs.json`，字段 `name` / `artistName` / `artworkUrl100` / `url`，免 key 可用。国家码任意换，2026-11-13 实测 `es`（西班牙）/`mx`（墨西哥）都返回 200、Top canciones 50 首，西语曲目在网易云基本都能反查到 songId。
- **Billboard Global 200**：`https://www.billboard.com/charts/billboard-global-200/`，整页 HTML 约 5MB、200 行。按 `o-chart-results-list-row-container` 切行，歌名取 `<h3 id="title-of-a-story">`，艺人取紧跟其后 `class=" c-label a-no-trucate …"` 的 `<span>`（里面套 `<a>`，要去标签并解 `&amp;`/`&#039;`）。
- **Spotify**：没有免 key 官方接口；可从 `https://kworb.net/spotify/country/{cc}_daily.html` 解析表格（`<td class="text mp">` 内是「艺人 - 歌名」，附 Spotify trackId）。

<!-- claim: id=C-17e986 kind=rule since=2026-11-12 links=- -->
### 关键约束
**关键约束**：App 的音源只认 `platform=wy` 的网易云 songId，站外榜给的是「歌名 + 艺人」，必须再走网易云搜索接口反查 songId 才能播放；实测 Circle 的 NEON/A2O、Billboard Japan 的 Emotion/Aぇ! group 都能搜到对应曲目。

<!-- claim: id=C-fe2b15 kind=judgment since=2026-11-12 links=- -->
### 反查接口与匹配口径（2026-11-12 实测落地）
**反查接口与匹配口径（2026-11-12 实测落地）**：

<!-- claim: id=C-3f3de8 kind=rule since=2026-11-12 links=- -->
### 搜索端点用 `https
- 搜索端点用 `https://music.163.com/api/cloudsearch/pc?s=&type=1&limit=10&offset=0`。web 端点 `api/search/get/web` 连打会回 `{"code":405}`（操作频繁），cloudsearch 连打 25/25 正常，返回字段是 `ar[] / al / dt / id / name`（不是 web 端的 `artists / album / duration`）。
- 反查请求单独走一路节流（120ms 间隔），不并进站内 `get()` 的 405 冷却逻辑，否则一处被限流整站搜索都瘫。
- 匹配打分：先 NFKD 分解并去掉组合记号，再剥掉 `(feat. …)` 后缀。歌名完全一致 60、包含关系 30；艺人按 `, / 、 &` 拆段，全中 40、命中一段 20。总分 ≥55 才算命中，防止同名歌被错认。
- 归一化必须做 NFKD：网易云返回的日文是分解形式（「た」=U+305F+U+3099），不做就跟官网原字比不上。
- 命中率实测（前 50 首）：Apple 50/50、Billboard Japan 48/50、Circle KR 42/50，单次搜索约 250ms。搜不到的（韩国榜尤多，如 RESCENE、ILLIT 韩文原名）就如实提示无版权，不静默跳过。

<!-- claim: id=C-e29303 kind=judgment since=2026-11-12 links=- -->
### 真机验证结论
**真机验证结论**：三榜在手机端都能拉到 50 条并渲染（Circle 首次 40–50 秒、Billboard Japan 约 3 秒、Apple 约 23 秒，慢的是官网本身），点播站外曲目能反查到网易云 songId 并由现有 3 个音源正常播放。

<!-- claim: id=C-d15ec0 kind=judgment since=2026-11-13 links=C-e03df6 -->
### 已上线范围（2026-11-13 定稿）
**已上线范围（2026-11-13 定稿）**：只接 `ext:circle`（韩国）与 `ext:apple_es`（西班牙）。Billboard Japan、Billboard Global 200、Apple 美国/墨西哥均已撤——同国家/同语种已有更权威的榜，避免同批歌反复出现。Spotify 未接——无免 key 官方接口，kworb 有改版与合规风险。

<!-- claim: id=C-992ab3 kind=judgment since=2026-11-12 links=- -->
### GitHub 上可参考的现成项目
GitHub 上可参考的现成项目：`max-jang/korea-music-chart-api`（Java，Melon/Genie/Vibe/Bugs TOP100）、`hyunchel/mochart`（Python，melon/naver/mnet/gaon/oricon）、`guoguo12/billboard-charts`（Python，billboard.com 全榜种）、`aoaibiz/chartscope`（TypeScript，Cloudflare Worker 读 Billboard JAPAN Hot 100）、`kelvingakuo/fycharts`（Python，Spotify Charts 200/Viral 50 非官方 API）。这些多是各站点爬虫，不能直接当数据源用，但解析口径可抄。

**Why:** 站内没有官方榜歌单时，直连官网/RSS 是最省事的路线，比自建爬虫服务成本低得多；但「能取到榜」不等于「能播放」，中间缺一次 id 映射，这是最容易漏的一步。

**How to apply:** 要加站外榜，先按上面的接口实测能不能取到，再确认曲目能映射回网易云 songId；GitHub 项目只当解析参考，不要把第三方爬虫库直接接进 App。
