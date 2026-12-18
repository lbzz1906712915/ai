@echo off
rem Fangcun guard (Windows lite) launcher: portable, no system Python needed.
rem Scheduled task FangcunGuard calls this file; manual debugging can also double-click it.
rem Data root defaults to %USERPROFILE%\AI (state/logs/memory/skills live there).
rem To move it: run install.ps1 -DataRoot D:\AI; it writes config.local.cmd in this folder.
setlocal
set "ROOT=%~dp0"
if exist "%ROOT%config.local.cmd" call "%ROOT%config.local.cmd"
if not defined GUARD_EDITION set "GUARD_EDITION=lite"
if not defined GUARD_AI_ROOT set "GUARD_AI_ROOT=%USERPROFILE%\AI"
rem Bundle frpc so the target machine does not need frp preinstalled.
if not defined GUARD_FRPC_BIN set "GUARD_FRPC_BIN=%ROOT%frpc\frpc.exe"

set "PYTHONPATH=%ROOT%app;%ROOT%site-packages"
set "PYTHONUTF8=1"
set "no_proxy=*"
set "NO_PROXY=*"

if not exist "%GUARD_AI_ROOT%\Core\state" mkdir "%GUARD_AI_ROOT%\Core\state"
"%ROOT%python\python.exe" "%ROOT%app\guard.py" >> "%GUARD_AI_ROOT%\Core\state\guard-console.log" 2>&1
