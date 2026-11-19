#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中枢 MCP 桥的启动壳（stdio）。

MCP 宿主按绝对路径拉起本文件，这里只做一件事：把项目根塞进 `sys.path`，再把 stdio
交给 `guard.mcp_hub.main()`。桥本体在 `guard/mcp_hub.py`，工具清单来自守护的
`guard/tools.py::capabilities()`——接口增删只改那一处，桥自动跟随。

2026-11-15（P3.5）：原 Node 实现（`mcp-hub/server.mjs`）已删除，宿主配置改为
`python scripts/mcp_hub.py`。
"""
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.mcp_hub import main  # noqa: E402

if __name__ == '__main__':
    main()
