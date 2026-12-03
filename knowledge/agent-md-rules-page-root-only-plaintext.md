---
name: agent-md-rules-page-root-only-plaintext
description: 规则页只读 AI 根目录的 AGENTS.md，且该文件用纯文本、一条规则一段、不留 Markdown 标记
aliases: 规则页, 规则清单, AGENTS 纯文本, 子项目规则
type: feedback
scope: global
related: agent-md-single-entry.md
created: 2026-12-04
updated: 2026-12-04
---

<!-- claim: id=C-5fe703 kind=judgment since=2026-12-04 links=- -->
### 规则页只认根目录那一份 AGENTS.md
**规则页只解析 AI 根目录的 `AGENTS.md`**，子项目（`agents/*`、`Project/*`）的 AGENTS.md 既不入列表也不能编辑；该文件用纯文本，一条规则一段、段间空行，不留星号与反引号。

**Why:** 用户发现列表混进了子项目的规则，要求「规则文件只读取根目录的 Agent MD」；随后要求去掉标记、按纯文本一条一条显示。

**How to apply:** 改规则页或规则接口只扫根文件，别把子项目规则并进来；编辑写回保持纯文本分段，不重新引入 Markdown 修饰。

