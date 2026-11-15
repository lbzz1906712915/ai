#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""低吸三档分析命令行外壳（`GET /v1/market?kind=lowxi-analysis` 的执行体）。

逻辑全在 `guard/services/lowxi.py`（取数走 `guard.services.quotes`），
这里只解析参数、打一段缩进 JSON、定退出码。2026-11-15 起工具面
（`/v1/market?kind=lowxi-analysis`）改为进程内直调服务层，本脚本只留给命令行自查。

用法：
    lowxi_analysis.py <6位代码> [short|mid|long]

退出码沿用旧契约：缺参数输出一行 USAGE 信封并退出 2；其余一律 0，
成败看 `ok` 字段。
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.lowxi import analyze  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(json.dumps({'ok': False, 'error': 'USAGE',
                          'message': '用法: lowxi_analysis.py <6位代码> [short|mid|long]'},
                         ensure_ascii=False))
        return 2
    horizon = argv[1] if len(argv) >= 2 else 'short'
    print(json.dumps(analyze(argv[0], horizon), ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
