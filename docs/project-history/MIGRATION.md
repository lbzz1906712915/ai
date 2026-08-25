# MobileClaw 迁移记录

> 记录从 Crush 迁移到 OpenClaw（MobileClaw 资产库）的决策、现状与还原要点。
> 最新更新：2026-08-04

## 背景

用户之前用独立 AI 系统 **Crush**（手机 Termux 上的 CLI），后来改用手机上运行的 **OpenClaw**（`openclaw-termux-zh`，数据目录 `/root/.openclaw/`）。为保留并迁移 Crush 的记忆/技能/工具，建立了本仓库 **MobileClaw**（私有）作为 OpenClaw 的完整资产库与备份还原点。

## 核心决策

1. **去掉 CrushBridge 中间商**：CrushBridge 原用于让 Crush 程序（非 Agent）通过 HTTP 桥接到 Sync/Practice。OpenClaw 本身就是 Agent，可直接调用后端原生 HTTP API。**已实测验证**：Practice 后端 `practice_backend.py` 直连成功（`127.0.0.1:19531`，`/api/v1/health` → ok，`/subjects` → 6 科）。
2. **局域网暂不考虑**：后端只绑定 `127.0.0.1`，若将来多端访问再议转发。
3. **Android 工具链暂不安装**：本机有 `adb`，无 Java/Gradle/SDK；等真正做安卓构建时再装。技能保留 build 脚本引用作占位。
4. **敏感资产分流**：
   - `Secrets`（私有，原 `private-secrets-vault` 已改名 `Secrets`）：SSH 私钥/公钥、API key、token、账号密码、设备/家居密钥等。
   - `MobileClaw`（私有）：仅非敏感资产（身份/记忆/技能/工具/规则）。

## 环境差异（Crush → OpenClaw/MobileClaw）

| 项 | Crush（旧） | MobileClaw（OpenClaw） |
|----|-------------|-----------------------|
| 全局规则 | `rules/global.md` | `workspace/AGENTS.md` + `SOUL.md` |
| 环境路径 | `rules/environment.md` | `TOOLS.md` |
| 技能 | `skills/*/SKILL.md` | `skills/*/SKILL.md`（已适配直连） |
| 长期记忆 | （无直接对应） | `MEMORY.md` + `memory/` |
| 工具 | `tools/`（crushbr/crush-cli 等） | 弃用（Crush 专属）；仅保留通用脚本 |
| Bridge/CLI 运维 | `crush-operations`、`crush-update` | 已弃用（标记 DEPRECATED） |

## 技能迁移状态

| 技能 | 状态 | 说明 |
|------|------|------|
| `practice-development` | ✅ 已适配 | 直连 Version；启动/停止/API 全改写 |
| `exam-question-workflow` | ✅ 基本直连 | 大部分已是 `127.0.0.1:19531` 直连；已清反斜杠路径 |
| `knowledge-archive` | ✅ 已适配 | 清 Windows/旧 python 路径；标注知识库根尚未建立 |
| `fix-from-root` | ✅ 已适配 | 去掉 crush-operations 引用 |
| `grill-me` | ✅ 通用 | 无需大改 |
| `project-development` | ✅ 已适配 | `~/crush/reuse` → `MobileClaw/reuse` |
| `crushsync-development` | ✅ 已标注 | Bridge 耦合部分标注已弃用；Android 构建待日后 |
| `crush-operations` | ⚠️ 已弃用 | 仅历史参考 |
| `crush-update` | ⚠️ 已弃用 | 仅历史参考 |

## Practice 直连（实测）

- 后端：`/storage/emulated/0/Crush/Project/practice/practice-back/runtime/practice_backend.py`
- 端口：`127.0.0.1:19531`
- 幂等启动：`practice-back/tools/ensure_practice.sh`
- 数据库：`.../runtime/data/exam.sqlite3`（22 表，6 科，真实数据）
- 裸 API：`/health` `/subjects` `/questions` `/materials` `/question-sets` `/practice-sessions` `/records` `/progress` `/weak-points`
- 前缀：`/api/v1/practice/*`（前端/老 bridge 同源），裸路径（本地工具直连）

## 待办

- [ ] 敏感资产归档进 `Secrets`（SSH 私钥/公钥、crush.json 的 api_key、crushbr.json token、ConnectionConfig 等）。
- [ ] 建仓推送 `MobileClaw`（私有）。
- [ ] 实践知识库根 `/storage/emulated/0/Crush/Project/files/knowledge/` 尚未建立，需时创建 `registry.md`。

## 还原要点

- 从本仓库取回身份/记忆/技能/工具 → 从 `Secrets` 取回涉密 → 参照 `TOOLS.md` 与本文调整路径。
- 运行时信息（session/日志/PID/动态端口）不入库，还原后按需重建。
