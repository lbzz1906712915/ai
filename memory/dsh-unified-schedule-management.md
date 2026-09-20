---
name: dsh-unified-schedule-management
description: 守护统一调度器与定时任务管理接口（含删除=摘出排班的语义、路由契约三处同步、App 定时任务页口径）
type: project
scope: global
created: 2026-09-20
updated: 2026-09-20
---

**Fact:** 守护进程（`DSHUnifiedDaemon`，8888 单监听）的定时排班只有一个实现：`unified_daemon/schedule.py`。任务清单是**代码登记**的——`_register()` 注册的那 5 项（learner / sentiment / cleanup / frp88_checkin / meta_checkin）就是全部，接口与 App 都不提供新建。一任务一线程，`~/.dsh/schedule-state.json`（`DSH_SCHEDULE_STATE_PATH`）存持久值，优先级高于 `DSH_*_TIME` 环境默认值；写操作即时生效（`_wake()` 唤醒长眠线程重算，不等守护重启）。管理面路由：`GET /api/v1/schedule/tasks`（清单，只读本地，秒回）+ `GET /api/v1/schedule/tasks/{id}`（单任务执行情况）+ `POST /api/v1/schedule/tasks/{id}/{enabled|time|run|remove|restore}`。

**执行情况与运行流水（2026-09-20 加）：** 每次跑完（`schedule` 到点 / `startup` 启动补跑 / `manual` 手动 / `retry` 失败重试）都由 `_record_run()` 往状态文件追加一条 `runs`，新→旧、最多 `RUN_HISTORY_KEEP=20` 条、结果摘要截 200 字。**清单只给最后一次**（`lastRunAt/lastOk/lastResult/lastTrigger`），整条流水走详情接口 `GET /api/v1/schedule/tasks/{id}`（`task` + `runs` + `runStats{kept,ok,fail}`），删除时连流水一起抹掉。守护 App 的点击分工（2026-09-20 定稿）：**整张任务卡（含时刻那一格）=弹运行情况**，只有开关本身=启用/停用、「改时刻」字样按钮=改时刻、「立即运行/删除」=各自动作；排版容器 `sch_time_box` 不许 `clickable`（它会把整卡手势吞掉），卡根带按压水波纹。行内不放"执行记录"按钮（用户否过，见 feedback-list-rows-slim-detail-in-dialog 的 Follow-up 4）。详情弹窗即使还没有流水也要给出可读信息（learner 显示它的专用会话 id），不许只留一句空态。

**删除的语义（2026-09-20 定稿，含用户二次修正）：** 定义在代码里删不掉，所以「删除」删的是**这台守护还认不认这条排班**——`jobs[id]={'removed':True}`，停排班、停启动补跑、`nextRunAt` 变 null，并把该任务的个性化与运行记录（`time`/`enabled`/lastRun*）一并抹掉，**恢复后回到代码默认值**。已删除任务对 `enabled`/`time`/`run` 一律 409 `conflict` + 中文原因（不是 400，400 留给格式非法），未知 id 404 `unknown-task`。清单接口**仍返回**这一行并带 `removed:true`（留档 + 判 409），但**守护 App 一律不显示已删除的行**：用户明确要求「删掉就应该直接从列表里消失，而不是还能恢复排班」，所以 App 里没有「恢复排班」按钮，找回只能调 `POST .../restore`（找我或 curl）。

**Why:** 三个设计点各有原因。① 排班只留一个循环：早先 learner/frp88/cleanup 各自起 `*_loop`，改时刻要改多处、还出现同一任务两处排班，收拢后 App 一次写入即全链路生效。② 删除写成标记而不是真删：定义在代码里，真删就等于这台守护从此不认识它、也没法恢复；把个性化一起清空是为了恢复时不带上次的残缺配置。③ 列表不显示已删除行（用户否掉了我先做的"折叠在下方可恢复"）：删除操作的用户预期是"从此不见"，留一个恢复按钮等于替用户保留他没要的东西；恢复能力放在接口层，需要时由 agent 执行。④ 409 而不是 400：状态冲突和入参非法是两回事，App 直接把 `message` 上屏才不会把"已删除"报成"参数错"。

**How to apply:** 改任何管理面路由必须三处同步，漏一处 `python3 scripts/validate-contract.py` 或 `tests/test_control.py` 就报红：`control.control_help()['routes']`（当前 32 条，`test_control.py` 里硬断言）+ `openapi.yaml`（31 path，`Legacy` 结尾的 operationId 可不在 /help）+ `tests/test_control.py` 的数量与路径断言；`/help dict.segments` 还要给新动词配中文翻译（App 不内置字典）。加新任务只在 `schedule.py` 里 `_register()`，任务本体模块只提供"跑一次"的函数、不反向依赖调度器、不再自起循环。手动运行与定时共用同一把任务锁，回包 `seconds` 在**顶层**不在 `task` 里，HTTP 200 只代表"跑完了"、成败看 `task.lastOk`；情绪面抓取实测十几到几十秒（`FETCH_TIMEOUT=300`），客户端读超时给 320 秒。`doneToday` 只对本地可判定的任务给值，需登录上游的一律 `null`，App 不许把未知渲染成"今天没跑"。守护代码改完只能 `launchctl kickstart -k gui/$(id -u)/com.deepseek.unified-daemon` 生效，重启会触发 `runOnStart` 任务的启动补跑（属预期）。排查"某任务不跑了"的顺序：清单里 `removed` → `enabled` → `nextRunAt` → `~/.dsh/unified-daemon.log` 的「排班中 / 已被删除线程待命」行。

**坑（2026-09-20 修）:** 临时目录保留期 `DSH_TMP_MAX_AGE_DAYS` 的单位是**自然日**（分界取当天零点，1 = 隔夜即清），不是"往前推 N×24 小时"。清理每天只跑一次，用滚动窗口时上午 10 点建的中间产物要等到第三天凌晨才满 48 小时，用户看到的就是"两天才清一次"。要再调松紧只改这个数，别把分界改回滚动小时。
