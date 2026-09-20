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
| 含公式的内容 | 正文写成 `$...$`（整式居中用 `$$...$$`），并把该字段标 `markdown_math` |
| 混合题集 | 按题目和字段分别填写，不能在 `plain` 字段中留下公式标记 |

题集 JSON 必须显式填写：

- `stem_format`；
- 每个选项的 `content_format`；
- `explanation_format`。

普通文字不要依赖默认值。

### 公式必须写成 LaTeX，光改格式标记无效（硬约束）

前端 `practice-front/public/js/render-content.js` 的渲染是**内容驱动**的：只有正文里真的出现成对 `$...$` 才会走 KaTeX，`markdown_math` 标记本身不产生任何渲染效果。因此：

1. 每个数学表达式（含函数、指数下标、区间、集合、比较式）都要单独用 `$...$` 包住，公式与中文之间留一个空格：`已知 $f(x)=x+1$，$g(x)=2x^{2}$，则…`。
2. 复合函数写成 `$(g\circ f)(x)$`（读作 g 圈 f，先算 f 再算 g），**禁止**写裸字符 `(g∘f)(x)`；同一条题干里的 `f(2)`、`g(1)` 等取值式也一律入 `$...$`。
3. 禁止在正文里出现裸 Unicode 数学字符：`² ³ ⁿ ∘ √ ≤ ≥ ≠ ∈ ∉ ∪ ∩ ⊆ ∅ ± ∞ π － −`。
4. 纯数字、纯中文、纯单位不包 `$`（`$3$`、`$\text{不存在}$` 这类是噪声）。
5. 分数用 `\dfrac{a}{b}`，根号用 `\sqrt{x+1}`、`\sqrt[3]{x-1}`，集合用 `\{x\in \mathbb{R}\mid x>0\}`，差集用 `A\setminus B`，定义域排除写 `$\mathbb{R}\setminus \{3\}$`。

常见 Unicode → LaTeX 对照（改写旧题也按这张表）：

| 原写法 | 正确写法 |
|---|---|
| `x²` `x³` `2ⁿ` | `$x^{2}$` `$x^{3}$` `$2^{n}$` |
| `(g∘f)(x)` | `$(g\circ f)(x)$` |
| `f⁻¹(x)`、`√(x-1)` | `$f^{-1}(x)$`、`$\sqrt{x-1}$` |
| `A∩B` `A∪B` `A＼B` `∅` | `$A\cap B$` `$A\cup B$` `$A\setminus B$` `$\varnothing$` |
| `x∈R` `x∉Q` `A⊆B` `≠ ≤ ≥` | `$x\in \mathbb{R}$` `$x\notin \mathbb{Q}$` `$A\subseteq B$` `$\neq \le \ge$` |
| `± ∞ π · × ÷` | `$\pm$` `$\infty$` `$\pi$` `$\cdot$` `$\times$` `$\div$` |
| `[2,+∞)` `（-1，3）` | `$[2,+\infty)$` `$(-1,3)$`（括号半角、逗号半角） |
| 全角 `－ ＋`、数学 `−` | 统一 ASCII `-` `+` |

校验与改后自检：正文含 `$` 却仍标 `plain`、或标了 `markdown_math` 却无 `$`，都算不合格；必要时把候选片段丢给 `practice-front/public/vendor/katex/katex.min.js` 的 `renderToString(片段,{throwOnError:true})` 跑一遍，解析不过就退回 `plain`。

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

公式题只把实际含公式的字段改为 `markdown_math`，不要把整套题无条件标成公式格式。数学题的载荷长这样：

```json
{
  "stem": "已知 $f(x)=x+1$，$g(x)=2x^{2}$，则复合函数 $(g\\circ f)(-2)$ 的值为（）。",
  "stem_format": "markdown_math",
  "options": [
    {"key": "A", "content": "$2$", "content_format": "markdown_math"},
    {"key": "B", "content": "$-1$", "content_format": "markdown_math"},
    {"key": "C", "content": "不存在", "content_format": "plain"},
    {"key": "D", "content": "$-2$", "content_format": "markdown_math"}
  ],
  "explanation": "先求 $f(-2)=-1$，再代入 $g$ 得 $g(-1)=2$；复合函数从右往左算。",
  "explanation_format": "markdown_math"
}
```

## AI 出题流程边界

- 进度、考点摘要、已有题目摘要：按 `AI_API.md` 查询；不直接读数据库。
- 需要读取或维护思维导图时，按 `AI_API.md` 的 `/ai/mindmaps` 接口操作；不调用本地同步脚本。
- 载荷结构和字段：按 `AI_API.md` 组织；本文件不定义接口之外的兼容字段。
- 校验和导入：严格按 `AI_API.md` 执行 `validate → import`。
- 认证、错误处理、覆盖确认、备份、事务和写后验证：只看 `AI_API.md`，本技能不重复推导或实现。
