@echo off
rem 方寸守护（Windows 精简版）启动脚本：解压即用，不依赖系统 Python。
rem 计划任务 FangcunGuard 直接调本文件；手工排查也可以双击运行。
rem
rem 数据根默认 %USERPROFILE%\AI（状态、日志、记忆、技能都在这下面）。
rem 想换位置：运行 install.ps1 -DataRoot D:\AI，它会在本目录写 config.local.cmd。
setlocal
set "ROOT=%~dp0"
if exist "%ROOT%config.local.cmd" call "%ROOT%config.local.cmd"
if not defined GUARD_EDITION set "GUARD_EDITION=lite"
if not defined GUARD_AI_ROOT set "GUARD_AI_ROOT=%USERPROFILE%\AI"
rem 隧道用包里自带的 frpc（精简版唯一的外部入口，目标机不必装过 frp）。
if not defined GUARD_FRPC_BIN set "GUARD_FRPC_BIN=%ROOT%frpc\frpc.exe"

set "PYTHONPATH=%ROOT%app;%ROOT%site-packages"
set "PYTHONUTF8=1"
set "no_proxy=*"
set "NO_PROXY=*"

if not exist "%GUARD_AI_ROOT%\Core\state" mkdir "%GUARD_AI_ROOT%\Core\state"
"%ROOT%python\python.exe" "%ROOT%app\guard.py" >> "%GUARD_AI_ROOT%\Core\state\guard.log" 2>&1
