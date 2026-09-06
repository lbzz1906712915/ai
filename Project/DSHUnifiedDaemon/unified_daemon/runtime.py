"""跨模块共享的可变进程状态。

所有模块统一通过 `from . import runtime` 访问属性（不要 `from .runtime import STOPPING`），
确保对 STOPPING 等标量的赋值对全进程可见。
"""
import threading

PROCS = {}
# 子进程 stdout/stderr 句柄由守护统一持有，停止或替换时必须关闭，避免 FD 泄漏。
LOG_HANDLES = {}
STOPPING = False
LOCK = threading.Lock()
# 所有启动、停止路径共享同一把锁，避免控制请求与监督线程竞态。
START_LOCK = threading.RLock()
INSTANCE_LOCK_FILE = None
