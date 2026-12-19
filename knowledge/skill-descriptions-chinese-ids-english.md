---
name: skill-descriptions-chinese-ids-english
description: 技能描述用中文、技能 id 保持英文；与内置重复或属通用常识的自建技能删掉
aliases: 技能描述, 中文描述, 技能命名, report-page, github-asset-sync
type: feedback
scope: global
related: skill-store-directory-must-stay.md
layer: archive
created: 2026-12-04
updated: 2026-12-19
---

<!-- claim: id=C-8617ef kind=rule since=2026-12-04 links=- -->
### 技能描述写中文，技能 id 保持英文
**技能描述一律用中文写**，`animate`、`archify` 这类 id 保持英文（它是寻址凭据，改了失效）；与内置技能重复或只是通用常识的自建技能不留——`report-page` 与内置 `report` 重复、`github-asset-sync` 属于 AI 基础知识，均已删除。

**Why:** 用户说「我的这些技能描述能不能用中文？我看不懂」，确认中文不拖慢、同样意思更短后拍板全改，描述合计从约 1320 字降到 665 字。

**How to apply:** 新建或改技能时 description 用中文、写到能说清触发条件的最短长度；发现与内置能力重复或只是公共常识的技能，先提议删掉而不是留两份。
