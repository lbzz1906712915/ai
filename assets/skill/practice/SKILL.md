---
name: "practice"
description: "Practice 全能力唯一入口：题库/题集/资料/导图/练习/记录/统计的 API 操作、清空作答、历史答案修正、AI 出题与导入。接口调用方式一律动态查询 GET /help。"
---

# Practice 全能力入口

所有 Practice 能力的唯一技能：题库 CRUD、题集导入、资料与导图、练习与记录、统计与薄弱点、清空作答、历史答案修正、AI 出题导入。不按能力拆分多个技能。

## 通用规则（所有操作共用）

- **边界**：只通过 Practice HTTP API 读写；不直接读写 `exam.sqlite3`，不绕过后端事务、备份、版本检查和写后验证。题集、作答、统计一律以 API 返回为准，不靠列目录、看文件修改时间或翻本地数据推断。
- **入口**：默认直接连 `http://127.0.0.1:19531/api/v1/practice`（统一守护注入 `PRACTICE_BACKEND_ADDRESS`，与 `practice-back/runtime/pycore/config.py` 默认端口一致）；连接失败或 404 时才走 `GET http://127.0.0.1:8888/status` 重新发现端口。后端实际地址以 `GET /help` 的 `discovery` 字段为准。
- **调用查询**：`GET {base}/help` 每个会话首查一次、会话内复用（路由+约定+字段指引都在里面）；只在遇到 400 排障或首次用新接口时才翻 `practice-back/docs/AI_API.md`。后端重启后重查。
- **读操作**：一次请求完成，不做前置探活。
- **写操作**：接口带 `expect` 守卫的（答案修正类），一次 POST 就完成核对+写入，不匹配返回 409 且完全不写入——这类**不要再先 GET 一遍**，两步都做等于把同一份核对付两次钱。没有守卫的写入才走"GET 核对 → POST 写入"。响应 `verified=true` 即写入成功（派生统计已由后端重建），不强制回读；用户要看到统计变化时才回读 records。
- **写操作**：方向明确的写入直接执行，不逐项征求同意；有校验回读的以回读结果为准。
- **运维**：后端代码更新后经统一守护重启单服务：`POST http://127.0.0.1:8888/api/v1/units/practice/actions/restart`（守护程序控制面接口清单与约定动态查 `GET http://127.0.0.1:8888/help`；勿用 `/api/restart` 或重启整个守护进程，会中断全部服务）；改过后端先在 `practice-back/` 下跑 `python3 -m unittest discover -s tests -q`（零依赖，后端没起时在线用例自动跳过），再跑一次 `tools/self_check.py` 确认 /help 路由表与实际一致。入口文件、运行时与日志目录变动只改 `practice-back/service.json`，统一守护按这份声明拉起进程。

## 清空作答

先判断用户要清多大范围，再选接口，**不要越界清别的题**。

| 用户说法 | 动作 | 接口 |
|---|---|---|
| 清掉第 N 题 / 这题的作答 / 这道题重做 | 只清这**一题**的选择和即时判定，保留题目、会话、手写草稿 | `DELETE /practice-sessions/{session_id}/answers/{session_item_id}`（`session_item_id` 是 `GET /practice-sessions/{session_id}` 里那一项的 `session_item_id`，不是题号、不是 `question_id`） |
| 这道题标错了 / 重新作答 | 同上，先清作答再让用户重选 | 同上 |
| 整套清空 / 这份练习重做 / 全部还原 | 整场会话的作答与草稿全部还原（会删会话本身） | `POST /practice-sessions/{session_id}/restore-unanswered` |
| 这个题集的记录都清掉 | 整个题集（含已交卷记录与统计）清空，保留题目 | `POST /question-sets/{set_id}/reset`（不可恢复，动手前先说明影响） |

规则：

- **"清空那题"就是清一题。** 用户只点名一道题时，只调那一条 DELETE，其余作答、草稿、判定一律不动；不因为"顺便"就清整套或清同题集其它题。
- 单题 DELETE 后回读 `GET /practice-sessions/{session_id}`，确认该题 `selected_answer` 已空、其余题仍在。
- 会话必须还在 `in_progress`/`paused`，已交卷的会话没有这个接口；已交卷要改判定走下面的历史答案修正。
- 清空只影响作答选择和即时结算判定，不删题目、不删手写草稿、不动题库正解。

## 历史答案修正

用户说"重选 N 题""改第 N 题""第 N 题修正"，指的是**最近一套已提交练习的页面题号 N**，不是 N 道题；一次点多个题号就一轮循环做完，不要一题一轮对话。

唯一写入入口，一步完成：

```
POST /answer-edits/latest/fix
{"question_number":N,"correct_answer":"复核后的正确答案","expect":{"question_set_title":"…","position":N,"result":"wrong","selected_answer":"…","correct_answer":"…","stem":"题干片段"}}
```

接口拿 `correct_answer` 当判断基准，依次处理两类错：题库正解与它不符就改正解并重算同题历史；本次作答与它不符就对齐到它（默认把我的答案改对，想保持答错才显式传 `selected_answer`）。无需先判断"错在哪边"再挑接口。

`expect` 本身就是核对：任一项与修改前实际不符返回 409 + `error_code=EXPECT_MISMATCH`，不备份、不写入、不重算统计，响应里的 `mismatch` 与 `answer` 会给出实际值。所以**带 expect 时不要再先 GET 一遍**；`verified=true` 即完成，也不必回读统计（用户问分数时才 `GET /ai/sessions/latest/detail` 报一次）。正解与作答本来就与传入一致时返回 409 `ALREADY_AT_TARGET` 并回显现状，照着汇报"无需修改"即可。

全新会话第一次动手也不用先查：`expect` 只带 `{"position":N,"result":"wrong"}` 两项就够——position 就是用户给的题号，"要修正"本身就断定了它是错题。任一项不符返回 409 且不写入，而响应会回显完整作答（题集、题干、选项、原答案、正解），照着汇报即可。会话内后续题号、或要批量修正，再从这张回显里复用字母；只有想看整套对错分布时才查 `/ai/sessions/latest/detail`。

调用预算：全新会话首题 3 步（加载本技能 → 首查 `/help` → 1 次 POST），同会话内每题 1 步、一批 N 题 1 步。超出这个数的，基本都是重复核对。

## AI 出题与导入

**首选：系统主导出题接口**（2026-09 起，`POST /ai/generation/start` + 轮询 `/ai/generation/tasks/{id}`）：一条命令完成「分批生成 → 闸门 → 配平 → 原子导入」，任务台账可查询可取消；前端入口在学习进度页。本文其余手工流程仅在该接口不可用时作为兼容备用，不应作为默认入口。

**公式题一律写 LaTeX**：正文必须出现 `$...$`（复合函数写 `$(g\circ f)(x)$`，禁止裸 `x²`、`(g∘f)`、`√()`、`≤`、`∈`），并把含公式的字段标 `markdown_math`。只改格式标记而不写 `$` 不会渲染，前端按内容判定。映射表与载荷样例见 `references/practice-format.md`；改历史题用 `PUT /questions/{id}`（局部更新，一次改字段 + 对应格式标记），改完回读确认。

1. 定科目、考点和题集范围；一套默认对应一个 `topic_id`。
2. 经 `/help` 所示接口查进度摘要和专题题目摘要，定位已有题，防止撞车。
3. **先铺计划表再写正文**（同会话直接写题时）：把 20 题的【考点， 答案字母， 权重】列成表，`POST /ai/question-plans/validate`（body `{"plan":["B:1","A:1",…]}` 或 `{"plan":[{key,weight,point}…]}`）卡死"权重 12/6/2 且答案 A-D 各 5"，通过后再写正文。该接口只读校验，不接触运行数据。
   **委托子代理分批出题时不做答案槽位预检**：子代理只给选项内容 + 标正确项，字母与分布由编排侧配平保证，见 `references/generation-pipeline.md`。
4. 写蓝图（默认权重 12×w1 + 6×w2 + 2×w3），按类型生成约 26～32 题草稿，筛选唯一解、题干差异、选项质量和题型占比；数理或解析类题加载 `references/reasoning-review.md` 做完整推演。
5. 组织成完整题集 JSON，独立复核答案，然后 `validate → import`：只有 `ok=true` 且 `verified=true` 才算导入成功；覆盖已有需 `allow_overwrite=true`，重复题策略用 `duplicate_policy`。

命题门槛：出题前过一遍 `references/proposition-guide.md`（官方大纲边界＋命题学底线＋数学命题方式＋高频纪律＋自查清单），选项形态与错项收网的执行细则见 `references/options-chain.md`。时政题出题前另过 `references/exam-pattern.md` 里的「时政命题纪律」走价值取向，不考无意义精确数值。数学1（高等数学/线性代数/概率论与数理统计）按 `proposition-guide.md` §4：概念只能装在计算里考，题干必须给出可算对象，纯概念题每套 ≤2 道——系统主导出题接口已按这条闸门与配额执行，手工出题同样照此自查。

出题证据与范围：

- 证据只用本机大纲、知识点和模拟资料；不编造网络素材、出处或法条号。
- 考点范围以军队文职实际命题与大纲覆盖为准；过于生僻、没有明确文职依据的知识点直接跳过，不凑题。
- 考点可重复，但题干不得过像；禁止为查重把全库长题干塞进对话。
- 历史已导入题集不主动返工，除非用户点名。

## 其他能力（按 `/help` 路由即查即用）

- **题库 CRUD / 题集删除**：题目 DTO 和软删除语义见 AI_API.md；日常改题干、改解析、修正答案标签用 `PUT /questions/{id}` 局部更新。
- **资料 / 思维导图**：普通资料走 `/materials`，导图走 `/ai/mindmaps`；导图内容结构约束见 AI_API.md。
- **未完成套题优先**：查找最近题目或复盘时，已作答但未完成的套题优先于最近已提交套题。先 `GET /practice-sessions/incomplete` 动态查询进行中/暂停且部分作答的题集会话；接口只回摘要、不含题目内容，也不硬编码特定题集。通常只有一套；若多套，按摘要确认目标。再用 `GET /practice-sessions/{session_id}` 读取选定套题的实时内容。清空单题按上面「清空作答」一节走 `DELETE /practice-sessions/{session_id}/answers/{session_item_id}`。
- **练习 / 记录 / 进度 / 薄弱点**：读为主；AI 聚合口径用 `/ai/*` 路由（最近练习详情、最近错题、薄弱点与进度汇总）。
- **函数画图**：`GET /plot/function?formula=e^x`，服务端 matplotlib 出图，响应 `image.dataUrl` 是可直接显示的 PNG。用户说"画个函数/看图"就走这里，不要再找网关工具（网关已明确不承载该功能）；网页端入口在答题页倒计时下方的「函数图」弹窗与 `pages/function-plotter.html`（支持 `?formula=` 带参打开）。

## references 索引

| 文件 | 内容 |
|---|---|
| `proposition-guide.md` | 命题依据与质量底线（大纲边界、命题学标准、数学命题方式、高频纪律、自查清单；每次出题前必读） |
| `practice-format.md` | 题集 JSON 载荷与格式标记 |
| `generation-method.md` | 出题流程（蓝图、题干类型、多写再筛） |
| `options-chain.md` | 易混点链 |
| `exam-pattern.md`、`subject-families.md` | 题型规律与科目家族 |
| `generation-pipeline.md` | 分批委托子代理出题的链路纪律（批大小/配平/重试阶梯） |
| `reasoning-review.md` | 数理题推演复核 |
