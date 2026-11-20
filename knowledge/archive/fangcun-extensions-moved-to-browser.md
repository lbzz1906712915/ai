---
name: 方寸 H5 扩展搬到浏览器「应用」栏（已退役）
description: 方寸 H5 扩展整体迁进浏览器「应用」栏（书签下方折叠栏）：清单走守护 /api/v1/h5/tools、离线落 filesDir/h5、卡
aliases: 方寸扩展, 应用栏, H5 扩展, h5 应用, 扩展搬家, 浏览器应用
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



# 方寸 H5 扩展搬到浏览器「应用」栏（2026-11-18 用户定）

<!-- claim: id=C-da3a76 kind=judgment since=2026-11-19 links=- -->
### 落位：方寸（`com.lbzz.servicemanager`）的 H5 扩展整…
**落位**：方寸（`com.lbzz.servicemanager`）的 H5 扩展整体迁进浏览器 App，在书签列表下方新增一条折叠「应用」栏（`BrowserScreen.kt` 的 Apps 区），与书签同样折成一条栏；点开在浏览器标签页里跑，不再另开方寸页面。

<!-- claim: id=C-59ad46 kind=judgment since=2026-11-19 links=- -->
### 方寸侧已删
**方寸侧已删**：扩展入口、扩展列表页、H5 容器与配套前台服务（相机桥等）全部移除；解析工具清单时见到带 `h5` 的条目直接在解析阶段丢弃，不在方寸留占位。

<!-- claim: id=C-32ac86 kind=judgment since=2026-11-19 links=- -->
### 浏览器侧契约（照抄原扩展口径）
**浏览器侧契约（照抄原扩展口径）**：
- 清单只认守护 `GET /api/v1/h5/tools`（插件名、体积、依赖共享库、内容指纹），端上不硬编码。
- 下载走 `GET /api/v1/h5/pull?plugin=`，zip 先解进 `.pull-<时间戳>` 临时目录，全解完才整目录归位；插件本体落 `filesDir/h5/<插件>/`，共享算法库落 `filesDir/h5/_shared/<库>/`，按引用计数清理。
- 离线靠 `shouldInterceptRequest` 命中本机文件；已下载卡片点击打开 `<base>/h5/<plugin>/index.html?android_id=…`。
- 卡片状态行说人话：未下载／已离线／可更新 + 体积；可更新时留「更新」+ 右侧红色「卸载」两颗钮。

**Why:** 扩展本体就是网页，浏览器本来就有标签页、书签、下载与相机桥；方寸再养一套 H5 容器等于一个 App 里塞第二个浏览器，入口分散还多一套前台服务。

**How to apply:** 改扩展的装／卸／离线／清单逻辑只动浏览器模块（`browser/.../data/H5Apps.kt`、`ui/H5Bridge.kt`、`BrowserScreen.kt`），别回方寸加回入口；方寸里再出现 h5 入口、h5 列表或带 h5 的工具条目＝没清完的残留，见到就删。守护 `/api/v1/h5/*` 契约不变，服务端无需跟着改。
