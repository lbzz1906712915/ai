"""跨模块共享的可变进程状态。

所有模块统一通过 `from . import runtime` 访问属性（不要 `from .runtime import STOPPING`），
确保对 STOPPING 等标量的赋值对全进程可见。
"""
import threading

PROCS = {}
# 子进程 stdout/stderr 句柄由守护统一持有，停止或替换时必须关闭，避免 FD 泄漏。
LOG_HANDLES = {}
STOPPING = False
# 用户显式停止的托管服务集合：监督线程必须尊重该意图，不再自动拉起，
# 直到收到 start/restart（spawn 会撤销标记）。守护自身重启后清空，恢复常驻。
MANUAL_STOP = set()
# 自愈放弃名单（策略见 config.SELF_HEAL_RETRY_SEC）：异常断开只重试拉起一次，仍拉不起
# 就把服务挂在这里，监督线程只挂起不再重启。清除只靠显式动作：start/restart 走 spawn、
# 或重新开启自动拉起总开关，两者都把它摘掉。
SELF_HEAL_GIVEUP = set()
# 放弃现场（name → {'reason','at'}）：给 /status 如实回答"为什么这台不再自动拉起"。
SELF_HEAL_INFO = {}
# 自动拉起总开关（保活）：开=托管服务退出即重启、面板拒绝手动停止；关=退出保持停止。
# 真相只在守护侧（持久化见 config.AUTO_RELAUNCH_PATH），App 与调用方都读 /status.autoRelaunch。
AUTO_RELAUNCH = True
# 所有启动、停止路径共享同一把锁，避免控制请求与监督线程竞态。
# （曾有的全局 LOCK 已退役：健康探测改用私有锁，PROCS 读写统一收敛到 START_LOCK。）
START_LOCK = threading.RLock()
INSTANCE_LOCK_FILE = None
