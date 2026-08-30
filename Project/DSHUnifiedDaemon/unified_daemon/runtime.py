"""跨模块共享的可变进程状态。

所有模块统一通过 `from . import runtime` 访问属性（不要 `from .runtime import STOPPING`），
确保对 STOPPING 等标量的赋值对全进程可见。
"""
import threading

PROCS = {}
STOPPING = False
LOCK = threading.Lock()
INSTANCE_LOCK_FILE = None
