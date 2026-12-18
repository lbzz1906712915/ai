# Windows 守护对齐单（lite 版）

同一份代码，Windows 上置 `GUARD_EDITION=lite` 裁剪接口面、单元页、排班表；
`scripts/build_dist.py --target windows` 打包时还会把这些功能的模块与 H5 资源直接从包里删掉
（不是只靠开关隐藏）：语音识别（asr/dictation）、漫剧追更、行情、浏览器、B 站、
安卓构建配对（wireless_adb）、macOS 本机控制（platform/macos、早听）、/dl 安装包托管、
mDNS 上线监听（android_mdns_listen）。范围外的入口在门口就 404，`/help` 里也不显示。

## 换包（这次必须做）

新包比旧包多带 `frpc\frpc.exe` 与 `app\config\frpc-windows.toml`，隧道改由守护托管。
同一个 zip 名字没变，判断新旧只看一条：解压目录里有没有 `frpc\frpc.exe`。

1. 先停掉这台机器上**原有那条独立的 frpc**（计划任务、快捷方式或手工开的进程）：
   同一条面板通道只能有一个客户端，留着会和守护拉起的那个抢 `bRNzmoTDEW1v`。
2. 解压新包覆盖原目录，重跑 `install.ps1`（`config.local.cmd` 会保留）。
3. 装完打印的地址应是 `http://8.137.212.122:57313`。

## 现在的样子（Mac 上实测值）

| 项 | full（Mac） | lite（Windows） |
| --- | --- | --- |
| 管理面路由 | 全量 | 64 条 |
| 工具面路由 | 全量 | 12 条 |
| 受管服务 | 隧道 / 搜索 / bridge / opencode / mcp-hub | 隧道 / bridge / opencode-serve / mcp-hub |
| 定时任务 | 5 个 | 1 个（`opencode_distill` 记忆精炼） |
| 单元页 | 服务 / 任务 / 运行时 / 设备 / 项目 | 服务 / 任务 / 知识 |

保留：聊天（Bridge）、文件、规则、技能、模型库、受管单元与定时任务、记忆、归档、日志、自述、隧道。
裁掉：行情、B 站、联网搜索、分享、额度、密钥、浏览器、漫剧、语音输入、安卓构建与配对、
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

### 3. 核对隧道（这台机器唯一的外部入口）

```powershell
# frpc 由守护托管（包内 frpc\frpc.exe），进程与单元页都该在
Get-Process frpc -ErrorAction SilentlyContinue | Select Id, Path
(Invoke-RestMethod 'http://127.0.0.1:8888/api/v1/units').units |
    Where-Object id -eq 'tunnel' | Select id, status

# 自述里应带自己的公网路由（57313），不是 16178
(Invoke-RestMethod 'http://127.0.0.1:8888/api/v1/discovery').services.'daemon-gateway'.routes

# 隧道日志
Get-Content "$env:TEMP\unified-tunnel.log" -Tail 50
```

公网端口与通道名在 `app\config\frpc-windows.toml`（面板「子机」57313），改动必须与 88FRP 面板一致。

### 4. 核对没有保活心跳

```powershell
(Invoke-RestMethod 'http://127.0.0.1:8888/api/v1/units?kind=task').units.id
# 期望只有 opencode_distill

Get-NetTCPConnection -State Listen -LocalPort 7400 -ErrorAction SilentlyContinue
# 期望没有（联网搜索不在这台机器上）
```

这套东西不需要任何"保持在线"的动作：

- 定时任务里没有 `android_keepalive`（Mac 侧每 1.5 小时的连接保活）。
- App 的"上线信号"在 lite 设备上直接不发，不会再打一次必 404 的请求。
- 守护不做 mDNS 广播、不向 Mac 上报任何东西。
- 只有聊天页开着时 App 才保持一条 SSE（页内 15 秒一行 ping 是断线检测，不是保活连接）；
  退出聊天页就断，其余接口全是"点了才调"。

### 5. 手机怎么连

- App → 设置 → 设备 → 添加设备 → 手填安装脚本打印的公网地址 `http://8.137.212.122:57313`。
  这台机器不依赖 WiFi；局域网直连时也可以填 `IP:8888`，两条路由由 App 自己试。
- 两台设备都添加过之后，会话抽屉「新建会话」右侧出现 Mac / Windows 开关，切过去就换基地址。
- 聊天上游是 `opencode serve`：首条消息发出时 bridge 自动拉起，不用手工开；服务死了在单元页能看到。
- 精简设备不托管安装包：在它上面点「检查更新」会直接提示"精简版不托管安装包"，启动时静默跳过。
- 守护自更新通道：读 Mac 的 `http://8.137.212.122:16178/dl/versions.json` 里 `project=fangcun-win64`
  那条；启动 30 秒后自动查一次、之后每小时一次，有新版就直接下载校验 sha256 并换包重启。
  手动接口：`GET /api/v1/update`、`POST /api/v1/update/check`（body `{"apply":false}` 可只看不拉）、
  `POST /api/v1/update/apply`；状态与下载进度在 `/api/v1/update`，换包日志在
  `<数据根>\Core\state\update\update.log`。关掉自动更新：`config.local.cmd` 加 `set GUARD_UPDATE_AUTO=0`。
- Mac 侧发版：`python3 scripts/build_dist.py --target windows` 会自动把新包发布成
  `/dl/fangcun-win64-latest.zip` 并刷新 `versions.json`，Windows 下一次检查即可拉到。

## 五件不要做

1. 不要把 `GUARD_EDITION` 改回 `full`：联网搜索、安卓构建这些在 Windows 上没有对应物，
   露出来就是一堆假入口；隧道例外，精简版自带。
2. 不要新建定时轮询，也不要把保活任务加回来：连接按需建立，不靠心跳维持。
   （守护自更新的每小时查清单是例外，它只拉一份小 JSON，不是保活。）
3. 不要调用白名单外的接口，更不要为了"能用"把它们改成 200——那是设计上的边界。
4. 不要改端口 8888，除非同时改防火墙规则和 App 里已保存的设备地址。
5. 不要改 `frpc-windows.toml` 里的通道名与 remotePort，除非面板上同一条记录也一起改。

## 出问题看哪里

```powershell
Get-Content "$env:USERPROFILE\AI\Core\state\guard.log" -Tail 100
schtasks /End /TN FangcunGuard; schtasks /Run /TN FangcunGuard
netstat -ano | findstr :8888
(Invoke-RestMethod 'http://127.0.0.1:8888/api/v1/units').units | Where-Object id -eq 'tunnel'
```

装好后的自检口径就一句：`/api/v1/discovery` 回 `edition=lite` 且公网路由是 57313、
`/help?full=1` 64 条、任务只有 `opencode_distill`、上面那批接口全 404。
