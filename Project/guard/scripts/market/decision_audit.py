#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""买卖决策审计命令行外壳（`GET /v1/market?kind=decision` 的执行体）。

逻辑全在 `guard/services/decision.py`，这里只解析参数、打一行 JSON、定退出码。
2026-11-15 起工具面（`/v1/market?kind=decision`）改为进程内直调服务层，
本脚本只留给命令行自查。

用法：
    decision_audit.py <A股代码> [kline N] [--guba] [--boards=BK0433,BK0475]

退出码沿用旧契约：任何失败（含参数不合法、上游全挂、意外异常）都输出
`{"ok": false, ...}` 信封并退出 0，由调用方按 `ok` 判断。
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.decision import (  # noqa: E402
    BOX_WINDOW_DAYS, DecisionError, audit,
)


def _parse(argv):
    args = [a for a in argv if not a.startswith('--')]
    boards_filter = None
    for a in argv:
        if a.startswith('--boards='):
            boards_filter = [x.strip().upper() for x in a.split('=', 1)[1].split(',')
                             if x.strip()]
    n = BOX_WINDOW_DAYS
    if len(args) > 1 and args[1].isdigit():
        n = min(750, max(60, int(args[1])))
    return (args[0].strip().lower() if args else ''), n, '--guba' in argv, boards_filter


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    sym, n, guba, boards_filter = _parse(argv)
    try:
        payload = audit(sym, n=n, guba=guba, boards_filter=boards_filter)
    except DecisionError as exc:
        print(json.dumps(exc.envelope(), ensure_ascii=False))
        return 0
    except Exception as exc:                    # noqa: BLE001  旧外壳把所有意外都翻成 INTERNAL
        print(json.dumps({'ok': False, 'errorCode': 'INTERNAL',
                          'message': f'{type(exc).__name__}: {exc}',
                          'status': 500, 'retryable': True}, ensure_ascii=False))
        return 0
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
