#requires -Version 5.1
<#
  方寸守护 Windows 安装（当前用户级）：
  - 用系统 Python 跑 guard.bootstrap，把运行时装进仓库内 assets/runtime；
  - 注册计划任务 FangcunGuard：登录自启、退出后自动重启；
  - 日志落 Core\state\guard.log。

  不写全局环境变量、不需要管理员。卸载用 uninstall.ps1。
#>
$ErrorActionPreference = 'Stop'
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$Core = Join-Path $Repo 'Core'
$TaskName = 'FangcunGuard'

function Find-SystemPython {
    foreach ($cmd in @('py', 'python', 'python3')) {
        $exe = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($exe) { return $exe.Source }
    }
    throw '找不到系统 Python（需要 3.11+）。先装 https://www.python.org/downloads/windows/ 再重跑。'
}

$py = Find-SystemPython
Write-Host "仓库：$Repo"
Write-Host "引导运行时（已就绪的不会重装）…"
Push-Location $Core
try {
    & $py -m guard.bootstrap
    if ($LASTEXITCODE -ne 0) { throw "引导失败（exit $LASTEXITCODE），看上面的输出" }
} finally {
    Pop-Location
}

$runScript = Join-Path $PSScriptRoot 'run-guard.vbs'
if (-not (Test-Path $runScript)) { throw "缺少静默启动脚本：$runScript" }

Write-Host "注册计划任务 $TaskName …"
$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument "//B //Nologo `"$runScript`"" -WorkingDirectory $Core
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

Start-Sleep -Seconds 3
$port = 8888
$ok = Test-NetConnection -ComputerName 127.0.0.1 -Port $port -InformationLevel Quiet -WarningAction SilentlyContinue
if ($ok) {
    Write-Host "守护已启动：http://127.0.0.1:$port/status"
} else {
    Write-Warning "守护还没监听 $port，查看日志：$Core\state\guard.log"
}
