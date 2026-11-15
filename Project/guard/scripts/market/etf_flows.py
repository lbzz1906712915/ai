#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ETF 动向命令行外壳：宽基 ETF 份额 / 主力资金 / 成交额。

逻辑全在 `guard/services/etf_flows.py`（渠道在 `guard/ports/quotes/`，份额日序列在
`guard/ports/series.py`）。2026-11-15 起工具面（`/v1/market?kind=etf`）改为进程内
直调服务层，本脚本只留给命令行自查与定时任务。

用法：
    etf_flows.py [--symbols 510300,159915] [--days 20] [--store]
"""
import argparse
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.etf_flows import report  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description='ETF 动向（份额/主力资金/成交额）')
    parser.add_argument('--symbols', default='', help='逗号分隔 6 位 ETF 代码，缺省=宽基篮子')
    parser.add_argument('--days', type=int, default=20, help='主力资金日K根数 5-60')
    parser.add_argument('--store', action='store_true', help='把当日快照写入本地份额日序列库')
    args = parser.parse_args(argv)
    payload = report(args.symbols, days=args.days, do_store=args.store)
    print(json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
    return 0 if payload.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
