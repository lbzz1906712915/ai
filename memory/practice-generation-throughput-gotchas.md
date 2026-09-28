---
name: practice-generation-throughput-gotchas
description: 出题流水线两处会静默拖死整套任务的口径：bai 的 thinking 载荷必须按模型分（GLM 关不掉、qwen 必须关），长度闸门必须按渲染后可见字符算（LaTeX 标记不占字）
type: project
scope: repo
created: 2026-09-25
updated: 2026-09-25
---

**Fact:** 用户把出题模型从 tokenhub/glm-5.3（额度 403）切到 `bai / qwen3.8-flash` 后，第一次真跑整套任务失败：`gen-827f5f733b15489899beda613648cc32` 报「20 批后仍只有 19 题可用」。两处独立根因：

1. **`llm._thinking_payload` 按服务商一刀切**：老规则「bai 一律 `{"type":"enabled"}`」当初是为 GLM 写的实测结论（GLM 传 disabled 直接 400），但它把 qwen 也一起强制开思考。实测同一批 5 题数学：enabled 278s / completion 18086 token（其中大量 reasoning），disabled 31s / 1971 token；不传字段更差（2 题小请求就多烧 958 reasoning token、耗时翻倍）。批次耗时因此压到 300s 墙钟（`LLM_CALL_WATCHDOG`）上反复重试，一整套还没生成完就把每套 30 分钟的 `TASK_TOTAL_TIMEOUT` 烧光。现按「服务商 + 模型名」决定：bai 且模型名含 glm → enabled；bai 其他模型 → 调用方要 disabled 就显式发 disabled。
2. **`generation._visible_len` 把 LaTeX 标记当字计数**：只去了 `$`，于是 `$\begin{vmatrix}1&2\\3&4\end{vmatrix}$`（渲染后只是 4 个数字）算 30 多字。数学解析爱写展开式，「解析 4–80 字」「选项 ≤40 字」闸门成批误杀——那次失败的 20 批里 15 条剔除原因就是「解析长度须在 4–80 字」。现先剥环境名/控制序列/`{}`/矩阵的 `&` 与 `\\` 再计数，阈值本身没放宽。

**Why:** 两处都不是"题目质量问题"，而是**测量口径错**：一个是给某个模型写的经验被当成服务商通用规则，一个是把源码长度当渲染长度。它们只会让任务慢慢死掉（补批、重试、超预算），日志上看像"考点库存饱和"，很容易被人往错误方向修。

**How to apply:** 换出题模型时先跑一批实测耗时与 completion token，再决定要不要动 `LLM_CALL_WATCHDOG / WAVE_MEMBER_BUDGET / TASK_TOTAL_TIMEOUT`——预算数值不该跟着模型漂。加长度类闸门一律用 `_visible_len`，不要用 `len()`。口径钉在 `tests/test_llm_thinking_payload.py`（5 例）与 `test_ai_generation.py:GateTest.test_latex_markup_not_counted_in_length_gate`。修完的对照实跑：同一任务原地重试后 11 批、每批 10–37s 完成导入，复核 24 题剔 4 题（全 answer 类），`result.math_ratio` = 计算 20 / 概念 0。
