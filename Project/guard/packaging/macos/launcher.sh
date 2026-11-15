#!/bin/bash
# 方寸守护启动器（App 包内，2026-11-15 P6 打包）：
# 只用包内嵌的 Python 运行时，不读系统 Python、不读 ~/.venv、不需要 pip。
# 双击「方寸.app」或由 launchd 拉起都走这一份；日志落在 ~/Library/Logs/guard-daemon.log。
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # <App>/Contents/MacOS
RES="$(cd "$HERE/../Resources" && pwd)"               # <App>/Contents/Resources
PY="$RES/python/bin/python3"

if [ ! -x "$PY" ]; then
    echo "内嵌 Python 缺失：$PY" >&2
    exit 1
fi

# 依赖（numpy / pyyaml / pypdf）随包带，走 PYTHONPATH，不进任何用户目录。
export PYTHONPATH="$RES/site-packages"
# 守护内部起 Python 子进程（研报脚本、对拍等）时统一用同一个解释器，避免换机器就找不到。
export GUARD_PYTHON_BIN="$PY"
# 代理豁免与 guard.py 同口径：只留 BAI 额度走 Clash，其余出网直连。
export no_proxy='*'
export NO_PROXY='*'

# 联网搜索（node 上游服务）不随包走：包内没有就去 AI 资产目录里找同一份，
# 找不到就只是这一项功能不可用，守护照常运行（2026-11-15 P6）。
AI_ROOT="${GUARD_AI_ROOT:-$HOME/AI}"
if [ ! -e "$RES/app/websearch/node_modules" ] && [ -d "$AI_ROOT/Project/guard/websearch" ]; then
    export GUARD_WEBSEARCH_ROOT="$AI_ROOT/Project/guard/websearch"
fi

# 日志落点：默认 ~/Library/Logs/guard-daemon.log；并跑演练/自检时用 GUARD_LOG_FILE 指到临时文件。
LOG_FILE="${GUARD_LOG_FILE:-$HOME/Library/Logs/guard-daemon.log}"
mkdir -p "$(dirname "$LOG_FILE")"
exec "$PY" "$RES/app/guard.py" >>"$LOG_FILE" 2>&1
