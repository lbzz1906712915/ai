# Practice AI HTTP API

Practice 的 AI 能力统一走本机后端，不直接读写 SQLite。

基础地址：

```text
默认直接连 http://127.0.0.1:19531/api/v1/practice（统一守护注入 PRACTICE_BACKEND_ADDRESS，优先使用）。
连接失败或 404 时，才查询统一服务状态 http://127.0.0.1:8888/status，取 services.practice.port 重新发现。
后端实际地址始终以 GET /help 的 discovery 字段为准。
```

Practice 内部本机接口默认不需要认证；公网入口由统一守护以 `PRACTICE_REQUIRE_DEVICE_AUTH=1` 启用 Android ID 白名单。公网 Android 壳会自动发送 `X-Android-ID`，仅白名单设备可访问业务 API；普通浏览器可以取得静态前端，但不能读取或写入业务数据。写接口不需要二次确认字段（后端不读取 `confirm`）。

**调用方式查询顺序**：路由、用途和调用约定优先 `GET /help` 动态获取，不必依赖对本文档的记忆；本文档是请求/响应字段级细节的唯一权威来源。

健康检查可用于探活；除健康检查外的业务接口在公网模式必须通过设备白名单校验。后端代码更新后，需通过统一守护重启 Practice 后端（`POST http://127.0.0.1:8888/api/v1/units/practice/actions/restart`）才会生效。

## 接口总览（审计基线）

以下为后端 `runtime/pycore/handler.py` 当前注册的全部路由，与本文档章节一一对应：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/help` | 接口自述：全部路由、用途、调用约定（动态查询入口，优先使用） |
| GET | `/health` | 健康检查 |
| GET | `/dashboard` | 首页面板聚合 |
| GET/POST | `/subjects` | 科目列表 / 新建科目 |
| PUT/DELETE | `/subjects/{id}` | 修改 / 删除科目 |
| GET/POST | `/subjects/{sid}/topics` | 专题列表 / 新建专题 |
| PUT/DELETE | `/subjects/{sid}/topics/{tid}` | 修改 / 删除专题 |
| GET | `/subjects/{sid}/questions?topic_id=` | 按科目（可按专题）列题目 |
| POST | `/questions` | 新建或整体覆盖保存题目 |
| GET | `/questions/{id}` | 查询单道题目 |
| PUT | `/questions/{id}` | 局部更新题目 |
| POST | `/questions/fix-stem` | 修改题干/解析文字：题库与全部历史快照一起改，不动作答、判定与统计 |
| DELETE | `/questions/{id}` | 删除题目（应用内全链路不可见） |
| GET | `/question-sets` | 题集列表 |
| POST | `/question-sets` | 用已有题目新建题集（题目先经 `POST /questions` 入库） |
| PUT | `/question-sets/titles` | 批量改题集标题（只改显示名） |
| DELETE | `/question-sets/{id}` | 删除题集（不删除题目本身） |
| DELETE | `/question-sets/{id}/questions/{question_number}` | 从指定题集移除页面题号对应的一道题；不删除题库题目，清理进行中会话里的该题，保留历史已提交记录 |
| POST | `/question-sets/{id}/reset` | 清空题集的作答进度与练习记录，保留题目 |
| GET | `/ai/question-sets/{id}/detail` | 题集详情 |
| GET | `/ai/topics/{tid}/question-summary` | 专题题目摘要（含作答情况） |
| GET | `/materials`、`/materials/{id}` | 资料列表 / 详情 |
| PUT | `/materials/{id}` | 保存资料 |
| GET/POST | `/ai/mindmaps` | 导图列表 / 新建 |
| GET/PUT/DELETE | `/ai/mindmaps/{id}` | 导图详情 / 修改 / 删除 |
| GET | `/settings` | 用户设置（跨端持久化的偏好）：当前 `settle_mode`（`deferred` 交卷时统一结算 / `immediate` 翻题即判分落库） |
| PUT | `/settings` | 保存用户设置 `{settle_mode}` |
| POST | `/practice-sessions` | 开始练习（`settle_mode`：`immediate` 翻题即结算落库 / `deferred` 交卷时统一结算，默认 `deferred`） |
| GET | `/practice-sessions/incomplete` | 动态查询已作答但未完成的题集会话，只返回会话摘要、不含题目内容 |
| GET | `/practice-sessions/{id}` | 载入指定练习（`practice.question_set_id` 为所属题集；每个 `items[]` 带 `session_item_id`、`question_id`、`correct_answer` 与 `question_set_number`=题集里的 1 起题号） |
| PUT | `/practice-sessions/{id}/answers` | 批量保存作答 `{answers:[{session_item_id, selected_answer}]}`：整批校验后一次写入，`selected_answer` 传 `null` 表示清空该题作答；任一题不属于本会话则整批不写 |
| PUT | `/practice-sessions/{id}/drafts/{qid}` | 保存草稿 |
| POST | `/practice-sessions/{id}/settle` | 即时结算单题：`{session_item_id[,selected_answer]}`，当场判分并落库，返回该题对错，不论对错都一并返回 `correct_answer`/`explanation` 供前端揭示；只对进行中的会话生效 |
| PUT | `/practice-sessions/{id}/state` | 保存练习状态 |
| POST | `/practice-sessions/{id}/submit` | 提交练习：答够 10 题（或整套答完）即可交卷；**只结算已作答的题**，未答的题不写记录、不占会话行，记录里总题数=已答题数；原题集把已作答的题移出，剩余题留在题库下次接着做，整套做完才删题集。响应带 `question_set.id/remaining` |
| POST | `/practice-sessions/{id}/restore-unanswered` | 还原为未作答（同名题集存在时按 `sort_order` 合并回去，不清空题集原有的题） |
| GET | `/records`、`/records/{id}` | 练习记录列表（仅未归档记录；归档数据只进仪表盘统计；每条含 `kind`，`'wrong_book'` 为错题练习记录）/ 详情（含 `printed`、`printed_at`，按 id 可读到归档记录——数据不删） |
| DELETE | `/records/{id}` | 删除练习记录及关联作答 |
| DELETE | `/records/{id}/questions/{n}` | 删除该记录里的第 n 题（n 是记录详情里显示的 1 起题号）：作答、草稿、结算一并删除，科目/每日/考点统计同步回扣，错题本与薄弱点按剩余历史重算，剩余题号重排为 1..n；删到 0 题时整条记录一并删除（返回 `deleted`，无 `remaining`）；题集不动。响应 `{deleted, session_id, question_number, remaining, summary}` |
| POST | `/records/{id}/printed` | 标记该已提交记录已触发打印；幂等，首次时间保留 |
| GET | `/wrong-book` | 错题本：未划掉的错题（按最近一次交卷时间倒序，题面为入本快照）+ 进行中错题练习状态；只统计真题 / 时政 / 模拟卷来源，其余来源不入本 |
| POST | `/wrong-book/practice` | 开始或继续错题练习：错题本组成练习会话（不挂题集），作答 / 暂停 / 交卷走既有 `/practice-sessions/{id}` 流程；已答够 10 题即可提前交卷，只归档已作答的题（未答留在错题本）；交卷答对的题从错题本划掉，生成 `kind='wrong_book'` 练习记录 |
| DELETE | `/wrong-book/{question_id}` | 从错题本和进行中的错题练习会话同步删除指定题目 |
| GET | `/progress`、`/weak-points` | 进度 / 薄弱点 |
| GET | `/ai/sessions/latest/detail` | AI：最近一次已提交练习详情 |
| GET | `/ai/wrong-answers/latest?limit=` | AI：最近错题 |
| GET | `/ai/weak-points/summary?subject_id=` | AI：薄弱点聚合 |
| GET | `/ai/progress/summary` | AI：进度聚合 |
| GET | `/answer-edits/latest?question_number=N` | 定位最近练习中的某题 |
| POST | `/answer-edits/latest/verify` | 只读核实第 N 题：比较题库正解、作答与复核答案，不写入 |
| POST | `/answer-edits/latest/fix` | 统一改答案：先纠正题库正解（如错），再纠正本次作答（如错） |
| POST | `/answer-edits/refresh-snapshots` | 把一套已提交练习的题面快照刷新为题库当前内容：只改题面呈现与标准答案，不动作答、判定与统计 |

### 审计结论

- 无重复冲突路由：同一"方法 + 路径"只注册一次；未发现同一路径被两条分支同时覆盖的情况。
- 语义相近但口径不同的 AI 包装入口（有意保留，不算重复）：`/ai/sessions/latest/detail` 是 `/records` 的"最新一条已提交"窄入口；`/ai/weak-points/summary`、`/ai/progress/summary` 是对应通用接口的 AI 聚合口径；`/ai/wrong-answers/latest` 提供按提交时间倒序的错题口径，通用接口没有等价参数。
- 已知缺口（待办，非缺陷）：列表类接口没有分页；`GET /subjects/{sid}/questions` 的题目 DTO 不含作答计数，判断"未作答"目前用 `/ai/topics/{tid}/question-summary` 或练习记录推导。

## 题目管理（题库 CRUD）

题目 DTO 字段：`id`、`subject_id`、`topic_id`、`question_type`、`stem`、`stem_format`、`explanation`、`explanation_format`、`weight`、`revision`、`created_at`、`updated_at`、`error_tags[]`、`plot_expressions[]`、`options[]`（`id`、`option_key`、`content`、`content_format`、`is_correct`、`sort_order`）、`assets[]`（`role`、`option_key`、`path`、`mime`、`sort_order`、`alt`）。

### 按科目列题目

```http
GET /subjects/{subject_id}/questions
GET /subjects/{subject_id}/questions?topic_id={topic_id}
```

返回 `{"questions": [...]}`，按 `updated_at` 倒序。

### 查询单道题目

```http
GET /questions/{question_id}
```

返回 `{"question": {...}}`；题目不存在或已删除返回 404。

### 新建 / 整体覆盖保存

```http
POST /questions
Content-Type: application/json
```

请求体必填：`subject_id`、`question_type`、`stem`；可选：`id`、`topic_id`、`stem_format`、`explanation`、`explanation_format`、`weight`、`error_tags`、`plot_expressions`、`options`、`assets`。带 `id` 时按该 id 整体覆盖（`revision` +1），不带 `id` 时新建。`options`、`assets` 必须整组提供：未提供会清空对应内容。写入后会同步所有相关历史作答快照，并在标准答案变化时重算对应判定。响应 `{"written": true, "question": {...}, "snapshot_sync": {...}}`。

### 局部更新

```http
PUT /questions/{question_id}
Content-Type: application/json
```

只修改请求体中出现的字段，其余保持不变；`options`、`assets` 仅在显式提供时才整组替换（不提供就不动现有选项）。适用于改题干、改解析、修正答案标签等日常调整。`revision` +1；写入后会同步所有相关历史作答快照，并在标准答案变化时重算对应判定；题目不存在返回 404。响应 `{"written": true, "question": {...}, "snapshot_sync": {...}}`。

### 删除题目

```http
DELETE /questions/{question_id}
```

删除后题目在题库、题集、专题摘要、统计等所有链路中不可见（实现为 `deleted_at` 标记，应用内等同删除）。id 不存在返回 404。

### 新建题集

```http
POST /question-sets
Content-Type: application/json

{"subject_id":"legacy-subject-…","title":"数量关系·数列·第1套","question_ids":["question-…","question-…"],
 "source":"ai_generated","difficulty":"high"}
```

题目本身先经 `POST /questions` 入库，本接口只做「已有题目拼成一套」。
`subject_id`、`title`、`question_ids` 必填；`source` 取 `manual`（默认）/`ai_generated`/`ai_special_import`，
只有 `ai_special_import` 与导入类来源会进错题本；`difficulty` 取 `low`/`medium`/`high` 或省略。

整批校验、整体写入：任一题目 id 不存在（或已归档）返回 404 `QUESTION_NOT_FOUND` 并带 `missing`；
任一题不属于该科目返回 400 `SUBJECT_MISMATCH`；同一请求内 `question_ids` 重复、超过 200 题、
标题超 100 字均返回 400。失败一律 `written=false`，不留下半套题集。
成功返回 `question_set.id/question_count/question_ids`，题型与权重沿用题目自身。

### 题集列表与删除

```http
GET /question-sets
DELETE /question-sets/{set_id}
DELETE /question-sets/{set_id}/questions/{question_number}
POST /question-sets/{set_id}/reset
```

`DELETE /question-sets/{id}` 只删除题集本身及其条目关联，**不会删除题目**；题目仍保留在题库中。若要连题目一起清理，需先按题目 id 调用 `DELETE /questions/{id}`。

`DELETE /question-sets/{set_id}/questions/{question_number}` 只从这一套题里移除页面题号对应的题，题库里的题目本身不删除，也不影响其他题集。进行中的这套练习会同步移除该题及其作答、即时判定和手写草稿，并重新编号；已提交历史记录保留。至少保留一道题，不能移除最后一道。

`POST /question-sets/{id}/reset` 清空该题集下进行中和已提交练习的作答、草稿及记录，保留题集和题目，并重建统计缓存；操作不可恢复。

### 批量改题集标题

```http
PUT /question-sets/titles
Content-Type: application/json

{"sets": [{"id": "set-xxxx", "title": "数学1·2018年真题"}, {"id": "set-yyyy", "title": "时政·2026年1月"}]}
```

只改题集的显示名，**题集 id、题目 id、题目内容、已有作答与统计一律不变**——改名不是重建题集。历史记录页显示的题集名来自 `practice_sessions.question_set_title`，改名时会按 `question_set_id` 一并同步，同一套题不会出现两个名字。

约束：一次最多 200 条；`id` 和 `title` 都必填，标题最长 100 字；同一次请求里不能有两个题集改成同一个名字；库内与其它题集同名不拦（删一套再出一套是题库常态）。任一 `id` 不存在则整批不写并返回 404。

响应 `{"ok": true, "operation": "question_set_rename", "written": true, "renamed": [{"id", "title", "old_title", "changed"}], "renamed_count": n}`。

改名口径：题集 id、题目 id 原本由标题哈希派生，改名后 id 与新标题脱钩，历史记录与统计仍挂原 id，不会分裂。导入链路已下线，改名是题集标题的唯一变更入口。

## 题集详情

```http
GET /ai/question-sets/{set_id}/detail
```

返回完整题集、题干、选项、正确答案、解析、权重和易错标签，供 AI 复习与生成讲解使用；答题页的学习模式也走这一个接口。

## 学习资料与思维导图

学习资料统一通过 Practice API 操作，AI 不直接读写数据库，也不调用本地同步脚本。普通资料和思维导图都存放在统一的资料接口中；思维导图使用专门的 `/ai/mindmaps` 接口，内容为 JSON 对象。

AI 处理学习资料时遵循：先读取现有资料，再局部整理，最后按用户明确要求写入；不得把聊天内容自动写入资料库。新增、覆盖和删除都属于写操作，必须先说明影响并取得用户确认。

### 查询资料列表

```http
GET /materials
```

可返回资料的 `id`、`title`、`remark`、`material_type`、`category`、`revision` 和更新时间。需要正文时再查询详情。

### 查询资料详情

```http
GET /materials/{material_id}
```

返回资料元数据和完整 `content`。

### 保存普通资料

```http
PUT /materials/{material_id}
Content-Type: application/json
```

请求体至少包含：`title`、`content`；可选：`remark`、`material_type`、`category`、`expected_revision`。接口负责保存资料内容，具体响应以实际 API 返回为准。

### 思维导图约束

思维导图内容至少包含：`type: "mindmap"`、非空 `nodes` 和有效 `roots`。

节点字段 `text`、`overview`、`points[].title / summary / detail` 支持 LaTeX 数学公式：行内用 `$...$`，整行用 `$$...$$`，与题库 `markdown_math` 同一套标记，不另设格式字段。网页端按内容检测渲染——文本里出现公式标记才走公式排版，纯文本原样显示。数理类导图的考点一律写成 LaTeX，不用 `(x^α)'=αx^{α-1}` 这类 Unicode 拼出来的伪公式。

### 查询导图列表

```http
GET /ai/mindmaps
```

### 查询导图详情

```http
GET /ai/mindmaps/{mindmap_id}
```

返回标题、分类、版本号、时间和完整 `content`。

### 新建导图

```http
POST /ai/mindmaps
Content-Type: application/json
```

请求体：`title`、`content` 必填；可选 `id`、`remark`、`category`。新建返回 `written: true` 和完整导图。

### 修改导图

```http
PUT /ai/mindmaps/{mindmap_id}
Content-Type: application/json
```

请求体必须包含新的 `content`；可选 `title`、`remark`、`category`、`expected_revision`。提供 `expected_revision` 时版本不一致会拒绝覆盖。

### 删除导图

```http
DELETE /ai/mindmaps/{mindmap_id}
Content-Type: application/json
```

不需要 `confirm` 字段；可选 `expected_revision`。删除为后端软删除，返回 `written: true`、`deleted: true`。

导图操作的 JSON 结构校验、版本冲突和错误响应以实际 API 返回为准。

## 练习与复习

### 查询部分作答的未完成题集

```http
GET /practice-sessions/incomplete
```

动态返回所有 `in_progress` / `paused`、已答至少一题且仍有未答题的正式题集会话。响应 `sessions[]` 只含会话 ID、题集标题/ID、科目、状态、已答/总题数、开始时间和结算模式；**不返回题干、选项或答案，也不在接口中写死任何题集**。通常只有一条；若返回多条，调用方应按真实会话摘要选择，不能假定固定只有一套。

```http
PUT /practice-sessions/{session_id}/answers
```

批量保存作答：

```json
{"answers": [{"session_item_id": "...", "selected_answer": "A"}]}
```

整批校验后一次写入；`selected_answer` 传 `null` 表示清空该题作答。任一题不属于该会话、或会话已提交则整批不写并返回 404。保存只动作答草稿，不影响题目、会话或手写草稿。

```text
GET /ai/sessions/latest/detail
GET /ai/wrong-answers/latest?limit=50
GET /ai/weak-points/summary?subject_id=<subject_id>
GET /ai/progress/summary
GET /ai/topics/{topic_id}/question-summary
```

`/ai/sessions/latest/detail` 严格按：

```sql
status='submitted' AND submitted_at IS NOT NULL
ORDER BY submitted_at DESC LIMIT 1
```

### 错题本（错题回忆 / 错题练习）

前端「答题记录」页上方的两个模块共用一个错题本：

```text
GET  /wrong-book            # 错题回忆数据：{count, items[], open_session}
POST /wrong-book/practice   # 开始/继续错题练习：{practice:{session_id, kind, items}}
```

- **入本口径**：只统计整卷导入来源的错题——题集 `source ∈ {true_exam_import, current_affairs_import}`（真题与模拟卷走 `true_exam_import`，时政月度走 `current_affairs_import`）；题集已被删除的历史会话按标题兜底（含「真题」/「模拟预测」/ 以「时政·」开头），其余来源一律不入本。交卷时在同一事务里判定入库，历史错题由启动迁移一次性回填。
- **`items[]`**：按最近一次交卷时间倒序的未划掉错题，字段名与 `/records/{id}` 的逐题明细一致（`stem`、`options`、`explanation`、`selected_answer`、`correct_answer`、`question_set_title`、`submitted_at`），题面为入本时的快照。
- **划掉**：`POST /practice-sessions/{id}/submit` 对 `kind='wrong_book'` 的会话按判定写 `wrong_book.resolved_at`——答对划掉、再答错重新入本；普通练习答对不改错题本。删除该记录会撤销它产生的划掉；历史答案修正（`/answer-edits`、题库正解重判）会按该题最近一次错题练习交卷结果对齐。
- **练习会话**：`POST /wrong-book/practice` 幂等——已有进行中的错题练习会话就续用并按最新错题本补齐新题；会话 `question_set_id` 为空、`question_set_title='错题练习'`、`kind='wrong_book'`，交卷后与普通记录一样出现在 `/records`。错题本为空时返回 400 `WRONG_BOOK_EMPTY`。

### 数据归档口径

- **2026-11-24 起：交卷不再归档**。不论题集来源（真题/模拟/时政/专项精编/AI 出题/手工），提交的练习一律进 `/records` 与考点统计；历史遗留的 `archived_at` 已清空。
- **归档 = 打标不删数**（历史机制保留）：`practice_sessions.archived_at` 非空的记录不出现在 `/records`、仪表盘记录列表与 `/ai/wrong-answers/latest`，`/records/{id}` 仍可按 id 读取；现有数据里不再产生新的归档行。
- **统计分两套口径**：考点（`/progress`、`topic_metrics`、薄弱点）只算未归档会话；仪表盘（`/dashboard` 的 overview、今日、科目卡，`subject_metrics`、`daily_metrics`）永远全量。
- **错题本仍按来源判定**：只收真题/时政/专项精编（题集 source ∈ true_exam_import / current_affairs_import / ai_special_import）；AI 出题来源的题集答错不进错题本（记录照常显示）。

## 改答案（历史记录修正）

这组接口处理**已提交练习**，题号是页面题号，从 1 开始：默认定位最近一套已提交练习，三个接口都支持显式传 `session_id`（GET 走 query，POST 放 body）指定其他已提交会话。写入入口只有 `POST /answer-edits/latest/fix`；标准流程是：健康检查 → 用户明确授权 → POST 写入（核对用 `expect` 内联完成）→ `verified=true` 即成功，需要向用户报分数时才回读记录。

### 先核对目标

```http
GET /answer-edits/latest?question_number=N[&session_id=...]
```

响应 `answer` 包含：`session_id`、`question_set_title`、`submitted_at`、`position`、`stem`、`options`、`selected_answer`、`result`、`correct_answer`。缺省 `session_id` 时接口严格按 `submitted_at DESC` 选择最近一套 `status='submitted'` 练习，不能用"最近"之外的模糊猜测；传了 `session_id` 则严格按该会话定位（会话不存在、未提交或没有该题号都返回 404）。

### 统一修正（唯一写入入口）

适用：复核后发现"正确答案标错了"或"我答错了"，两类错误一次修完。

```http
POST /answer-edits/latest/fix
Content-Type: application/json

{"question_number": 7, "correct_answer": "A", "expect": {"stem": "由曲线 $y=\\sqrt{x}$", "correct_answer": "C"}}
```

`correct_answer` 是复核后的正确答案，也是整个请求的**判断基准**，接口依次做两件事：

1. **题库正解**：与 `correct_answer` 不一致就纠正（改 `is_correct`、题目 revision +1），同题历史快照的标准答案与每条作答的判定按新正解重算；一致就视为题库没错，不动。
2. **本次作答**：默认对齐到 `correct_answer`——答错或未作答的会被改成正解并记 correct；已答对就不再动。想把本次作答保持为非正解（记录"我确实选错了"）时才显式传 `selected_answer`。

两项与现状都已一致时返回 `409` + `error_code=ALREADY_AT_TARGET`（不备份、不写入），响应 `answer` 给出完整现状。有任一修改时：写前生成 SQLite 原生备份（统一 `exam.sqlite3.answer-edit.bak`，后一次覆盖前一次）→ 事务写入 → 重建目标会话计数、专题/科目/每日统计和薄弱点；响应 `verified=true` 即写入成功，`key_changed`/`answer_changed`/`affected_session_count` 说明各自改了什么。

`expect` 可选，作用是把"先 GET 核对再 POST"塌缩成一次请求：写了的字段必须与修改前的实际作答全部一致，任一不符即返回 `409` + `error_code=EXPECT_MISMATCH`，**不备份、不写入、不重算统计**；响应里 `mismatch` 逐项给出 `expected`/`actual`，`answer` 是完整的当前作答（等价于 GET 的返回）。可用字段：`question_id`、`question_set_title`、`position`、`result`、`selected_answer`、`correct_answer`、`stem`。比较语义：`stem` 按子串包含（给题干片段即可），`selected_answer`/`correct_answer` 忽略大小写与空白且 `null`/`""` 都表示未作答，`result` 取 `correct`/`wrong`/`unanswered`，其余精确相等。`expect.correct_answer`/`expect.selected_answer` 都指**修改前**的值，用来锁定"我复核的就是这一版"。省略 `expect` 则直接写入，仅在题号已确定无误时使用。

写操作不需要 `confirm` 二次确认字段。

### 修改非最近一套练习

带 `session_id`（body 字段，GET 为 query 参数）即可指定任意一套已提交练习，其余语义不变：

```http
POST /answer-edits/latest/fix
Content-Type: application/json

{"question_number": 8, "correct_answer": "D", "session_id": "session-xxxx",
 "expect": {"question_set_title": "公共基础知识·时事政治·第9套", "result": "wrong", "selected_answer": "A"}}
```

## AI 调用方式与备用命令

Practice 的专用 AI 工具（如 `practice_health`、`practice_api`）是推荐入口，**不要求调用方使用 `curl`**。工具内部负责 HTTP 请求和统一服务发现：

- 健康检查：优先调用 `practice_health`；
- 业务接口：优先调用 `practice_api`，传入 `method`、`path`；
- 只有在专用工具不可用、工具适配层故障或需要独立排障时，才使用 `curl`（或 Python `urllib`）直接访问本节所列 HTTP API；这只是备用方式，不是 Practice API 的强制要求。

直接使用 HTTP API 时无需认证头；使用统一服务状态动态发现 Practice 实际端口。

## 统一响应和错误

全部失败响应由 `runtime/pycore/util.py` 的 `fail()` 单点产出，形状固定：`ok=false` 恒带 `error` 与 `message`（同一句说明，前端只读 `error`，AI 侧读 `message`）；能机器分支时另带 `error_code`；逐项校验明细放 `errors`；`detail` 仅在需要结构化上下文（如导图版本冲突）时出现。接口不再自行拼失败字典。

校验失败：

```json
{
  "ok": false,
  "error": "question_number 必须是正整数",
  "message": "question_number 必须是正整数",
  "error_code": "INVALID_QUESTION_NUMBER"
}
```

能机器分支时一律靠 `error_code` 判断，不要匹配中文字句。

## 传输与缓存约定

后端是单进程 `ThreadingHTTPServer`，对外约定如下（改动任一条都会影响手机 WebView 的可用性）：

- **HTTP/1.1 + 长连接**：同一连接串行处理多条请求；handler 每条请求开头必须清掉上一条的正文缓存。
- **gzip**：JSON 响应 ≥860 字节且请求带 `Accept-Encoding: gzip` 时压缩；静态 JS/CSS/HTML/SVG/JSON 同理，压缩结果按 `(路径, mtime, size)` 在进程内缓存。两类响应都恒带 `Vary: Accept-Encoding`。
- **ETag 含变体**：静态 ETag 形如 `W/"<mtime_ns>-<size>[-g]"`，`-g` 表示压缩变体。`Cache-Control` 保持 `no-cache`（每次带 `If-None-Match` 回源），这是 WebView 里 JS/CSS 版本错配的唯一防线，不许改成 `max-age`。
- **请求体上限 2MiB**：超限返回 413 `PAYLOAD_TOO_LARGE` 并断开连接；正文不是合法 JSON 对象返回 400 `INVALID_JSON`（旧行为是静默当成 `{}`，调用方只看到「字段缺失」）。
- **HEAD**：与 GET 同一路由，只回头部不落正文。
- **历史前缀**：`apps/exam/` 仍被剥掉（日志实测仍有请求），不要删。
- **接口日志**：`~/AI/Core/state/api-logs/<port>.log`，超过 8MiB 滚动只留一份，超 32MiB 的旧文件直接丢弃；响应正文 >24KiB 时只记体积，不再二次序列化。

## 维护脚本与数据库边界

Practice 的所有业务写入，包括资料和思维导图批处理，都必须通过本 API；维护脚本不得导入 `sqlite3`、打开 `exam.sqlite3` 或执行 SQL。

`tools/` 只保留两类东西：`api_client.py`（薄客户端基座，只做拼请求与调接口）和 `self_check.py`（路由与错误形状自检）。业务规则一律写在后端接口里，不写在脚本里。

历史上的一次性迁移脚本（资料导入、思维导图重构与拆分、固定题集载荷生成）已完成使命并移出项目：资料导入脚本读取的前端资源文件本就不存在了，思维导图与题集改动也已落库。需要回看做法时从版本历史取，不要放回 `tools/`。

出题模块（AI 出题、题集导入、LLM 配置、wenzhi 蒸馏库、生成任务表）已整体下线，相关路由、mixins、文档与测试一并移除；以后加题只走题库页手改单题 `POST /questions`（或 `PUT /questions/{id}`），拼套题走 `POST /question-sets`。

改过实现层（响应形状、路由表、配置解析）后，在 `practice-back/` 下跑 `python3 -m unittest discover -s tests -q`：零依赖、可离线，后端没起时在线用例自动跳过。`tools/self_check.py` 是面向运维的在线自检，两者互补，不互相替代。

进程布局由 `practice-back/service.json` 单点声明（入口、解释器、运行时目录、日志目录、健康检查路径）；统一守护只登记项目根并按这份声明拉起进程，不再在自己代码里写死本项目内部路径。改入口文件名或日志位置时只改这份声明，守护侧无需跟改。

后端 `runtime/pycore/` 内的 SQLite 访问是 HTTP API 的实现层，属于正常内部事务，不是绕过接口。除后端实现外，禁止任何工具或调用方直接读写数据库。

## 当前适合继续接口化的能力

- 题目增删改查已补齐：`GET /questions/{id}`、`PUT /questions/{id}`（局部更新）、`POST /questions`、`DELETE /questions/{id}`，题目删除与题集删除均已入档；
- 后续如需批量作业，主要缺口是列表分页与题目 DTO 的作答计数（判断"未作答"目前靠 `/ai/topics/{tid}/question-summary` 或练习记录推导）；
- 不再为这些能力新增直接读写 SQLite 的 AI 脚本。
