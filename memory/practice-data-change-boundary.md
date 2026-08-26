---
name: practice-data-change-boundary
description: Practice 真实题库、作答记录和统计的修改必须谨慎并遵循项目接口
type: project
scope: global
created: 2026-08-25
updated: 2026-08-25
---

Practice 的真实题库、练习记录和统计属于需要谨慎保护的数据；修改真实数据前应明确确认，接口格式以项目 `docs/AI_API.md` 为准，出题、校验和导入遵循 `exam-question-workflow`。

**Why:** 这些数据会影响用户历史和统计，错误写入可能造成不可逆的数据污染。

**How to apply:** 优先使用 Practice 项目自身 HTTP API，不直接改 SQLite；写入前确认目标和范围，并按项目文档及题目工作流校验。

来源：已退休的 Practice 项目边界说明、历史记录 2026-08-06。
