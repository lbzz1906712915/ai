---
name: android-prototype
description: 创建可直接落地到原生 Android 的网页草稿；先定义真实 Android dp/sp、颜色、圆角、布局层级、控件类型和资源映射，再生成草稿并按 XML 参数验收。适用于用户要求网页草图、Android UI 设计稿或草稿与真机一致时。
---

# Android 可落地草稿

网页草稿不是独立视觉稿，而是原生 Android 布局的可视化预览。任何草稿参数都必须能一一映射到 Android XML/Kotlin，避免“网页看起来对、APP 落地后变样”。

## 路径硬约束（高于本技能其他交付习惯）

- HTML 草稿、Android 参数表、截图、一次性校验文件和其他中间产物，统一写入 `~/Library/Application Support/DeepSeekHarness/ai/.tmp/`；不得写入项目根、项目 `design/`、`tmp/`、`.tmp/` 或技能目录。
- 临时文件名必须带项目与用途，例如 `.tmp/DSHServiceManager-tool-page-draft.html`、`.tmp/DSHServiceManager-tool-page-android-spec.md`，避免跨项目覆盖。
- 只有用户确认并要求落地后，正式 XML、Kotlin、drawable、可长期维护文档才允许写入项目目录；确认前不修改正式 APP。
- 动手前先做路径预检：凡是草稿/规格/截图/一次性文件，目标路径不在 `~/Library/Application Support/DeepSeekHarness/ai/.tmp/` 就停止并改正；完成后复查项目 Git 状态，不能留下这些文件。
- 本节优先级高于“同目录交付”“同目录参数表”等默认写法；交付时用 `ai/.tmp/` 的完整路径告知用户。

## 固定流程

1. **先读真实项目**：读取项目 README、现有 XML、colors.xml、dimens.xml、drawable 和动态渲染代码；确认页面父容器、屏幕方向、最小宽度和现有主题。
2. **先定 Android 参数，后写 HTML**：所有尺寸以 `dp`，文字以 `sp`，颜色用 hex/resource，圆角用 `dp`，间距用 `dp`；HTML 只做这些参数的预览，不另起一套 px 设计。
3. **输出参数表**：草稿必须同时注明组件树、每个节点的 Android 类型/id、width/height、padding/margin、weight 或约束、背景 drawable、文字字号/颜色/行高、状态和数据字段。
4. **生成可操作草稿**：网页草稿支持真实点击、滚动和拖动；禁止用动画假装交互。草稿必须在目标手机宽度下验证，默认以 360/390/412dp 视口检查换行和列数。
5. **落地前核对**：逐项对照“草稿参数 → XML 属性 → Kotlin 绑定”，不得用旧容器、旧 drawable 或隐式主题值覆盖草稿参数。
6. **落地后验收**：构建后用 UIAutomator/控件树核对 resource-id、bounds、文字、层级和可见性；必要时截图只用于颜色和自绘细节。草稿与 APP 的差异必须按参数说明，不用“技术架构不同”搪塞。

## Android 与 HTML 映射

| Android | 草稿预览 | 约束 |
|---|---|---|
| `dp` | `px = dp × viewportWidth / referenceWidth` | 草稿必须声明参考宽度；禁止直接把 CSS px 当 Android dp |
| `sp` | CSS `font-size` | 草稿注明字号和粗细；系统字体缩放会影响实际高度 |
| `@color/name` | `#RRGGBB` | 颜色必须来自 colors.xml 或设计契约 |
| `@drawable/name` | `background/border/radius` | 圆角、描边、填充逐项对应；不得复用语义不同的 drawable |
| `LinearLayout weight` | flex/grid 等宽列 | 标出 weightSum、列数、gap 和最小宽度 |
| `ConstraintLayout` | grid/absolute-free flex | 不用绝对定位模拟约束；标出 start/end/top/bottom 关系 |
| `TextView` | text block | 标出 maxLines、ellipsize、lineSpacing、gravity |
| `ProgressBar` | progress bar | 标出 max、progress、track、fill、高度和数据字段 |

## 参数表最低要求

每个组件至少记录：

- `id`：与 Android resource-id 一致。
- `type`：真实 Android 控件类型。
- `parent/order`：父容器和同级顺序。
- `width/height`：`match_parent`、`wrap_content`、固定 dp 或 weight。
- `padding/margin/gap`：分别记录，不能只写“留一点空白”。
- `background`：drawable 名、填充色、边框色、边框宽度、圆角。
- `text`：文本、sp、颜色、粗细、最大行数、对齐方式。
- `state`：loading、空值、错误、在线、点击后状态。
- `binding`：API JSON 字段到控件的映射；缺失值必须有明确显示。

## 响应式规则

- 先选择真实设备参考宽度；手机界面默认按 360–430dp 验收。
- 2 列/4 列必须写出切换阈值和每格最小宽度，不用“自动适配”作为说明。
- `wrap_content` 仅用于内容确实决定尺寸的节点；卡片和指标块需要稳定视觉时使用明确 `minHeight`/约束。
- 父容器背景、子卡背景和页面背景必须分层定义；禁止 Android 页面保留旧外层卡片而草稿只画子卡。
- 草稿改变层级时，落地必须同步修改 XML 父子结构，不能只替换内部内容。

## 设计令牌

优先读取项目现有令牌。若项目没有，先声明一组可迁移令牌，例如：

```text
bg        #000000
panel     #151F28
card      #1B2835
cardInner #111A22
border    #344658
accent    #83C9F4
muted     #91A0B1
success   #70DEA7
```

草稿中的每个颜色、圆角和间距都必须引用这些令牌或明确说明是组件特例。

## 交付物

完成草稿时同时交付：

1. 写入 `~/Library/Application Support/DeepSeekHarness/ai/.tmp/` 的可直接打开 HTML 草稿。
2. 写入同一 `.tmp/` 目录、带项目名前缀的 `*-android-spec.md` 参数表。
3. 草稿中使用的 Android 映射注释。
4. 落地验收清单：XML 层级、resource-id、bounds、颜色、文字、动态字段和空值状态。

用户确认后才修改正式 APP；确认前只修改 `.tmp/` 下的草稿和规格文件。用户确认后落地完成，要删除一次性草稿和规格文件；用户明确要求保留时才转为正式设计文档。