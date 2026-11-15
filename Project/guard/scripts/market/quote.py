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

# ---- 过渡期兼容名字（只为还没重写的脚本） ----
# 还有几份脚本（decision_audit / intraday_bottom / lowxi_analysis / external_trend /
# financial / fundamental）写着 `from quote import norm, http_get` 或 `quote.kline_any(...)`，
# 它们属于口径敏感的那一类，按计划"只搬壳"、留到最后改。为了不让它们在新实现落地那一刻
# 悄悄坏掉（ImportError 只有真调用时才炸），这里保留一层**纯转发**的同名入口：
# 不复制任何逻辑，只是换个名字指向 `guard/ports` 与 `guard/services`。
# 每重写一份脚本就删掉它用到的那一两个名字，最后整块消失。
from guard.ports.http import FetchError, fetch as http_get  # noqa: E402,F401
from guard.ports.quotes import eastmoney as _em, sina as _sina, tencent as _tc  # noqa: E402
from guard.services.quotes import (  # noqa: E402,F401
    _kline_any as kline_any, _valuation_any as valuation_any,
    market_session, norm, standardize_output,
)


def rt_eastmoney(secid, name):
    return _em.realtime(secid, name)


def rt_sina(sym):
    return _sina.realtime(sym)


def rt_tencent(sym):
    return _tc.realtime(sym)


def intraday_tencent(sym):
    return _tc.intraday(sym)


def intraday_sina(sym, datalen=240):
    return _sina.intraday(sym, datalen)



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
