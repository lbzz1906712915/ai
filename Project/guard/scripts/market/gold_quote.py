#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上海金 Au99.99 行情命令行外壳。

逻辑全在 `guard/services/index_quote.py`；数据来源与口径见 `guard/ports/quotes/sge.py` 顶部
（旧的页面抓取在周末和收盘后只回一屏 `0.0`，已换成交易所的日行情接口）。

用法：
    gold_quote.py
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.index_quote import GOLD_SOURCE, error_envelope, gold_au9999  # noqa: E402


def main():
    try:
        print(json.dumps(gold_au9999(), ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps(error_envelope(GOLD_SOURCE, f'未取得Au99.99数据: {e}'), ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.exit(main())
