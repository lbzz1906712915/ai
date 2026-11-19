#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""国际趋势参考指数命令行外壳：境外指数 / 商品主连的分位与 20 日方向。

逻辑全在 `guard/services/external_trend.py`（渠道在 `guard/ports/quotes/`）。
对外统一走 http://127.0.0.1:8888/v1/market?kind=...，本脚本只在 stock_report_core 里被调用。

用法：
    external_trend.py --keys nasdaq,hstech,sox,lithium,aluminum,coal [--window 250]
"""
import argparse
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.external_trend import DEFAULT_WINDOW, KEYS, report  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description='国际趋势参考指数（确定性分位/方向）')
    parser.add_argument('--keys', required=True, help='逗号分隔：' + ','.join(KEYS))
    parser.add_argument('--window', type=int, default=DEFAULT_WINDOW)
    args = parser.parse_args(argv)
    print(json.dumps(report([k.strip() for k in args.keys.split(',') if k.strip()],
                            window=args.window), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
