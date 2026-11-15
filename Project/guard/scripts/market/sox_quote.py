#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""费城半导体指数 SOX 行情命令行外壳。

逻辑全在 `guard/services/index_quote.py`；源为东方财富数据中心最近交易日收盘。

用法：
    sox_quote.py
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.index_quote import error_envelope, sox  # noqa: E402


def main():
    try:
        print(json.dumps(sox(), ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps(error_envelope('东方财富数据中心', e), ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.exit(main())
