---
name: fangcun-thinking-effort-labels
description: 思考强度档位直接照抄 OpenCode 官方 variant id，不翻成中文、不写死档数
type: feedback
scope: global
layer: archive
created: 2026-11-27
updated: 2026-12-18
---

<!-- claim: id=C-2c1b6e kind=rule since=2026-11-27 links=- -->
### 思考档位照抄 OpenCode 官方 id，不翻译
模型思考强度档位直接显示 OpenCode 的 variant id（default / low / medium / high / max），不写成「默认／低／中／高」；档位照模型自己声明的 variants 摆，不写死。default 表示不带变体、交给提供商兜底，不是第四档。

**Why:** 用户原话「就用字母来命名吧，比如最高用Max；选项跟open code官方保持一致」。中文标签让用户误以为 OpenCode 只有固定四档，实际每个模型声明的档位各不相同。

**How to apply:** 档位标签一律取模型目录的 variants 原值；要加档或改名在 provider 模型元数据里做，不要在前端硬编码档位表或做中英映射。
