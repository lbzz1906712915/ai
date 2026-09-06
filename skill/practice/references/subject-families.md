# Subject Families (Multi-Discipline)

**Shared pipeline** for all families: [generation-method.md](generation-method.md) (blueprint, stem types, overgenerate, dedup).  
This file only holds **family deltas** (evidence, format, how stems look). Do not fork a new skill per subject.

Topic names and IDs:按 `AI_API.md` 通过 Practice API 运行时查询；不假定 `topic-outline.js` 或其他旧路径存在。
Materials: for 军队文职 use `wenzhi` 技能的 `knowledge/`; for other subjects locate materials through the API or current project files.
Backend IDs and API details:只以 `~/Library/Application Support/DeepSeekHarness/ai/Project/practice/practice-back/docs/AI_API.md` 为准。

## 文职科目（军队文职考试）

> 出**军队文职**题目时，证据与知识库一律取自 `wenzhi` 技能，不引用本文件下方老 Crush/Practice 路径（那是 Practice 备考系统的）。

- **知识库**：`wenzhi` 技能的 `knowledge/`。**必须先读** `00-overview.md`（总览），再按科目只读对应一份文件（控制上下文）：
  - 公共科目 → `01-公共科目.md`（考点总纲）+ `05-扫描精华笔记.md`（扫描精华：成体系考点 + ★考点指数 + 题型出题思路，出公共科目前**建议连读**，题型映像在 05 第4节）
  - 数学1 → `02-数学1.md`
  - 面试 → `03-面试与体测.md`
  - 岗位/招考/选岗 → `04-岗位与招考信息.md`
- **科目族归属**：文职公共科目对应下方公共基础、言语、数量、判断、资料；文职数学1对应数学。具体可用科目和考点以 API 运行时结果为准。
- **证据优先级**：官方大纲（`wenzhi` 技能 `knowledge/00-overview.md` 六节）→ 技能知识库考点 → 运行时发现的本地资料（手机 `/sdcard/...` 仅手机端可用）。
- 命题目标、分值、时间以 `wenzhi` 技能 `knowledge/00-overview.md` 为准，不臆造。

---

## Family Map

| Family | Practice subjects (examples) | Evidence priority | Default `*_format` | Time (weight sum 30) |
|--------|------------------------------|-------------------|--------------------|----------------------:|
| 公共基础 | 公共基础知识 | 大纲分析 + `/materials` + 模拟卷风格 | `plain` | 900 s |
| 言语 | 言语理解与表达 | 大纲题型 + 模拟卷语料风格 | `plain` | 990 s |
| 数量 | 数量关系 | 大纲题型 + 模拟卷计算路径 | `markdown_math` when formulas | 1500 s |
| 判断 | 判断推理（若已建科） | 大纲题型 + 模拟卷 | 图题见 assets；定义/逻辑 `plain` | 1500 s |
| 资料 | 资料分析（若已建科） | 模拟卷材料结构 + 统计口径 | `markdown_math` for rates | 1800 s |
| 物理 | 力学（及热/电/光/近代等 topic） | 大纲知识点 + 公式资料 | `markdown_math` | 2100 s |
| 数学 | 高等数学、线性代数 | 大纲知识点 + 既有题避免重复 | `markdown_math` | 2700 s |

If a subject is missing from backend, **do not invent** `subject_id`/`topic_id`. Create only when the user explicitly asks to extend taxonomy; otherwise generate within existing subjects/topics.

## Evidence Rules By Family

1. **Outline authority**: `wenzhi` 技能 `knowledge/00-overview.md` 指向的官方大纲；缺资料时运行时定位，不能假定旧目录存在。
2. **Knowledge evidence**: `wenzhi` 技能的 `knowledge/`、Practice `/materials` 与按 `AI_API.md` 查询的 `/ai/mindmaps`。
3. **Style/frequency only**: 已验证可用的本地模拟卷；Mock keys ≠ sole truth.
4. **Local only**: no guessed web URLs; no fabricated statute numbers.

## Drafting Patterns

### 公共基础（概念/时政/国防/史地文）

- Stem: 原理辨析为主，**鼓励**俗语/典故变体、短场景、生活例；会议表述、国防军队要点等同理。
- **题干风格**：忌整套干问「××的含义是」。优先「给一个小情境 → 问体现哪一原理 / 错在哪」；定义题穿插即可。材料中的例子是灵感库，**必须改写**后再用。
- **材料用法**：抽原理 + 易混对 + 例子钩子；**不得照抄**资料情节与成题句。同一原理可多套重复考，须换问法/场景/干扰组合。
- Options: **同型同量**（结构一致、字数接近）；正确项不得明显更长/更“标准表述”。细则与遮干检验见 [options-chain.md](options-chain.md).
- Distractors: 优先挂**易混淆知识点**（概念对张冠李戴，不绑死某一个故事）；至少两项为近邻考点混淆，禁止三项胡言乱语衬一项正确。
- **错项收网（新套）**：埋雷干扰对应的易混对，在同套后文独立题干再考一次；见 [options-chain.md](options-chain.md)。不返工历史套 unless 用户点名。
- Explanation: state the principle, why correct, why each wrong option fails (short; 可点出混淆的是哪一对概念).
- Use `plain` unless a formula appears.

### 言语理解与表达

- Prefer authentic-looking short passages (self-contained; no “见上文”).
- 选词填空: collocation + context; 4 options near-synonym traps.
- 片段/主旨/意图: one clear logical focus; avoid multi-center passages.
- 语句排序: explicit cohesion cues (指代、关联、时间、话题链).
- Never require external cultural trivia beyond the passage.

### 数量关系

- 数字推理: state the sequence fully; one primary pattern; avoid ambiguous multi-pattern items unless weight 3 and only one option fits.
- 数学运算: engineering, travel, probability, combinatorics, geometry; keep weight-1 within ~3 calculation steps.
- Mark all math with `$...$` / `$$...$$` and `markdown_math`.
- Load [reasoning-review.md](reasoning-review.md).

### 判断推理

- 图形推理: if SVG/assets used, follow diagram checks in reasoning-review; otherwise describe features only when no figure is provided (prefer real assets).
- 定义判断: definition must list clear 要件; options test missing/extra conditions.
- 逻辑判断: formalize premises; one valid conclusion; classic fallacies as distractors.
- Do not invent unsupported causal statistics.

### 资料分析

- Provide self-contained mini tables or concise text stats inside the stem (or assets).
- Ask growth rate,比重, multiples, contributions with consistent base periods.
- Options should be numerically close for weight 2–3 (estimation traps).
- Explain exact formula then numeric path; load reasoning-review for calc items.

### 物理 / 数学

- Always `markdown_math` when symbols appear.
- Physics: object → coordinates → forces/constraints → equations → units.
- Math: state domain/assumptions; short clean derivation in explanation.
- Load [reasoning-review.md](reasoning-review.md).
- Diagram assets must not leak or contradict the key.

## Topic Selection Across Families

- User names one topic → single-topic 20-set for that topic only; topic ID 按 `AI_API.md` 的查询接口运行时获取。
- User names a subject only → prefer weaker/low-count topics；是否支持多考点由 `AI_API.md` 的当前载荷规则决定。未明确支持时，一套题只使用一个运行时有效的 `topic_id`。
- User names a family (“出一套公共基础”) → pick one non-mastered topic with best evidence coverage, or generate sequential sets per topic if user wants breadth.
- Never mix math formulas into pure civic stems without need.

## Title And File Naming

- Title: `{科目}·{考点}·第N组`
- Upload path: `~/Library/Application Support/DeepSeekHarness/ai/Project/practice/practice-back/runtime/uploads/`
- Prefer ASCII-ish prefixes in filenames when helpful (`gonggong_`, `gaoshu_`, `lixue_`) but titles remain Chinese.