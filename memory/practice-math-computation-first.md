---
name: practice-math-computation-first
description: 数学1 出题必须把概念装进计算里考，禁止纯概念背诵题；Practice 后端口径：提示词分档 + 无可算对象闸门 + 每套概念题 ≤2 道
type: feedback
scope: repo
created: 2026-09-25
updated: 2026-09-25
---

**Fact:** 用户 2026-09-25 定口径（原话）：「数学题尽量避免纯概念考察，多加入一些计算；就算要考察概念，也要在计算中考察。现在的出题技能是跟 Practice 系统内置的，不走 Harness」——所以改动落在 Practice 后端出题流水线，不是 agent 侧技能说明。实测证据：`数学1·行列式·第1套` 20 题里 11 题属背诵型（"符号 $|A|$ 通常表示（）"、"若交换两行，新行列式与原行列式的关系是"、"余子式 $M_{ij}$ 是如何得到的"），只有 9 题要真算。根因在提示词：12/20 个槽位被 `weight_hint=1` 提示成"基础记忆"，通用难度档位又写着"概念辨析为主"。

**Why:** 概念题只测记忆，算完再错才知道错在哪一步；文职数学的分值落在计算上。用户点明出题由 Practice 系统主导，说明改 agent 提示无效——必须让流水线自己带这条约束，否则换谁调用都一样出概念题。

**How to apply:**
- 规则文本（含改写对照）只有一份真相源：`ai/skill/practice/references/question-quality.md` 的「## 数学命题方式」，由 `pycore/wenzhi.py:math_technique_excerpt()` 读入（mtime 缓存，改文件即生效、无需重启），只注入数学类科目；文件缺失时 `MATH_RULES_FALLBACK` 顶上。
- 确定性下限在 `pycore/generation.py`：`is_math_object_free`（题干无 `$...$` 又无数字 → 硬闸门判死，`math_gate_errors`）、`is_math_concept`（命中背诵型问法或整句无计算问法）、`cap_math_concepts`（每套纯概念题上限 `MATH_CONCEPT_MAX=2`，超额的从候选池拿掉，while 条件不满足自动换角度补批）。数学卷三档难度改用 `MATH_DIFFICULTY_HINTS`（$w_1$ 一步代入、$w_2$ 两到三步、$w_3$ 含参数综合计算），本套计算/概念比写进任务台账 `result.math_ratio`。
- 独立事实复核对数学题带 `MATH_REVIEW_NOTE`：复核员必须自己算一遍再判 choice，没算过一律 `confident=false`。这条不是冗余：新口径下模型 5/5 都出成计算题，但一次探针里仍有 2～3 题解析算错（代数余子式符号、展开式算错），只能靠"真算的复核"拦。
- 真实题干分类样本钉在 `tests/test_ai_generation.py` 的 `MathComputationRulesTest`（11 概念 / 6 计算 / 3 纯文字）；改判定必须连带改这些样本。公共科目不受这套约束（时政等仍走 `exam-pattern.md` 的时政命题纪律）。
- 探针脚本 `ai/.tmp/verify_math_generation.py`：走真实 `_gen_generate_batch` 但不写库，用于验证提示词效果。
