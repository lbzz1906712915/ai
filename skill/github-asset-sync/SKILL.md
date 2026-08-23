---
name: "github-asset-sync"
description: "私有仓统一盘点、提交和推送；支持 Practice 的分离 Git 元数据。"
---

# GitHub 私有资产同步

## 适用条件

用户明确说“同步到 GitHub”“推送所有私有项目”“备份到 GitHub”时执行提交和推送；只要求查看变动时只做盘点。

## 固定范围

| 名称 | 本地目录 | GitHub 私有仓库 |
|---|---|---|
| `MobileClaw` | `~/Documents/MobileClaw` | `lbzz1906712915/MobileClaw.git` |
| `Secrets` | `~/Documents/Secrets` | `lbzz1906712915/Secrets.git` |
| `practice` | `~/Documents/practice` | `lbzz1906712915/practice.git` |
| `crush` | `~/Documents/crush` | `lbzz1906712915/crush.git` |

只处理这四个登记私有仓；未登记的路径或仓库只报告，不扫描、不猜测。绝不处理公开仓 `CrushSync`。

登记私有仓内的改动一律推送，不按内容判断或跳过涉密文件。已登记秘密来源仅在本轮明确同步私有资产时复制：`~/.ssh/id_ed25519` → `Secrets/ssh/id_ed25519`。不创建本地备份副本。

## 分工

- 脚本：盘点、检查远程与分支、暂存、提交、推送并输出 JSON。
- AI：根据真实变动写每仓库简短提交说明；对未登记项目或来源说明情况并请求决定。

## 工具脚本

`skills/github-asset-sync/scripts/private_github_sync.py`

### 只读盘点

```bash
python3 skills/github-asset-sync/scripts/private_github_sync.py --report
```

只输出各仓库状态、变动、分支和远程，不写入、不提交、不推送。

### 同步

先根据盘点结果为每个有改动的仓库准备独立提交说明：

```bash
python3 skills/github-asset-sync/scripts/private_github_sync.py \
  --apply \
  --messages-json '{"practice":"更新题库与前端","MobileClaw":"同步技能与记忆","Secrets":"同步登记资产"}'
```

脚本逐仓检查远程和分支，必要时同步登记秘密来源，再暂存、提交和推送。无改动自动跳过；一个仓库失败不影响其他仓库。

## 异常与报告

- 远程不是登记仓或不在分支上：拦截，不推送。
- Git 索引、对象目录或权限出错：只报告阶段和原因，不擅自删改或重复尝试。
- 只按 JSON 结果汇报：已推送（仓库、短哈希、说明）、跳过、拦截或失败；只有 `pushed` 才算成功。
