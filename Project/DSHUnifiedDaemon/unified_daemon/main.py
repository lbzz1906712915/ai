"""入口编排：实例锁、信号处理、后台循环线程与 HTTP 控制面。

本模块是守护进程的启动入口（main），业务逻辑全部在包内其他模块完成；
对外只暴露 HTTP 控制面，不暴露任何 Python 调用入口。
"""
import fcntl
import http.server
import os
import signal
import threading
import time

from . import cleanup, config, control, frp88, log, proc, runtime, snapshot, tools


def shutdown(*_):
    runtime.STOPPING = True
    # harness 由 launchd 独立保活、tool-service 内嵌于本进程，退出时都不需要单独处理；
    # 只有 practice/tunnel 是真正的子进程，随守护退出需要回收。
    for n in ('tunnel', 'practice'):
        proc.stop_proc(n)


def acquire_instance_lock():
    runtime.INSTANCE_LOCK_FILE = open(config.INSTANCE_LOCK_PATH, 'a+')
    try:
        fcntl.flock(runtime.INSTANCE_LOCK_FILE.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.get_logger().info('unified supervisor already running; exiting')
        raise SystemExit(0)
    runtime.INSTANCE_LOCK_FILE.seek(0)
    runtime.INSTANCE_LOCK_FILE.truncate()
    runtime.INSTANCE_LOCK_FILE.write(str(os.getpid()))
    runtime.INSTANCE_LOCK_FILE.flush()


def _check_disk_access(logger):
    """启动自检：读一次受 TCC 保护的 ~/Documents。

    macOS 对守护进程的"完整磁盘访问"授权一旦失效，读 ~/Documents 会立刻报
    EPERM（Operation not permitted），且症状是全部接口 500/读取失败而非崩溃。
    这里启动时显式探测并显著告警，避免授权缺失被静默吞掉。
    """
    state = snapshot.full_disk_access()
    if state['ok']:
        logger.info(f'磁盘访问自检通过：可读取 {state["path"]}')
    else:
        logger.error(
            f'磁盘访问自检失败：{state["path"]} 无法读取（{state["error"]}）。'
            f'请在 系统设置 > 隐私与安全性 > 完整磁盘访问 中，为 {config.PYTHON_BIN} '
            f'添加并允许授权，然后重启本守护进程。'
        )


def main():
    logger = log.setup_logging()
    acquire_instance_lock()
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    _check_disk_access(logger)
    for n in config.MANAGED_SERVICES:
        proc.spawn(n)
    # Practice 前端由同一 HTTP 服务托管，不重复启动第二个进程。
    proc.start_supervisors()
    threading.Thread(target=frp88.checkin_loop, daemon=True).start()
    threading.Thread(target=cleanup.cleanup_loop, daemon=True).start()
    # 工具面（18883）与控制面（8888）同进程双监听：切走旧 tool-service 子进程的
    # 几秒空窗里端口可能仍被占用，重试绑定而不是让守护崩溃循环。
    tool_server = None
    for attempt in range(6):
        try:
            tool_server = tools.make_server()
            break
        except OSError:
            if attempt == 5:
                raise
            logger.warning(f'工具面 {config.TOOL_HOST}:{config.TOOL_PORT} 绑定失败，2 秒后重试')
            time.sleep(2)
    tool_server.daemon_threads = True
    threading.Thread(target=tools.serve_forever, args=(tool_server, logger), daemon=True).start()
    server = http.server.ThreadingHTTPServer((config.CONTROL_HOST, config.CONTROL_PORT), control.Handler)
    server.daemon_threads = True
    logger.info(f'unified supervisor {config.CONTROL_HOST}:{config.CONTROL_PORT} pid={os.getpid()}')
    try:
        server.serve_forever()
    finally:
        server.server_close()
        shutdown()


if __name__ == '__main__':
    main()
