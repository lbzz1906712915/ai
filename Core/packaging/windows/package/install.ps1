#requires -Version 5.1
<#
  方寸守护 Windows 安装（当前用户级，不需要管理员）：
  - 在包目录写 config.local.cmd（数据根与端口），启动脚本每次先读它；
  - 装 OpenCode 引擎（bridge 自己拉起 serve；失败只告警，守护其余功能照常）；
  - 注册计划任务 FangcunGuard：登录自启、退出后自动重启；
  - 日志落 <数据根>\Core\state\guard.log。

  不写全局环境变量、不写注册表（计划任务除外）。卸载用 uninstall.ps1。

  用法：右键「使用 PowerShell 运行」，或
        powershell -ExecutionPolicy Bypass -File install.ps1 [-DataRoot D:\AI] [-Port 8888]
#>
param(
    [string]$DataRoot = (Join-Path $env:USERPROFILE 'AI'),
    [int]$Port = 8888,
    [switch]$SkipOpenCode
)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$TaskName = 'FangcunGuard'
$Py = Join-Path $Root 'python\python.exe'
$App = Join-Path $Root 'app'

if (-not (Test-Path $Py)) { throw "包不完整：缺少 $Py（请先完整解压 zip 再运行）" }
if (-not (Test-Path (Join-Path $App 'guard.py'))) { throw "包不完整：缺少 $App\guard.py" }

Write-Host "包目录：$Root"
Write-Host "数据根：$DataRoot"
New-Item -ItemType Directory -Force -Path (Join-Path $DataRoot 'Core\state') | Out-Null

# 1) 本机配置：启动脚本先 call 这个文件，计划任务因此不需要任何全局环境变量
$config = @(
    "set `"GUARD_AI_ROOT=$DataRoot`"",
    "set `"GUARD_EDITION=lite`"",
    "set `"GUARD_CONTROL_PORT=$Port`""
)
Set-Content -Path (Join-Path $Root 'config.local.cmd') -Value $config -Encoding ASCII

# 2) OpenCode 引擎：lite 版只留聊天，上游就是它；bridge 会自己拉起 serve
if (-not $SkipOpenCode) {
    Write-Host '安装 OpenCode 引擎（已就绪的不会重装）…'
    $env:GUARD_AI_ROOT = $DataRoot
    $env:PYTHONPATH = "$App"
    Push-Location $App
    try {
        & $Py -m guard.bootstrap --only opencode
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "OpenCode 没装上（exit $LASTEXITCODE）。App 能连上、但聊天不可用；连网后重跑本安装脚本即可。"
        }
    } catch {
        Write-Warning "OpenCode 安装失败：$_"
    } finally {
        Pop-Location
    }
}

# 3) 计划任务：登录自启、退出后 1 分钟自动重启；wscript 静默拉起，任何窗口都不弹
Write-Host "注册计划任务 $TaskName …"
$runScript = Join-Path $Root 'run-guard.vbs'
if (-not (Test-Path $runScript)) { throw "缺少静默启动脚本：$runScript（请完整解压 zip）" }
$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument "//B //Nologo `"$runScript`"" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

# 4) 首次启动要放行防火墙（局域网设备才能连进来）；非管理员时只提示，不失败
$rule = "FangcunGuard-$Port"
if (-not (Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue)) {
    try {
        New-NetFirewallRule -DisplayName $rule -Direction Inbound -Protocol TCP -LocalPort $Port `
            -Action Allow -Profile Private | Out-Null
        Write-Host "已放行防火墙（专用网络，TCP $Port）"
    } catch {
        Write-Warning "没能自动放行防火墙（需要管理员）。首次连接时请在弹窗里勾选「专用网络」允许。"
    }
}

Start-Sleep -Seconds 4
$ok = $false
for ($i = 0; $i -lt 20; $i++) {
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://127.0.0.1:$Port/help"
        if ($resp.StatusCode -eq 200) { $ok = $true; break }
    } catch { Start-Sleep -Seconds 1 }
}
if ($ok) {
    $ip = (Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.PrefixOrigin -ne 'WellKnown' } |
        Select-Object -First 1).IPAddress
    Write-Host "守护已启动：http://127.0.0.1:$Port/help"
    # 这台机器没有 WiFi 可直连，手机只能走隧道：公网地址从随包的 frpc 配置现读，
    # 面板上「子机」那条通道换了端口也不用改脚本。
    $tunnel = $null
    $frpcCfg = Join-Path $App 'config\frpc-windows.toml'
    if (Test-Path $frpcCfg) {
        $text = Get-Content $frpcCfg -Raw
        $addr = [regex]::Match($text, '(?m)^serverAddr\s*=\s*"([^"]+)"').Groups[1].Value
        foreach ($block in [regex]::Split($text, '(?m)(?=\[\[proxies\]\])')) {
            if ($block -match "(?m)^localPort\s*=\s*$Port\s*$") {
                $m = [regex]::Match($block, '(?m)^remotePort\s*=\s*(\d+)')
                if ($m.Success -and $addr) { $tunnel = "http://${addr}:$($m.Groups[1].Value)" }
            }
        }
    }
    if ($tunnel) {
        Write-Host "手机里添加设备（公网隧道）：$tunnel"
    } elseif ($ip) {
        Write-Host "手机里添加设备：$ip`:$Port"
    }
} else {
    Write-Warning "守护还没监听 $Port，查看日志：$DataRoot\Core\state\guard.log（控制台输出在 guard-console.log）"
}
