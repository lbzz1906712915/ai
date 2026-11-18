# 守护 App 性能审计（全部已修复）

线上表现：滚动、翻页、流式回答时有明显掉帧。按影响排序如下，位置为 `文件:行`。

> 2026-11-14 已按下列方案全部改完并装机：P0 两项（首页常驻重组、滚动停帧死开关）、P1 两项（流式 Markdown、会话分组）、P2 的 ChipDot。构建与装机通过。
>
> 第二轮（用户反馈"打开/滚动还是有明显卡顿"，对照 OpenCode 的"已完成 part 只渲染一次、只有尾巴变"改）：
> ① `MarkdownView` 加 `MdCache`（块解析 + 行内 AnnotatedString 双 LRU），完成段落返回同一实例，Compose 据此跳过重组与重测量；② 首屏历史在 `Dispatchers.Default` 上 `prewarmMarkdown` 预热，撤掉加载态那帧只剩排版；③ 流式落盘加滚动让位闸 `ScrollGate`（滚动中或 250ms 内有滚动就不落正文，抬手合并刷）；④ `ProcessPanelView` 行模型 `remember` 钉死、`UserBubble` 附件切分 `remember`、`LazyColumn` 补 `contentType` 复用槽位。

## P0 首页整页 60fps 重组（最可能是"到处都卡"的主因）

`ui/feature/home/HomeScreen.kt:416-422`

```kotlin
val shake = rememberInfiniteTransition(label = "homeShake")
val shakeAngle by shake.animateFloat(... tween(240) ... RepeatMode.Reverse)
```

- `shakeAngle` 在 `HomeScreen` 函数体里读，重组作用域就是整个首页 → 每帧重组一次，永不停（不管有没有进编辑态）。
- 这个值又在 `:586` / `:628` 作为参数传进每个 `HomeSlotView`，参数每帧都变，`:744` `.rotate(if (editing) shake else 0f)` → 每张卡也跟着重组。
- 雪上加霜：`ui/shell/GuardApp.kt:47` 的 `HorizontalPager(beyondViewportPageCount = 1)` 让首页在聊天页也保持组合。于是**在聊天页滚动、流式回答时，首页仍以 60fps 重组**，两份开销叠在一帧里。

修法：动画只在 `editing == true` 时才创建（`if (editing) rememberInfiniteTransition(...) else 0f`），并把值用 `() -> Float` 传参、在 `graphicsLayer { rotationZ = ... }` 里读，让重组缩到图层节点。

## P0 滚动停帧是死开关，点阵球和呼吸行滚动时照跑

`components/src/main/java/com/lbzz/guard/components/WorkingOrb.kt:376`

```kotlin
@Volatile var scrollPaused = false
```

全仓库没有任何一处给它赋值（`grep 'scrollPaused\s*='` 只有声明）。结果：

- `WorkingOrb.kt:102` 的"滚动中只走相位不重绘"不生效，点阵球滚动时仍 30fps invalidate；
- `ProcessPanelView.kt:279` 的过程面板呼吸（`ValueAnimator` 60fps 改 alpha）滚动时也不冻结，正在滑的列表里每一帧都有一行在重绘。

修法：把 `listState.isScrollInProgress`（聊天页）和首页 `scroll.isScrollInProgress` 写进这个开关；或者在 `WorkingOrbView` 里用 `ViewTreeObserver.OnScrollChangedListener` 自测。

## P1 流式回答每 90ms 全量重解析 Markdown

`ui/feature/chat/ChatScreen.kt:913-919` 的 90ms 合批 → `ui/components/MarkdownView.kt:44`

```kotlin
val blocks = remember(markdown) { parseMarkdown(markdown) }
```

- 正文每长一截，`remember` 的 key 就变，解析整个字符串（`parseMarkdown` + 289 行文件里的正则与表格判行）；长回复时开销随长度线性增长，10 次/秒。
- 解析完 `Column` 里所有 block 重新测量，气泡高度逐次变化，滚动位置被推着走。

修法：流式期间该行走纯文本（或按"最后一个未闭合块"分段：已完成块按内容指纹缓存，只重解析尾巴），一轮结束后再整体转 Markdown。

## P1 会话分组每 90ms 全表重算

`ui/feature/chat/ChatScreen.kt:381`

```kotlin
val chatItems by remember { derivedStateOf { groupChatItems(chat.lines.toList()) } }
```

每次 flush 都 `toList()` 复制整表 + 线性重扫分组。几百行的老会话里，这是 10 次/秒的固定垃圾量。修法：按 key 增量重建，或把分组结果按上一次结果做增量合并。

## P2 其余（不改也不致命，顺手可清）

| 位置 | 现象 | 成本 |
| --- | --- | --- |
| `ui/shell/GuardApp.kt:64` | `while(true) { ... delay(120) }` 站外入口轮询，永不停止 | 极低，可留 |
| `ui/feature/chat/ChatScreen.kt:1508` | `ChipDot` 的 `val pulse by animateFloat` 在组合期读 → 这个小点每帧重组 | 低，改到 `graphicsLayer` 里读即可 |
| `ui/feature/chat/ChatScreen.kt:1594` | 每次 `update` 都 `lines.takeLast(5).map { Row(...) }` 新建 5 个对象 | 低，`bindRow` 已做防抖 |
| `ui/components/ProcessPanelView.kt:274` | 呼吸 `ValueAnimator` 无插值器、60fps 改 alpha | 中；配合上面的滚动开关即可 |
| `ui/feature/browser/BrowserScreen.kt:1010` | `postDelayed` 两次做 cookie/storage 同步 | 低，只在页加载后 4s/10s |

## 建议动手顺序

1. `homeShake` 下沉 + 只在编辑态启动（改一处，去掉常驻 60fps 重组）。
2. `scrollPaused` 接上真实滚动状态（两处赋值，让球和呼吸在滑动时停帧）。
3. 流式 Markdown 分段缓存（改动最大，但决定长回答时的顺滑度）。

前两条改完，预计"随便滑一下也卡"的体感会消失；第三条决定"回答长文时卡不卡"。
