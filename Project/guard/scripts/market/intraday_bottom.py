# -*- coding: utf-8 -*-
"""盘中低吸辅助命令行外壳（`GET /v1/market?kind=bottom` 的执行体）。

逻辑全在 `guard/services/intraday.py`，这里只解析参数、打一行 JSON、定退出码。
2026-11-15 起工具面（`/v1/market?kind=bottom`）改为进程内直调服务层，
本脚本只留给命令行自查。

用法（随 8888 网关调用，不直接运行本脚本）：
  GET /v1/market?kind=bottom&symbol=600346[&budget=20000][&kline=500]

退出码沿用旧契约：数据渠道全挂时输出 `{"error": {...}}` 并退出 1；
正常输出退出 0。
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.intraday import IntradayError, report  # noqa: E402


def _opt(argv, name, default):
    if name not in argv:
        return default
    idx = argv.index(name)
    if idx + 1 >= len(argv):
        return default
    return argv[idx + 1]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    positional = [a for a in argv if not a.startswith('--')]
    try:
        budget = int(float(_opt(argv, '--budget', 0)))
    except (TypeError, ValueError):
        budget = 0
    try:
        kline_n = min(750, max(60, int(_opt(argv, '--kline', 500))))
    except (TypeError, ValueError):
        kline_n = 500

    try:
        payload = report(positional[0] if positional else '', budget=budget, kline_n=kline_n)
    except IntradayError as exc:
        print(json.dumps(exc.envelope(), ensure_ascii=False))
        return 1
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
