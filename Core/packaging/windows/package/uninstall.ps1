#requires -Version 5.1
<#
  方寸守护 Windows 卸载：停掉并注销计划任务，删掉本机配置。
  不动数据根（日志、记忆、技能都在那里）；确实不要了再手工删 <数据根>。

  用法：powershell -ExecutionPolicy Bypass -File uninstall.ps1
#>
$ErrorActionPreference = 'Stop'
$TaskName = 'FangcunGuard'
$Root = $PSScriptRoot

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "已注销计划任务 $TaskName"
} else {
    Write-Host "计划任务 $TaskName 本来就没注册"
}

# 守护进程可能还在：按控制面端口找一次，找不到就算了
$conn = Get-NetTCPConnection -LocalPort 8888 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($conn) {
    Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
    Write-Host "已停止守护进程 pid=$($conn.OwningProcess)"
}

$config = Join-Path $Root 'config.local.cmd'
if (Test-Path $config) { Remove-Item $config -Force; Write-Host '已删除本机配置 config.local.cmd' }
Write-Host '卸载完成（数据根保留，不需要可手工删除）'
