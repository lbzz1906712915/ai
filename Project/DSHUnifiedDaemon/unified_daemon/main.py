"""入口编排：实例锁、信号处理、后台循环线程与 HTTP 控制面。

本模块是守护进程的启动入口（main），业务逻辑全部在包内其他模块完成；
对外只暴露 HTTP 控制面，不暴露任何 Python 调用入口。
"""
import fcntl
import http.server
import os
import signal
import threading

from . import cleanup, config, control, frp88, log, proc, runtime


def shutdown(*_):
    runtime.STOPPING = True
    for n in ('tunnel', 'tool-service', 'harness', 'practice'):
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


def main():
    logger = log.setup_logging()
    acquire_instance_lock()
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    for n in ('practice', 'harness', 'tool-service', 'tunnel'):
        proc.spawn(n)
    # Practice 前端由同一 HTTP 服务托管，不重复启动第二个进程。
    threading.Thread(target=proc.monitor, daemon=True).start()
    threading.Thread(target=frp88.checkin_loop, daemon=True).start()
    threading.Thread(target=cleanup.cleanup_loop, daemon=True).start()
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
