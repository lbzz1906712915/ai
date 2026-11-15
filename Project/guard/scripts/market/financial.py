#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个股财报三大报表命令行外壳。

逻辑全在 `guard/services/financials.py`（数据源在 `guard/ports/quotes/eastmoney.py`，
摘要字段复用 `guard/services/fundamentals.py`）。2026-11-15 起工具面
（`/v1/market?kind=financial`）改为进程内直调服务层，本脚本只留给命令行自查。

用法：
    financial.py <6位代码或带市场前缀> [--periods N] [--tables income,balance,cashflow]
"""
import argparse
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.financials import DEFAULT_TABLES, report  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description='个股财报三大报表（东财 F10）')
    parser.add_argument('symbol')
    parser.add_argument('--periods', type=int, default=8)
    parser.add_argument('--tables', default=','.join(DEFAULT_TABLES))
    args = parser.parse_args(argv)
    tables = [t.strip() for t in args.tables.split(',') if t.strip()]
    print(json.dumps(report(args.symbol, periods=args.periods, tables=tables),
                     ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
