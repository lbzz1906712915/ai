@echo off
rem 方寸守护启动器（Windows）：用仓库内运行时跑 guard.py。
rem 计划任务 FangcunGuard 直接调本文件；手工排查也可以双击运行。
setlocal
set "CORE=%~dp0..\.."
set "REPO=%CORE%\.."
for %%I in ("%REPO%") do set "REPO=%%~fI"
for %%I in ("%CORE%") do set "CORE=%%~fI"

rem 运行时真相在 assets\runtime\runtime.json；引导器没装成时回落到系统 Python。
set "PY=%REPO%\assets\runtime\python\cpython-3.14.10\python.exe"
if not exist "%PY%" set "PY=python"

set "GUARD_AI_ROOT=%REPO%"
set "PYTHONPATH=%CORE%"
set "PYTHONUTF8=1"
set "no_proxy=*"
set "NO_PROXY=*"

if not exist "%CORE%\state" mkdir "%CORE%\state"
"%PY%" "%CORE%\guard.py" >> "%CORE%\state\guard.log" 2>&1
