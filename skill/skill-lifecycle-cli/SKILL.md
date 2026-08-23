---
name: "skill-lifecycle-cli"
description: "用终端命令(而非审批界面)管理 OpenClaw 自身技能的完整生命周期。"
---

# Skill 生命周期 CLI 管理

## 适用场景

当本机用户**只能操作 Ubuntu 终端**、无法访问 OpenClaw 网页/审批界面时，AI 需要启用/更新/驳回自身技能提案，一律使用 `openclaw skills workshop` 终端命令，而不是 `skill_workshop` 工具的 apply/reject（后者依赖审批界面，用户碰不到）。

## 前置：确认命令可用

```bash
which openclaw
openclaw skills workshop --help
```

命令存在（`/usr/local/bin/openclaw`）即可。Skill Workshop 的纯 CLI 操作不依赖审批界面。

## 断言：启用前必须先核实提案处于可启用状态

执行任何 apply / reject / quarantine 前，先 `list --json` 确认：

```bash
openclaw skills workshop list --json
```

- 确认该 `proposal-id` 存在
- 确认 `scanState == "clean"`（有 critical 发现时绝不 apply）
- 确认 `status == "pending"`（apply 只对 pending 生效）

## 提案创建

### 新建技能

用 skill_workshop 工具 create 生成提案（写入 PROPOSAL.md + support_files），记录返回的 `proposal_id`。

### 更新现有技能

用 skill_workshop 工具 update/revise 生成/修订提案，同样记录 `proposal_id`。

## 用终端启用（apply）

```bash
openclaw skills workshop apply <proposal-id> --json
```

成功标准：输出 `"status": "applied"`，且 `target.skillFile` 指向 workspace 下的 `SKILL.md`。

失败典型：审批过期、提案非 pending。此时**不要反复重试同构命令**（见工作纪律），先 `inspect` 看原因。

## 查看提案详情

```bash
openclaw skills workshop inspect <proposal-id> --json
```

## 驳回 / 隔离（需用户明确授权才做）

```bash
openclaw skills workshop reject <proposal-id> --json
openclaw skills workshop quarantine <proposal-id> --json
```

这两个是负向操作，未经用户明确指示不使用。

## 验证落地

apply 后用 `read` 读取 `~/.openclaw/workspace/skills/<name>/SKILL.md`，确认内容与提案一致。

## 纪律

- apply/reject/quarantine 是改变运行环境的操作；**只有用户明确授权"启用/驳回这个技能"时才执行**。用户整体授权"我可以自主管理技能"不等于对每个提案都放行，仍要看提案是否合理、扫描是否 clean。
- 绝不把"已检查"说成"已启用"——只有确认 `status == applied` 才算真正启用。
- 提案 id 要落进当日 memory，便于之后可追溯。
