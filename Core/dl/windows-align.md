# Windows 守护对齐单（lite 版）

同一份代码，Windows 上只多一个 `GUARD_EDITION=lite`：接口面、单元页、排班表都按这张表裁剪，
范围外的入口在门口就 404，`/help` 里也不显示。

## 现在的样子（Mac 上实测值）

| 项 | full（Mac） | lite（Windows） |
| --- | --- | --- |
| 管理面路由 | 全量 | 61 条 |
| 工具面路由 | 全量 | 12 条 |
| 受管服务 | 隧道 / 搜索 / bridge / opencode / mcp-hub | bridge / opencode-serve / mcp-hub |
| 定时任务 | 5 个 | 1 个（`opencode_distill` 记忆精炼） |
| 单元页 | 服务 / 任务 / 运行时 / 设备 / 项目 | 服务 / 任务 / 知识 |

保留：聊天（Bridge）、文件、规则、技能、模型库、受管单元与定时任务、记忆、归档、日志、自述。
裁掉：行情、B 站、联网搜索、分享、隧道、额度、密钥、浏览器、漫剧、语音输入、安卓构建与配对、
Git 推送、macOS 本机控制、安装包托管（`/dl`）。

## 给 Windows AI 的四组命令（可直接粘）

### 1. 核对安装

```powershell
Get-Content .\config.local.cmd
# 期望三行：GUARD_AI_ROOT=<数据根> / GUARD_EDITION=lite / GUARD_CONTROL_PORT=8888

(Get-ScheduledTask -TaskName FangcunGuard).State      # 期望 Running
Invoke-RestMethod http://127.0.0.1:8888/api/v1/discovery |
    Select schema, instanceId, host, platform, edition
# 期望 platform=windows、edition=lite、host=机器名
```

### 2. 核对裁剪（这些必须 404）

```powershell
$expect404 = @(
  '/status',
  '/api/v1/stocks/quotes?symbols=600346',
  '/v1/market',
  '/api/v1/browser/bookmarks',
  '/api/v1/vault/items',
  '/api/v1/tunnel/quota',
  '/api/v1/providers/credentials'
)
foreach ($p in $expect404) {
  try { Invoke-WebRequest "http://127.0.0.1:8888$p" -UseBasicParsing | Out-Null; "有应答（不该）: $p" }
  catch { "$($_.Exception.Response.StatusCode.value__)  $p" }
}

(Invoke-RestMethod 'http://127.0.0.1:8888/help?full=1').routes.Count    # 期望 61

(Invoke-RestMethod 'http://127.0.0.1:8888/api/v1/tools').tools.id
# 期望不含 manju（漫剧）：它全靠 /api/v1/manju/*，精简版已裁
```

`/status` 是 Mac 版的老入口，精简版没有；状态请读 `/api/v1/snapshot`。

### 3. 核对没有保活心跳

```powershell
(Invoke-RestMethod 'http://127.0.0.1:8888/api/v1/units?kind=task').units.id
# 期望只有 opencode_distill

Get-NetTCPConnection -State Listen -LocalPort 7000,7400 -ErrorAction SilentlyContinue
# 期望没有（隧道与搜索不在这台机器上）
```

这套东西不需要任何"保持在线"的动作：

- 定时任务里没有 `android_keepalive`（Mac 侧每 1.5 小时的连接保活）。
- App 的"上线信号"在 lite 设备上直接不发，不会再打一次必 404 的请求。
- 守护不做 mDNS 广播、不向 Mac 上报任何东西。
- 只有聊天页开着时 App 才保持一条 SSE（页内 15 秒一行 ping 是断线检测，不是保活连接）；
  退出聊天页就断，其余接口全是"点了才调"。

### 4. 手机怎么连

- App → 设置 → 设备 → 添加设备 → 手填 `IP:8888`（别指望 mDNS，Windows 防火墙与路由器都可能拦广播）。
- 聊天上游是 `opencode serve`：首条消息发出时 bridge 自动拉起，不用手工开；服务死了在单元页能看到。
- 精简设备不托管安装包：在它上面点「检查更新」会直接提示"精简版不托管安装包"，启动时静默跳过。

## 四件不要做

1. 不要把 `GUARD_EDITION` 改回 `full`：隧道、联网搜索、安卓构建这些在 Windows 上没有对应物，
   露出来就是一堆假入口。
2. 不要新建定时轮询，也不要把保活任务加回来：连接按需建立，不靠心跳维持。
3. 不要调用白名单外的接口，更不要为了"能用"把它们改成 200——那是设计上的边界。
4. 不要改端口 8888，除非同时改防火墙规则和 App 里已保存的设备地址。

## 出问题看哪里

```powershell
Get-Content "$env:USERPROFILE\AI\Core\state\guard.log" -Tail 100
schtasks /End /TN FangcunGuard; schtasks /Run /TN FangcunGuard
netstat -ano | findstr :8888
```

装好后的自检口径就一句：`/api/v1/discovery` 回 `edition=lite`、`/help?full=1` 61 条、
任务只有 `opencode_distill`、上面那批接口全 404。
