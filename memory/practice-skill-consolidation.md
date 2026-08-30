# Practice 技能收敛（2026-08-30）

用户的结构性决策：Practice 相关技能只能有一个，接口调用方式不固化在技能里。

- Practice 相关技能已从三个（`practice-integration`、`practice-history-correction`、`exam-question-workflow`）合并为唯一的 `practice` 技能：`/Users/mac/Documents/practice/.dsh/skills/practice/SKILL.md`。命题质量约束移入其 `references/question-quality.md`，出题 references 原样保留。
- 后端新增自述接口 `GET /api/v1/practice/help`（实现：`practice-back/runtime/pycore/handler.py` 的 `HELP_ROUTES` + `DispatchMixin._help`）：返回全部路由、用途、调用约定和服务发现方式。以后任何 Practice 操作先查 `/help`，字段细节才查 `practice-back/docs/AI_API.md`。
- 技能和文档里不再写健康检查步骤、不写死业务端口和路由；入口发现只保留一步（统一服务状态 8888/status 取端口）。
- 改答案两个入口不可混用：`/answer-edits/latest/reselect` 改用户历史作答；`/answer-edits/latest/correct` 纠正题库标准答案并重算派生统计。

## 最简链路（2026-08-30 追加）

- **help 是调用约定的唯一权威**：技能里复述的红线只是兜底，改约定时先改后端 help（handler.py 的 HELP_ROUTES/conventions），技能再对齐，不要反向。
- **乐观直连**：默认直连 `127.0.0.1:19531/api/v1/practice`（supervisor 固定配置），连接失败才走 8888/status 重新发现；help 的 discovery 字段由后端运行时生成真实地址。
- **写操作两步即完成**：核对 GET → 写入 POST/PUT，响应 `verified=true` 即成功，不强制回读。
- **路由自检**：`practice-back/tools/self_check.py` 对 /help 表逐条发探测请求断言与 dispatch 一致（纯 HTTP，POST 发空 body 不会写数据）。改过后端必跑。曾靠它抓到 topics PUT/DELETE `len(segments)==5` 的笔误导致前端改删专题一直 404。
- 备份机制保持后端现状，不做改动。
