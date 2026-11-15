#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""产业链价差指数命令行外壳（`GET /v1/market?kind=chain` 的执行体）。

逻辑全在 `guard/services/chain.py`（渠道在 `guard/ports/quotes/sina.py`，缓存在
`guard/ports/store.py`），这里只解析参数、打一行 JSON。2026-11-15 起工具面
（`/v1/market?kind=chain`）改为进程内直调服务层，本脚本只留给命令行自查。

用法：
    chain_spread.py [--chain polyester|pig] [--window N] [--history]
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services import chain as chain_service  # noqa: E402


def _opt(argv, name, default):
    """取 `--name 值` 的值；缺参数就保留默认。"""
    if name not in argv:
        return default
    idx = argv.index(name)
    if idx + 1 >= len(argv):
        return default
    return argv[idx + 1]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    chain = _opt(argv, '--chain', 'polyester')
    if chain not in chain_service.LEGS_BY_CHAIN:
        chain = 'polyester'
    try:
        window = int(_opt(argv, '--window', 250))
    except (TypeError, ValueError):
        window = 250
    payload = chain_service.report(chain=chain, window=window,
                                   history='--history' in argv)
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
