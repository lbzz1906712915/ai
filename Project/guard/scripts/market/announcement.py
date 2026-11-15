#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A股公告命令行外壳：列表 / 读某篇 PDF 正文。

逻辑全在 `guard/services/announcements.py`（渠道在 `guard/ports/cninfo.py`）。外部口径不变：
    announcement.py <代码> [--count N] [--since YYYY-MM-DD] [--read N|标题片段]
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.ports.cninfo import CompanyNotFound  # noqa: E402
from guard.services.announcements import (  # noqa: E402
    AnnouncementNotFound, list_announcements, read_announcement,
)

USAGE = '用法: announcement.py <代码> [--count N] [--since YYYY-MM-DD] [--read N|公告编号]'


def _flag(flags, name):
    if name in flags and flags.index(name) + 1 < len(flags):
        return flags[flags.index(name) + 1]
    return None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    args = [a for a in argv if not a.startswith('--')]
    if not args:
        print(json.dumps({'error': USAGE}, ensure_ascii=False))
        return 1

    code = args[0]
    count = int(_flag(argv, '--count') or 20)
    since = _flag(argv, '--since')
    selector = _flag(argv, '--read')

    try:
        if selector is None:
            payload = list_announcements(code, count=count, since=since)
        else:
            payload = read_announcement(code, selector, count=count, since=since)
    except (AnnouncementNotFound, CompanyNotFound) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        return 1
    except Exception as exc:  # noqa: BLE001 - 外壳统一转成一行错误 JSON，和旧脚本一致
        print(json.dumps({'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 2

    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
