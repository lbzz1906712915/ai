#!/usr/bin/env bash
# 项目唯一验证入口：改完代码跑这一条，四道闸门全过才算数。
# 用法：bash scripts/check.sh [--update-baseline]
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

PY="${GUARD_PYTHON_BIN:-}"
if [ -z "$PY" ]; then
  # 项目自带虚拟环境优先：依赖版本锁在 pyproject/uv.lock 里，
  # 系统自带的 python3 可能缺 PyYAML 之类的包（缺了不报错、只是静默降级，最难查）。
  if [ -x .venv/bin/python ]; then PY="$PWD/.venv/bin/python"; else PY=python3; fi
fi
fail=0

step() { printf '\n== %s\n' "$1"; }

step '语法与导入冒烟'
"$PY" -m py_compile guard.py guard/*.py || fail=1
"$PY" -c "import sys; sys.path.insert(0, '.'); from guard import control; assert control.control_help()['ok']" || fail=1

step '单元测试'
# 必须带 -t .：这样 tests 作为包导入，tests/__init__.py 里"把状态目录整体指到临时目录"的闸才生效。
# 少了它，测试模块按顶层名导入，那道闸不执行，单测就直接往线上状态目录写（日志、签到状态、排班状态）。
"$PY" -m unittest discover -s tests -t . -q || fail=1

step '契约自检'
"$PY" scripts/validate-contract.py || fail=1

step '复用与分层闸门'
"$PY" scripts/check_reuse.py "$@" || fail=1

step 'golden 形状快照'
BASE="${GUARD_BASE:-http://127.0.0.1:8888}"
if ! curl -sf -m 2 -o /dev/null "$BASE/help"; then
  echo "守护没在跑（$BASE），跳过：纯改代码时这条本来就无从比对"
elif ! "$PY" scripts/golden.py check --base "$BASE"; then
  echo '确认是有意改契约后，跑 scripts/golden.py record 重录，并在提交信息里说明改了什么'
  fail=1
fi

printf '\n'
if [ "$fail" -ne 0 ]; then
  echo '检查未通过'
  exit 1
fi
echo '全部通过'
