---
kind: project
name: practice-audit-hard-constraints
description: Practice 前后端审计后确定的硬约束：安卓壳依赖的 JS 桥、静态服务传输契约、骨架与图标的单一入口、必须复跑的回归门禁
tags: [practice, frontend, backend, testing]
ctime: 2026-09-14
---

# 为什么有这份

2026-09-14 全量审计（清死代码、理结构、稳、快、封装）落地后，把"下次改动最容易踩、且踩了不会有报错"的几条钉在这里。全部为实测结论，不是计划。

## 1. 前端 `window.*` 导出里有两个是安卓 JS 桥

- `practice/shell/app/src/main/java/com/practice/exam/MainActivity.java` 直接 `evaluateJavascript` 调 `window.prepareNativePrintLayout`（打印前重排）和 `window.leaveQuizPage`（物理返回键）。
- 只 grep `practice-front/` 的"死代码审计"一定会把这两个判成无人调用并删掉，删掉的后果是**手机上返回键和打印静默失效**，网页里看不出来。
- 规矩：删任何 `window.x = ...` 前先 `grep -rn "window\.<name>\|<name>" practice/shell/app/src`。

## 2. 静态服务的传输契约（改一条要重启后端才生效）

- 连接是 HTTP/1.1 长连接；handler 每条请求开头必须清 `_body_cache`/`_body_error`，否则正文串到下一请求。
- 静态 ETag 形如 `W/"<mtime_ns>-<size>[-g]"`，`-g` 是 gzip 变体；`Vary: Accept-Encoding` 恒带。`Cache-Control` 保持 `no-cache`：这是 WebView 里 JS/CSS 版本错配的唯一防线，**不许改成 `max-age`**。
- JSON ≥860B、静态文本 ≥860B 且客户端声明 gzip 才压；压缩结果按 `(路径, mtime, size)` 进程内缓存。
- 请求体上限 2MiB → 413 `PAYLOAD_TOO_LARGE`（并断连）；正文不是合法 JSON 对象 → 400 `INVALID_JSON`。旧行为是把坏正文当 `{}`，调用方只看到"字段缺失"，排查极贵。
- `HEAD` 与 GET 同一路由、只回头部（原先直接 501）。
- 路径中含 `.` 开头的文件一律不服务（实测 `/.hermes.md` 曾经 200）；`..` 穿越仍返回 403，两类探针都要跑。
- `apps/exam/` 前缀剥离**不能删**：日志实测仍有真实请求。
- 接口日志 `~/.dsh/api-logs/<port>.log`：>8MiB 滚成 `.1` 且只留一份，>32MiB 直接丢；响应正文 >24KiB 只记体积 `{"_omitted":true,"_bytes":N}`，不再二次序列化（原先每个请求都把整份响应重新 `json.dumps` 一遍）。
- 完整契约同时写在 `practice-back/docs/AI_API.md` 的「传输与缓存约定」。

## 3. 设备白名单由守护分发，ADB 读到的 ANDROID_ID 不是设备

- 真相源是 `DSHUnifiedDaemon/unified_daemon/config.py` 的 `DEVICE_TOKENS`（手机 `7a5162abc530f941`、平板 `6b8f0f5ac0c7c504`）。守护每次启动 practice 前把它写到 `~/.dsh/practice-device-allowlist` 并注入 `PRACTICE_PUBLIC_DEVICE_IDS`（`proc.sync_device_allowlist()`）。
- `38bbbe16b994c569`、`b03a66d85b6472f0` **不是另外两台设备**，是同一对设备上 `adb shell settings get secure android_id` 读到的 shell 签名值（Android 8+ 按应用签名隔离），App 从不发送它。它们 09-06 被删过、又被照抄 ADB 值带回清单，2026-09-14 实测 LAN 请求已 401。
- 因此：换设备改 `DEVICE_TOKENS` 后重启 practice（不必重启守护）；不要手改清单文件，它会被覆盖。`~/.dsh/unified-daemon.json` 里的 `control.allowed_device_ids`、以及该文件里 practice 的 `cwd`/`command`/`log` 都没有代码读取，是死配置，别拿它当真相。
- 实测门禁：LAN 来源用两个真令牌 200、用 shell 值 401、无头 401，`/api/v1/health` 免校验 200。

## 4. 骨架和图标只有单一入口

- `skeletonHtml(kind)` 可达 kind 只有 `list` / `quiz` / `detail`（`setUpSkeleton` 实调用点决定）。加页面专用分支必须先加对应 CSS，否则只会渲染出无样式骨架——CSS 侧死类清扫会把样式删掉，JS 分支留着就是暗坑。
- 图标统一 `PracticeShell.ico(name)`，符号定义只在 `public/js/load-icons.js`。**页面脚本一旦用 `ico()`，该页 HTML 必须加载 load-icons.js**（generation 页原先没加载，加图标时补上）。手写 `<svg>` 字面量不再新增。
- `pages/materials-layout.css`（页内布局覆盖）与 `public/css/materials.css`（跨页阅读器）是两个都加载的活文件，别当重复删除。

## 5. 必须复跑的回归门禁

前端改完（工具在 `~/Library/Application Support/DeepSeekHarness/ai/.tmp/practice-redesign/`）：

1. `node --check` 全部 `pages/*.js` + `public/js/*.js`。
2. `v_pages.py` → `TOTAL_ERRORS 0`，且各页 nodes 数不低于历史（dashboard 8 / progress 54 / questionbank 5 / records 24 / materials 10 / generation 5）。
3. `geom_snapshot.py <新基线>` 对 `/tmp/geom_before.json` 比对：12 个「页×视口」、384 个锚点 **diff 必须为 0**（CSS 清扫的唯一硬证据）。
4. `v_perf.py` → 每页 `bad: []`（无 4xx/5xx）。
5. `v_mm.py` → 导图页 svg 出节点、点 `rect.mm-hit` 后 `.mm-drawer.is-open` 为真、errs 空。
6. `prune_dead_css.py`（自动扫）+ `prune_explicit.py`（人工核实清单）复跑，两者都应报 0 释放。
- `quiz.html` 一律排除在快照与页面探针之外：打开它会生成一条无法删除的零作答会话。
- 后端：`python3 -m unittest discover -s tests -q`（现 140 项）+ 重启后 `python3 tools/self_check.py`（60 条路由 + 错误形状 5/5，依赖活服务，做不成单测）。

## 6. 实测基线（回归时拿来比）

- 冷启动每页：请求 15–19 个，线上传输 dashboard 380KB / materials 324KB / progress 128KB / generation 82KB / records 60KB / questionbank 43KB；gzip 前体积分别 1218/1152/682/383/227/132KB。DCL 30–52ms。
- 接口（暖）：`/health` 1ms、`/dashboard` 8ms、`/subjects` 3ms、`/records?limit=50` 5ms、`/progress` 12–18ms（2026-09-14 批量化前为 35–87ms）。
- SQLite 已开 `journal_mode=WAL` + `synchronous=NORMAL`（持久化在库文件头，跨进程有效）。
- 版本 14 迁移在 2026-09-14T12:03Z 那次重启中执行，drop 掉 `sync_files`/`sync_conflicts`/`app_metadata`/`material_edges` 四张表，**四张表当时实测都是 0 行**（依据 `.tmp/progress-eq/snapshot.sqlite3` 19:42 快照）。

## 7. 备份目录只有一个

`PRACTICE_TMP_DIR` 现在由项目位置反推成 `ai/.tmp`（守护清理 >2 天）。旧默认值指向迁走的 `~/Documents/ai/.tmp`，那里堆了 43 份无人清理的导入快照（1.3GB）；新导入快照写完后只保留最近 5 份（`prune_import_backups`，固定名的 `exam.sqlite3.answer-edit.bak` 不在清理范围）。
