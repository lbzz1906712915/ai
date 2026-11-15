#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全球指数行情命令行外壳。

逻辑全在 `guard/services/index_quote.py`（渠道适配在 `guard/ports/quotes/`），这里只把
命令行参数翻成函数入参。外部口径不变：`global_quote.py [key ...]`。

用法：
    global_quote.py [nasdaq sp500 hang_seng hang_seng_tech hang_seng_china dxy]
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.index_quote import GLOBAL_SOURCE, UnknownInstruments, error_envelope, global_indices  # noqa: E402


def main(argv=None):
    keys = list(sys.argv[1:] if argv is None else argv)
    try:
        print(json.dumps(global_indices(keys), ensure_ascii=False))
        return 0
    except UnknownInstruments as e:
        raise SystemExit(json.dumps({'error': '未知标的', 'keys': e.keys}, ensure_ascii=False))
    except Exception as e:
        print(json.dumps(error_envelope(GLOBAL_SOURCE, e), ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.exit(main())
