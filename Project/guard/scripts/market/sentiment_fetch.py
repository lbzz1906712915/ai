#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""情绪面/资金面命令行外壳（`GET /v1/market?kind=sentiment` 的执行体）。

逻辑全在 `guard/services/sentiment.py`：渠道在 `guard/ports/quotes/eastmoney.py`
（板块资金流/市场宽度/涨跌停池），讨论原料在 `guard/ports/guba.py`，
样本库在 `guard/ports/series.py` 的 `SentimentSamples`。

2026-11-15 起工具面（`/v1/market?kind=sentiment`）改为进程内直调
`guard.services.sentiment.report`，本脚本只留给命令行自查与定时回填。

用法：
    sentiment_fetch.py [--guba] [--store] [--boards BK0433,BK0475]
    sentiment_fetch.py --backfill [--days 60]

退出码沿用旧契约：上游没数据是设计好的 `{"ok": false, "errorCode": "UPSTREAM_EMPTY"}` 响应，
仍然退出 0（调用方按 `ok` 判断）；只有真崩溃才非零。
"""
import argparse
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.sentiment import backfill, report  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description='A 股板块情绪面 / 资金面原料')
    parser.add_argument('--guba', action='store_true', help='抓板块吧讨论原料')
    parser.add_argument('--store', action='store_true', help='把本次快照写入样本库（同日覆盖）')
    parser.add_argument('--boards', default='', help='逗号分隔板块代码，限定抓哪些板块吧（如 BK0433）')
    parser.add_argument('--backfill', action='store_true', help='从上游历史接口回填资金流与涨跌停数')
    parser.add_argument('--days', type=int, default=60, help='--backfill 的回填天数 1-120（默认 60）')
    args = parser.parse_args(argv)

    if args.backfill:
        payload = backfill(max(1, min(120, args.days)))
    else:
        codes = [s.strip().upper() for s in args.boards.split(',') if s.strip()]
        payload = report(guba=args.guba, store=args.store, boards_filter=codes or None)

    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
