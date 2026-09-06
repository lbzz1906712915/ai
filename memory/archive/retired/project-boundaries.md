---
name: project-boundaries
description: 项目资料、动态状态和历史记忆的使用边界
type: project
scope: global
created: 2026-08-25
updated: 2026-08-25
---

# 项目资料边界

**Why:** 项目状态会变化，历史记录可能过时，不能把旧信息当成当前事实。

**How to apply:** 处理项目任务时先读项目目录和项目文档，再按需查历史；版本、端口、设备、服务和模型等动态信息必须实际检查。

- `~/Library/Application Support/DeepSeekHarness/ai`：AI 通用资产、技能和说明文档；该旧边界已被当前 AI 资产目录替代。
- `~/Library/Application Support/DeepSeekHarness/ai/Project/practice`：Practice 备考系统；该旧边界已被当前 AI 资产目录替代。
- `~/Documents/Secrets`：敏感凭据和私有配置，不读取内容进入普通资料。
- 历史过程只放在 `memory/archive/history/`，仅作追溯线索。
- 未确认的推演只放在 `memory/archive/dreaming/`，不能当作事实。
