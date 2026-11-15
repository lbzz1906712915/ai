---
name: android-view-to-compose-migration
description: View 外壳换 Compose 的正确路线——ComposeView 包旧页面不算迁移，入口/页面栈/页面三者都要在 Compose 里，切换启动入口放到最后一页迁完
type: reference
scope: global
created: 2026-11-15
updated: 2026-11-15
---
**用 `ComposeView` 把旧 View 页面包进 Compose 不算迁移**：旧壳代码一行没少，只多一层包装，展示层仍是 View，永远换不完。真迁移指入口（`AndroidManifest` 的 MAIN/LAUNCHER、分享 SEND、OPEN_FILE）、页面栈和每个页面本身都在 Compose 里。

正确顺序：先在旧壳里逐页把页面内容换成 Compose（布局照旧、每换完一页立刻能用），一页一页把旧壳掏空；最后一页迁完再切启动入口，并删掉旧 Activity、自定义 View 和 `res/layout` XML。这样中间任何一轮都不会出现"有的页面打不开"。每页内容先归到一个共用子页面骨架（页头、返回、滚动、加载态），后面每页只写内容部分，避免每页各自搭壳。

**Why:** 2026-11-14 用户当场否掉"拿 ComposeView 包起来"的做法，理由是这样只是多套一层、旧壳没变少；而启动入口若提前切，没迁完的页面会直接打不开。

**How to apply:** 接手 View→Compose 迁移先确认启动入口切了没有：没切就在旧壳里逐页替换内容、复用统一子页面骨架，不要先做包装层；收尾阶段才切 `LAUNCHER` 并清理旧壳与 XML，切完再跑一遍构建装机验证。
