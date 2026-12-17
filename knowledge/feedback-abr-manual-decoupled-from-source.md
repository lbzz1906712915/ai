---
name: feedback-abr-manual-decoupled-from-source
description: ABR 改名五峰按自研口径写文档，开发参考留本机 .reference
aliases: ABR算法说明书, 脱钩, 算法说明书, Eclipse
type: feedback
scope: global
layer: active
created: 2026-12-17
updated: 2026-12-18
---

<!-- claim: id=C-c0e846 kind=judgment since=2026-12-17 links=C-ea7646 -->
### ABR 算法说明书与旧材料脱钩
《ABR算法说明书》只讲算法本身，全文不出现来源软件名、版本号、程序集或反编译痕迹，公式与伪代码用中性表述，标题固定为 ABR算法说明书，与旧材料彻底脱钩。

**Why:** 用户明确要求说明书不要提及从哪个软件来的，只说算法本身，不要版本号，标题就叫 ABR算法说明书，要与之前的材料脱钩。

**How to apply:** 改写或生成这份说明书时先清掉一切软件来源与版本痕迹，标题固定用 ABR算法说明书。

<!-- claim: id=C-ea7646 kind=judgment since=2026-12-18 links=C-c0e846 -->
### ABR 改名五峰并按自研口径，开发参考留本机
ABR 项目改名「五峰」（wavefive），对外文档统一按自研表述，抹除安装包、来源厂商与反编译痕迹，不写被要求做的指向性动作；完整参考源码保留在本机项目根 `.reference/`（不入库，README 说明各目录），文档只供阅读，开发以参考源码为准。

**Why:** 用户指出沿用 Eclipse 有法律风险要改名并统一当自研；又强调文档是给人读的，真正开发要参考原本完整算法，要求保留并写 README。

**How to apply:** 改 ABR/五峰文档先清来源与指向性动作痕迹，名称只用五峰/wavefive；写实现前查 `.reference/` 逐处核对，别把参考源码提交入库或当复制源。
