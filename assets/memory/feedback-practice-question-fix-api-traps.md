---
name: feedback-practice-question-fix-api-traps
description: 修正 Practice 题库正解/重算判定时的两个接口坑：correct_answer 字段被忽略、settle 不写选择草稿
type: feedback
scope: global
created: 2026-11-02
updated: 2026-11-02
---
改 Practice 题库正解有两条接口坑，文档里看不出来，只能回读验证：

1. `PUT /questions/{id}` 里的 `correct_answer` 字段会被**静默忽略**（接口还返回 200，revision 也涨了，看着像改了）。正解实际由各选项的 `is_correct` 派生，所以必须整份回传 `options` 数组（option_key/content/is_correct/sort_order）才能真正改正解，改完要回读选项确认。
2. 会话 DTO 里 `selected_answer` 取自作答草稿，`settled_result` 取自结算表，两者是分开的。`POST settle` 只写结算表、不写选项草稿；`DELETE .../answers/{session_item_id}` 只清草稿、不清结算行。所以「清掉旧判定再按新正解重算」之后，会话可能显示"未作答但判定 correct"——还得用 `PUT /practice-sessions/{session_id}/answers/{session_item_id}` 把用户原来选的那个选项写回草稿，才能既保留用户的选择又显示已作答。

**Why:** 2026-11-01 核实某题时先传 `correct_answer` 白改一轮才发现正解没动；随后 DELETE+settle 重算后会话的 `selected_answer` 变成空，误以为用户答案被改掉。多花的排查全来自没回读接口实际行为。

**How to apply:** 任何改正解/重算判定的动作都按「先改 options 带 is_correct → 回读选项 → DELETE 清旧判定 → settle 重算 → PUT 写回原选择 → 回读会话」六步走；每步后回读，不靠 200 回包当成功。与 practice-question-audit-method（怎么判断该改）、practice-record-integrity（改动要贯通题库与记录）配套。
