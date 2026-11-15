#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个股业绩腿命令行外壳：最新报告期营收/净利及同比 → 确定性评分。

逻辑全在 `guard/services/fundamentals.py`（数据源在 `guard/ports/quotes/eastmoney.py`）。
只被 `stock_report_core.py` 内部调用，对外不单独暴露接口。

用法：
    fundamental.py <6位代码或带市场前缀>
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services import fundamentals  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(json.dumps({'ok': False, 'error': 'USAGE', 'message': 'fundamental.py <代码>'},
                         ensure_ascii=False))
        return 2
    try:
        payload = fundamentals.report(argv[0])
    except fundamentals.NoFinancialData as exc:
        print(json.dumps({'ok': False, 'error': 'NO_DATA', 'message': str(exc)},
                         ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001 - 外壳统一转成一行错误 JSON，和旧脚本一致
        print(json.dumps({'ok': False, 'error': 'FETCH_FAILED', 'message': str(exc)[:200]},
                         ensure_ascii=False))
        return 0
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
