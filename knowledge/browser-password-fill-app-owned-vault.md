---
name: browser-password-fill-app-owned-vault
description: 方寸浏览器登录填充自己做：App 密钥库注入 cookie 并填口令，不走系统自动填充
aliases: 密码填充, 自动填充, 密码管理
type: feedback
scope: global
layer: active
created: 2026-12-15
updated: 2026-12-15
---

<!-- claim: id=C-d96319 kind=judgment since=2026-12-15 links=- -->
### 浏览器登录填充由 App 自己闭环，不依赖系统自动填充服务
方寸浏览器的密码填充在 App 内完成：启动时把密钥库里的 cookie 条目写进 CookieManager（www 与裸域各一份），点密码框就用缓存口令再填一次，口令只从 App 写进页面、页面脚本读不到；同一站预热没赶上时补完 cookie 只自动刷新一次。已弃用「把系统默认填充服务改成 Google 密码管理」这条路，系统那层不弹也不管。

**Why:** 用户面对两条路（改系统填充服务 / App 自建填充）直接选了后者；系统填充服务按包名存口令、不认网页域名，第三方 WebView 里拿不到可填数据，而改系统服务还得动设备设置。

**How to apply:** 再碰登录、Cookie、填充相关的问题时别去改系统默认填充服务、别用 adb 改设备设置，也不要等系统填充弹框；登录态与填充都在 App 内闭环，缺什么补 App 侧。

