# Practice AI 出题工具说明

现在的日常流程全部走 Practice HTTP API，不直接读写 SQLite。

## 运行时入口

- Base：先从统一服务状态动态发现 Practice 实际端口，再拼接 `/api/v1/practice`
- 路由与调用约定：一律动态查询 `GET /help`，不依赖本文记忆
- 完整请求和响应见 Practice 项目 `docs/AI_API.md`

## 兼容备用：出题计划校验

写正文前用后端接口校验计划布局（只读、不接触数据库）：

```bash
POST {base}/ai/question-plans/validate
{"plan": ["B:1", "A:1", "C:1", "D:1", ...]}        # 20 个 "字母:权重"，或
{"plan": [{"key": "B", "weight": 1, "point": "考点"}, ...]}
```

要求：20 题、答案 A-D 各 5、权重 1×12、2×6、3×2；响应 `valid=true` 才继续。失败看 `errors` 和 `summary`（按权重/答案的题号分组）。

## 标准顺序

1. 调用进度摘要和考点题库摘要；
2. `POST /ai/question-plans/validate` 检查 20 题计划；
3. 生成并人工/模型复核题干、答案、解析、选项质量和 `error_tags`；
4. 调用 `/ai/question-sets/validate`；
5. 根据 `errors` 修正；
6. 调用 `/ai/question-sets/import`；
7. 只有导入返回 `ok=true` 且 `verified=true`，才报告成功。

不要恢复通过脚本直接拼 SQLite、逐题 POST 或手动写 `question_sets` 的流程。旧的导入、改答案、题库查询、草稿转换和错题导出脚本已经删除。
