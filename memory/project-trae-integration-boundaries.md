---
name: project-trae-integration-boundaries
description: TRAE 接入 AI 资产的边界：技能软链、规则软链、记忆私有格式走守护、MCP schema 新会话生效、会话删除只走 UI 且归用户操作
type: project
scope: global
created: 2026-10-25
updated: 2026-10-26
---
TRAE 只加载自身 `~/.trae-cn/skills/` 下的技能，SKILL.md 格式与用户资产仓库完全兼容，软链即可接入；Agent 硬约束经 `~/.trae-cn/user_rules/agents.md` 软链注入，软链断裂则规则静默失效。TRAE 自有记忆体系（`~/.trae-cn/memory`）为私有格式、不可直接写入，跨工具长期记忆一律放 `~/AI/memory` 并由守护 MCP 提供检索/查重/自检，守护没有记忆写入接口、写文件走本地直写。中枢 MCP 桥接的 schema 修改必须新开 TRAE 会话才生效，当前会话保留旧桥进程；桥进程（如 guard-hub）被手动杀掉后 TRAE 不会在当前会话自动重启，改完的桥代码要等 MCP 面板手动重启服务或新会话才加载，报 tool not found 时先查桥进程是否存在，不当作代码问题重查。定时任务新建会话只能使用 TRAE 全局最近一次选择的模型，无法单独为某个定时任务指派模型；要换任务模型只能改全局默认。

**Why:** 资产迁移与接入 TRAE 时逐项实测得出；软链断裂曾导致规则静默不注入、schema 改完在当前会话反复"不生效"被误判为桥接故障。

**How to apply:** 接入或排查 TRAE 资产时先核对三处软链与守护健康；改 MCP 清单后提醒需新会话验证，不在旧会话里反复重试。

会话管理边界（2026-10-25 实测）：Agent 窗口侧栏「任务列表」只显示**当前工作区**的会话，不是全局列表，跨工作区会话不出现在当前窗口，不要按侧栏行数与台账对齐、也不要试图在单窗口枚举全部会话。删除会话本体的唯一通道是 TRAE UI（目标行右键→删除任务）；CLI、URL scheme、内部 RPC、直删 snapshot/jsonl 文件、直改 sqlcipher 加密库均不可行（已排查排除，勿重复排查）。用户指令：agent 不做界面截图删除操作，提炼完成后输出待删会话清单（时间、标题、工作区、会话 ID），由用户手动删除；用户自己动手能完成的操作交给用户，不代做。`~/.trae-cn/memory` 下的 session_memory jsonl 是提炼原料，会话已完整落台账后原料即可由 agent 直接删除，删原料不影响其他资产。

**Why:** 定时提炼任务曾反复用 computer-use 找删除按钮、做行↔ID 对齐，因侧栏按工作区过滤而永远对不齐，多轮 token 消耗后仍未删成；用户明确改为"agent 出清单、用户手删"。

**How to apply:** 执行 trae-learner 清理环节时只输出清单和删原料，不启动 computer-use；看到"侧栏行数与台账不符"先想到工作区过滤，不当作异常去穷尽观测。

AGENTS.md 写入陷阱（2026-10-27 实测）：`~/AI/AGENTS.md` 经 `~/.trae-cn/user_rules/agents.md` 软链被 TRAE 规则通道托管，Edit 类文件编辑工具对它写入会静默失败——工具报告成功并展示新内容，磁盘实际未变。改这个文件一律 shell/python 直写并 grep 回读验证。`sync-agents-index.sh` 只重写标记块、不覆盖块外内容（曾背锅，已排除）；该脚本是 zsh 专用（`print -r` 内建），用 bash 跑会中途报错且部分失败。

**Why:** 同一处规则文案两次"改完又变回去"，先误疑同步脚本回写，实为编辑通道对该文件无效；不记录会反复浪费排查轮次。

**How to apply:** 凡改 AGENTS.md（含标记块外的硬约束条）直接 shell 写入+回读；跑同步脚本固定用 `zsh <脚本>`。
