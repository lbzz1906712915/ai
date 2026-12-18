# Windows 子机换包到 2.0.2 执行清单

目标：把 Windows 上的方寸守护从 2.0.0 换到 2.0.2（带自更新 + 已物理移除不要的功能）。

## 先看风险

- 这是第一次手工换包：旧版 2.0.0 没有自更新接口，不能走 `/api/v1/update/apply`。
- 新版的更新帮手会先停计划任务 `FangcunGuard` 和包目录下的 python/frpc，再覆盖文件并重启；
  帮手是独立 PowerShell 进程，但如果它被杀、路径写错或覆盖失败，守护会停在那里。
- 执行覆盖时不要在手机上点「检查更新/安装」，等全部做完再验证。
- 覆盖期间守护和聊天桥会短暂断开，属于正常；聊天记录/记忆在数据根，不在包目录里。

## 一、准备工作

1. 确认包目录：`Get-Content .\config.local.cmd`，记下 `GUARD_AI_ROOT`（默认 `%USERPROFILE%\AI`）。
2. 备份整个包目录（保留 `config.local.cmd`），例如复制到 `%USERPROFILE%\fangcun-backup-2.0.0`。
3. 如果 `config.local.cmd` 里有 `GUARD_UPDATE_AUTO`，先临时加一行 `set "GUARD_UPDATE_AUTO=0"`，
   防止验证期间自动触发更新；全部确认后再删掉或改成 `1`。
4. 确认公网能取到清单：
   `Invoke-RestMethod http://8.137.212.122:16178/dl/versions.json | ConvertTo-Json -Depth 5`
   里面应有 `project=fangcun-win64`、`versionName=2.0.2`、`url=/dl/fangcun-win64-latest.zip`。

## 二、停服务并换包

1. 停计划任务和残留进程：
   ```powershell
   schtasks /End /TN FangcunGuard
   Start-Sleep -Seconds 2
   Get-Process frpc,python -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$PWD*" } | Stop-Process -Force
   ```
2. 下载新包：
   ```powershell
   Invoke-WebRequest http://8.137.212.122:16178/dl/fangcun-win64-latest.zip -OutFile "$env:TEMP\fangcun-win64-latest.zip"
   ```
3. 解压并把内层 `方寸-2.0.2-win64\` 下的全部文件覆盖到包目录；**保留原 `config.local.cmd`**。
4. 删除旧版残留的已移除模块（新版包里没有这些文件）：
   - `app\guard\api\asr.py`
   - `app\guard\api\manju.py`
   - `app\guard\manju.py`
   - `app\guard\stock_quote.py`
   - `app\guard\browser.py`
   - `app\guard\wireless_adb.py`
   - `app\guard\android_mdns_listen.py`
   - `app\guard\services\bili.py`
   - `app\guard\services\dictation.py`
   - `app\guard\ports\asr.py`
   - `app\guard\ports\bili.py`
   - `app\guard\morning_audio.py`
   - `app\guard\platform\macos.py`
   - `app\h5\manju\`
5. 重跑安装脚本（保留 `config.local.cmd`）：
   `powershell -ExecutionPolicy Bypass -File .\install.ps1`
   等它打印守护已启动；若没启动看 `GUARD_AI_ROOT\Core\state\guard.log`。

## 三、验收

1. 版本与身份：
   ```powershell
   Invoke-RestMethod http://127.0.0.1:8888/api/v1/discovery | Select platform,edition
   Invoke-RestMethod http://127.0.0.1:8888/api/v1/snapshot | Select version
   ```
   期望 `platform=windows`、`edition=lite`、`version=2.0.2`。
2. 自更新通道：
   ```powershell
   Invoke-RestMethod http://127.0.0.1:8888/api/v1/update
   ```
   期望 `supported=true`、`currentVersion=2.0.2`、`source=http://8.137.212.122:16178/dl/versions.json`。
   只看不拉：`Invoke-RestMethod -Method Post http://127.0.0.1:8888/api/v1/update/check -ContentType application/json -Body '{"apply":false}'`
3. 裁剪：
   - `/help?full=1` 管理面路由 64 条；
   - `/api/v1/tools` 不含 `manju`；
   - `/api/v1/units` 只剩服务/任务/知识；
   - 下面这些应 404：`/api/v1/asr/hotwords`、`/api/v1/manju/follows`、`/api/v1/stocks/quotes`、`/api/v1/browser/bookmarks`、`/v1/bili`、`/v1/android/build`、`/api/v1/mac/processes`、`/dl/versions.json`。
4. 运行面：
   - 包目录里不存在上面第 4 步列的那些遗留文件；
   - 守护日志里没有 mDNS 监听启动记录；
   - `Get-ScheduledTask -TaskName FangcunGuard` 为 Running，`/api/v1/units` 里 bridge/opencode-serve 正常。
5. 验证通过后再把 `config.local.cmd` 的 `GUARD_UPDATE_AUTO` 去掉或设为 `1`，之后重启守护让自动更新生效。

## 四、以后自动更新怎么走 / 失败怎么救

- 新版守护启动 30 秒后查一次，之后每小时查一次；发现新版自动下载、校验 sha256，然后由
  `state\update\apply-update.ps1` 停服务、覆盖、重启。日志：`GUARD_AI_ROOT\Core\state\update\update.log`。
- 如果自动更新中途被打断（比如 Windows 注销/关机/权限拦截），守护可能没起来：
  1. 先看 `update.log` 和 `state\guard.log`；
  2. `schtasks /Run /TN FangcunGuard` 先把旧目录拉起来；
  3. 不行就按本清单第二节重新下载最新包覆盖一次，数据根不受影响。
- 不想自动更新：在 `config.local.cmd` 加 `set "GUARD_UPDATE_AUTO=0"`。
