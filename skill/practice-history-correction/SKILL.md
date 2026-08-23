---
name: "practice-history-correction"
description: "安全更正 Practice 历史作答并一致刷新全部派生统计。"
---

# Practice 历史答题修正与统计回刷

适用：用户明确指出某次**已提交**练习的某道题答案、正确答案或判分有误，要求更正并刷新统计。

## 已封装工具

工具位置：`~/Documents/practice/practice-back/tools/correct_history_answer.py`

### 只读核对

```bash
python3 practice-back/tools/correct_history_answer.py inspect \
  --session <会话ID> --question <页面题号，从1开始>
```

输出题集、会话状态、会话题目 ID、题号、原答案、正确答案、原判定、专题/科目、历史提交日期和易错标签。必须先运行此命令，核对目标无误后才允许更正。

### 更正指定答案并刷新统计

```bash
python3 practice-back/tools/correct_history_answer.py correct \
  --session <会话ID> --question <页面题号> --answer A
```

支持单选 `A`，多选 `A,B`。工具根据会话快照中的题型和正确答案重算正确/错误，避免人工指定相互矛盾的判定。

### 仅修正异常判分

```bash
python3 practice-back/tools/correct_history_answer.py correct \
  --session <会话ID> --question <页面题号> --result correct
```

仅适用于用户已经确认：答案和正确答案正确、只是历史 `result` 异常的情况。

### 使用其他数据库副本做测试

```bash
python3 practice-back/tools/correct_history_answer.py --db /tmp/exam-test.sqlite3 inspect ...
```

## 工具保障

- 默认数据库：`~/Documents/practice/practice-back/runtime/data/exam.sqlite3`。
- 只能修改 `status='submitted'` 的会话。
- 题号是页面题号，从 1 开始，脚本转换为 `sort_order = question - 1`。
- 修改前后以 `session_id + session_item_id + 原答案 + 原结果` 约束，目标在写入前被其他操作改变时会回滚。
- 使用 `BEGIN IMMEDIATE` 单事务；错误即 rollback。
- 不重跑提交接口，不删除或重建用户会话，也不碰无关草稿/题库。

## 统计重建策略

更正成功后，在同一事务内从权威数据重建受影响最小范围：

1. 目标 `practice_sessions` 的 answered/correct/wrong/unanswered 计数；
2. 目标专题 `topic_metrics`（所有已提交答案按专题重新聚合）；
3. 目标科目 `subject_metrics`（所有已提交会话重新聚合）；
4. 目标会话 `submitted_at` 对应日期的 `daily_metrics`（绝不写到当前日期）；
5. 目标专题 `weak_points`（从已提交答案快照按时间重放易错标签规则）。

这是重建受影响范围，而非单纯 `+1/-1`，可以防止过去曾手工修改过记录时统计继续漂移。

## 操作流程

1. 先健康检查：`GET http://127.0.0.1:19531/api/v1/health`。
2. 通过记录 API 或用户指定信息定位会话；不要按“最近”猜测后直接写库。
3. 运行 `inspect`，对照题集、题号、原值和目标值。
4. 用户已明确授权这次真实历史数据修正后，运行 `correct`。
5. 回读 `inspect`；再读取 `GET /api/v1/practice/records?limit=<small>`，确认会话统计已刷新。
6. 向用户汇报：题集/题号、原答案/判定→新答案/判定、会话统计变化及已重建范围。

## 禁止事项

- 没有用户明确指定修正内容时，不写真实答题记录。
- 不跳过 `inspect`。
- 不将 daily_metrics 写到今天；必须以被修正会话的提交日期为准。
- 不手工只改 `practice_answers` 而漏掉会话、专题、科目、每日统计或弱项。
- 不使用默认端口 19530；本机后端通常为 `127.0.0.1:19531`。
