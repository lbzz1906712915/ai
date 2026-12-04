---
name: ui-pull-to-refresh-at-app-top
description: 下拉刷新层要包住整页含页头，指示器从 App 最上方滑出；页面内层不再重复让状态栏
aliases: 下拉刷新, 刷新指示器, 状态栏, 刷新层
type: feedback
scope: global
created: 2026-12-05
updated: 2026-12-05
---

<!-- claim: id=C-575fe0 kind=judgment since=2026-12-05 links=- -->
### 下拉刷新指示器从 App 最上方滑出
下拉刷新层要包住整页（含页头），由这一层让开状态栏；不要只包住页头下方的列表或卡片区，页面内层也不再重复让出状态栏，否则指示器会从内容区顶部冒出来。一个页面只留一层刷新，别嵌套。

**Why:** 用户「AI资产下拉刷新出现的位置不对，应该是APP的最上方」。

**How to apply:** 改任何页面的下拉刷新先看刷新层范围是否含页头与状态栏让位；平板右栏已有让位时不要叠加。

