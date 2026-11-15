#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行情命令行外壳。

逻辑全在 `guard/services/quotes.py`（渠道适配在 `guard/ports/quotes/`），这里只做一件事：
把命令行参数翻成函数入参，把结果打成 JSON。外部调用口径不变——`/v1/market?kind=quote`
与脚本调用方都还按老参数用它，等 P3 把 Python→Python 的子进程去掉后这个外壳会被直连取代。

用法：
    quote.py <代码> [--all] [--intraday] [--kline N] [--no-cache]
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.quotes import quote  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    positional = [a for a in argv if not a.startswith('--')]
    flags = {a for a in argv if a.startswith('--')}
    kline_n = 0
    for i, a in enumerate(argv):
        if a == '--kline' and i + 1 < len(argv):
            kline_n = int(argv[i + 1])
    if not positional:
        print(json.dumps({'error': '用法: quote.py <代码> [--all|--intraday|--kline N] [--no-cache]'},
                         ensure_ascii=False))
        return 1
    out = quote(positional[0],
                all_='--all' in flags,
                intraday='--intraday' in flags or '--all' in flags,
                kline_n=kline_n,
                use_cache='--no-cache' not in flags)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print(json.dumps({'error': f'{type(e).__name__}: {e}'}, ensure_ascii=False))
        sys.exit(2)
