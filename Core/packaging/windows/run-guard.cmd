@echo off
rem Fangcun guard launcher (repo checkout): run guard.py with the bundled runtime.
rem Scheduled task FangcunGuard calls this file; manual debugging can double-click it.
setlocal
set "CORE=%~dp0..\.."
set "REPO=%CORE%\.."
for %%I in ("%REPO%") do set "REPO=%%~fI"
for %%I in ("%CORE%") do set "CORE=%%~fI"

rem Runtime truth lives in assets\runtime\runtime.json; fall back to system Python if missing.
set "PY=%REPO%\assets\runtime\python\cpython-3.14.10\python.exe"
if not exist "%PY%" set "PY=python"

set "GUARD_AI_ROOT=%REPO%"
set "PYTHONPATH=%CORE%"
set "PYTHONUTF8=1"
set "no_proxy=*"
set "NO_PROXY=*"

if not exist "%CORE%\state" mkdir "%CORE%\state"
"%PY%" "%CORE%\guard.py" >> "%CORE%\state\guard-console.log" 2>&1
