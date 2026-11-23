---
name: music-source-engine-quickjs
description: 聆的音源插件引擎定为 QuickJS、WebView 版已删；换源 2 秒预算且不标记音源不可用
aliases: 音源引擎, QuickJS, WebView, 换源, 2秒超时, 音源不可用
type: note
scope: global
created: 2026-11-24
updated: 2026-11-24
---

<!-- claim: id=C-2e260c kind=judgment since=2026-11-24 links=- -->
### 音源插件执行引擎定为原生 QuickJS，WebView 版已弃用
聆的音源是洛雪 LX 体系的 JS 插件，执行引擎最终用原生 QuickJS（一脚本一上下文、独立线程，网络走原生 HTTP 桥）；WebView + iframe 那套实现已整个删除。SourceEngine 接口保留，只是从两套实现变成一套。

**Why:** 用户先同意「先实验一下」，跑通后拍板「现在播放挺稳定的 要不就保留这种形式 去掉之前的那个WebView」。弃用 WebView 的理由是它每次冷启动要 1~3 秒拉起页面和脚本，快捷方式起播时会把音源全判成没加载出来。

**How to apply:** 音源相关问题按 QuickJS 链路排查，别再改回 WebView 或另加第二套引擎；换引擎只动 SourceEngine 的实现类。

<!-- claim: id=C-9925d7 kind=judgment since=2026-11-24 links=- -->
### 换源口径：2 秒内没出声就换下一家，且不记失败
一首歌从开始解析到真正出声只有 2 秒预算，超时直接换下一家音源；换源不累计失败次数、不改音源的可用／不可用状态。只有用户在音源页手动测试，才允许改动音源状态。

**Why:** 用户口径「如果2秒内音源还没有加载出来 就直接切换音源」「不需要标记不可用 因为可能只是那一首歌加载不出来 音源会不一样 有差异」。

**How to apply:** 调播放体验时只动这 2 秒预算与起播缓冲，不要恢复"失败几次标不可用"的旧逻辑；某首歌加载不出先怀疑单曲而非音源。

