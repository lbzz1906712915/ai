---
name: dsh-archive-learner-daemon-scheduler
description: 每日自动提炼的根治方案：守护侧专用会话调度（learner.py 只存会话身份，排班与运行记录归 schedule.py）；Harness 新版 dsh-schedule 不能承接这条无人值守日跑
type: project
scope: global
created: 2026-09-10
updated: 2026-09-20
---

会话被莫名挂载进进程、第二天删除 409 的源头是 dsh-better 的定时任务（hb1"记忆精炼"，02:00）：它把提示词 followup 注入主工作区 root 会话，无人值守时会把归档会话"冷恢复"挂载。2026-09-10 已停用该任务，替代方案是守护进程内置调度：每天 03:30 往守护自建的专用提炼会话发 archive-learner 任务（`GET /v1/archive/learner` 看状态，`POST /v1/archive/learner/run` 手动触发），专用会话每晚复用、不进归档清单、不积累驻留。

**Why:** 实测链路：冷恢复的归档会话挂进进程后，dsh-better 0.5.5 的 detach（agents.get→agent.ctx.fiber→dispose）在 dsh 0.1.2-alpha.5 上对挂载会话一律失败（dispose-failed 警告从未出现在任何日志，受控复现：新建会话跑完一轮即 409，cancel 后仍 409），只有重启 Harness 清掉挂载才能删。新会话自建方案（session/create + session/prompt）已全链路跑通：守护投递→技能执行→台账落档→purge 收尾，且消息带 `source:{kind:"plugin"}` 的注入痕迹为零。

**How to apply:** 改每日提炼行为时分三层：**任务本体** `unified_daemon/learner.py`（`run_once()` 只回答"这一班投进去了没、用哪个会话"，状态文件 `~/.dsh/archive-learner-state.json` 只存 `scratchSessionId`——lastRun* 由调度器记一处，两处各记必漂移）；**提示词** `learner_prompt()` 只给"加载 archive-learner 技能 + 失败保留、不自行解析内部存储"两条红线，流程与接口清单的唯一真相是 `ai/skill/archive-learner/SKILL.md`（复述进 Python 就会漂，tests/test_learner.py 有守卫）；**排班**（什么时候跑、还跑不跑）统一在 `unified_daemon/schedule.py` 注册表（`_register('learner', …, config.LEARNER_TIME)`），learner 自己不起线程——"某晚没提炼"先查 `GET /api/v1/schedule/tasks` 里 learner 的 `removed`/`enabled`/`nextRunAt`，再看 `~/.dsh/unified-daemon.log`。`GET /v1/archive/learner` 的 `lastResult` 只代表投递，提炼成败看台账（`GET /v1/archive/ledger`）。env `DSH_LEARNER_TIME`/`DSH_LEARNER_ENABLED` 只是出厂默认值：在守护 App「定时任务」页或管理接口改过一次就以 `~/.dsh/schedule-state.json` 的持久值为准；「删除」这条排班会把持久值抹回默认（详见 dsh-unified-schedule-management）。不要在 dsh-better 里重建 cron 任务——它的投递机制（root 会话注入/冷恢复）天生违反"绝不注入既有会话"。purge 对驻留会话仍可能触发重启补删（会中断当时对话），所以调度时刻选凌晨 03:30。

**Harness 新版（0.1.5-rc.2）不接管这条链**（2026-09-20 实测）：本体新加的 `@deepseek-ai/dsh-schedule` 是**会话内持久提醒**，工具 `schedule_create`/`schedule_list`/`schedule_delete`，重复只支持固定间隔≥5 分钟（无"每天 03:30/工作日"日历规则），且只往 **live 根 agent** 投递——会话没开着就长期逾期不补发，重启后不会自动跑。无人值守日跑必须留在守护排班。另：本体的 `session/*` RPC 里**没有** delete/purge（实测 verb 清单：create/list/prompt/page/open/cancel/fork/rename/search/control/follow/conflict/attachment/modelCatalog/selectModel/updateQueue/title），删除归档会话仍只能走 dsh-better 的 `/api/dsh-better/delete`。
