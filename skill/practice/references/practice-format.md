# Practice 题集载荷格式

Practice 的认证、接口、请求字段、响应、错误、写入确认和导入结果，统一以：

```text
~/Library/Application Support/DeepSeekHarness/ai/Project/practice/practice-back/docs/AI_API.md
```

为唯一依据。本文件只保留 AI 生成题集时需要遵守的内容格式，不重复维护后端实现细节。

## 题集基本要求

- 默认一套 20 道单选题，每题 4 个选项；如 `AI_API.md` 或用户明确要求不同，以其为准。
- 一套题通常对应一个 `topic_id`；科目和考点 ID 必须通过 API 运行时查询，不猜测、不沿用旧 ID。
- 权重默认按 `1×12、2×6、3×2` 组织；答案 A-D 尽量均衡。若后端校验规则或用户要求不同，以 API 文档为准。
- 题干、选项和解析必须自洽；每题只能有一个最佳答案。
- 不重复已有题干；防重复使用 API 提供的摘要，不把全库题目直接塞进对话。

## 内容格式

| 内容 | 规则 |
|---|---|
| 纯文字 | 使用 `plain` |
| 含 `$...$`、`$$...$$` 或数学符号的内容 | 使用 `markdown_math` |
| 混合题集 | 按题目和字段分别填写，不能在 `plain` 字段中留下公式标记 |

题集 JSON 必须显式填写：

- `stem_format`；
- 每个选项的 `content_format`；
- `explanation_format`。

普通文字不要依赖默认值；含公式时确保公式可正常渲染。

## 推荐载荷形状

```json
{
  "subject_id": "运行时从 API 获取",
  "topic_id": "运行时从 API 获取",
  "title": "题集标题",
  "questions": [
    {
      "weight": 1,
      "stem": "题干",
      "stem_format": "plain",
      "answer": "A",
      "options": [
        {"key": "A", "content": "选项A", "content_format": "plain"},
        {"key": "B", "content": "选项B", "content_format": "plain"},
        {"key": "C", "content": "选项C", "content_format": "plain"},
        {"key": "D", "content": "选项D", "content_format": "plain"}
      ],
      "explanation": "解析",
      "explanation_format": "plain"
    }
  ]
}
```

公式题只把实际含公式的字段改为 `markdown_math`，不要把整套题无条件标成公式格式。

## AI 出题流程边界

- 进度、考点摘要、已有题目摘要：按 `AI_API.md` 查询；不直接读数据库。
- 需要读取或维护思维导图时，按 `AI_API.md` 的 `/ai/mindmaps` 接口操作；不调用本地同步脚本。
- 载荷结构和字段：按 `AI_API.md` 组织；本文件不定义接口之外的兼容字段。
- 校验和导入：严格按 `AI_API.md` 执行 `validate → import`。
- 认证、错误处理、覆盖确认、备份、事务和写后验证：只看 `AI_API.md`，本技能不重复推导或实现。
