#requires -Version 5.1
<# 停止并注销 FangcunGuard 计划任务；运行时不删除（assets/runtime 留在仓库里）。 #>
$ErrorActionPreference = 'Stop'
$TaskName = 'FangcunGuard'

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "已注销计划任务 $TaskName"
} else {
    Write-Host "没有计划任务 $TaskName，无需处理"
}
