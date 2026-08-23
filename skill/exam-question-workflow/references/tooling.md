# Practice AI 出题工具说明

现在的日常流程全部走 Practice HTTP API，不直接读写 SQLite。

## 运行时入口

- Base：`http://127.0.0.1:19531/api/v1/practice`
- 题集预校验：`POST /ai/question-sets/validate`
- 题集导入：`POST /ai/question-sets/import`
- 进度摘要：`GET /ai/progress/summary`
- 考点题库摘要：`GET /ai/topics/{topic_id}/question-summary`
- 题集详情：`GET /ai/question-sets/{set_id}/detail`

所有接口都需要有效访问令牌。完整请求和响应见 Practice 项目 `docs/AI_API.md`。

## 保留的离线工具

`$WORKSPACE/scripts/plan_check.py` 只做答案字母和权重计划检查，不读数据库、不写数据库，可以在正式生成题目正文前使用：

```bash
python3 "$WORKSPACE/scripts/plan_check.py" --plan B:1 A:1 C:1 D:1 ...
```

要求：20 题、答案 A-D 各 5、权重 1×12、2×6、3×2。

## 标准顺序

1. 调用进度摘要和考点题库摘要；
2. 使用 `plan_check.py` 检查 20 题计划；
3. 生成并人工/模型复核题干、答案、解析、选项质量和 `error_tags`；
4. 调用 `/ai/question-sets/validate`；
5. 根据 `errors` 修正；
6. 调用 `/ai/question-sets/import`；
7. 只有导入返回 `ok=true` 且 `verified=true`，才报告成功。

不要恢复通过脚本直接拼 SQLite、逐题 POST 或手动写 `question_sets` 的流程。旧的导入、改答案、题库查询、草稿转换和错题导出脚本已经删除。
