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

from . import config, control, learner, log, loop, proc, quota_relay, runtime, schedule, snapshot, tools

# 主控制面 server 引用：信号处理器用它触发 serve_forever 优雅退出。
_CONTROL_SERVER = None
# 静默播放监督线程的停止事件（见 loop.supervisor_forever）
_LOOP_STOP_EVENT = None


def shutdown(*_):
    runtime.STOPPING = True
    if _LOOP_STOP_EVENT is not None:
        _LOOP_STOP_EVENT.set()
    # harness 由 launchd 独立保活、tool-service 内嵌于本进程，退出时都不需要单独处理；
    # 所有本守护托管的子服务都必须回收，避免新增服务在退出后遗留。
    proc.stop_all()
    # 额度转发口跑在本进程的线程里，退出时显式收掉，不让 LISTEN 留在端口上
    quota_relay.stop()
    # serve_forever 只认 server.shutdown() 置位的停止标志；不在标志位上它永远轮询，
    # 进程就会挂着不退（SIGTERM 卡死）。shutdown() 会阻塞到循环退出，信号处理器
    # 运行在主线程，必须丢到独立线程执行，否则死锁。
    server = _CONTROL_SERVER
    if server is not None:
        threading.Thread(target=server.shutdown, daemon=True).start()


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


def _reconcile_learner_task(logger):
    """启动对账：Harness 侧那条「每日归档提炼」提醒必须还在，专用提炼会话不能被归档。

    提炼的排班真相在 Harness 侧（守护不再排 03:00 那一班，原因见 learner.py），
    守护只负责"提醒还在不在、专用会话能不能跑起来"。Harness 比自己起得晚是常态，
    所以退避重试，绝不拖住 8888 的绑定（这个函数跑在独立线程里）。
    """
    for attempt in range(6):
        try:
            result = learner.ensure_daily_task(logger)
        except Exception as exc:  # noqa: BLE001 — 对账失败只影响提炼，不许掀翻守护启动
            result = {'ok': False, 'pending': False, 'error': str(exc)[:200]}
        if result.get('ok'):
            logger.info(f'Harness 每日提炼提醒就绪：{result.get("taskId")}'
                        f'（专用会话 {result.get("scratchSessionId")}）')
            return
        if result.get('pending'):
            # 指令已发出、只是还没回读确认：重发会把同一件事排两遍，交给下次启动/查询再认领。
            logger.warning(f'Harness 每日提炼提醒待确认：{result.get("error")}')
            return
        logger.warning(f'Harness 每日提炼提醒对账未通过（第 {attempt + 1} 次）：{result.get("error")}')
        if runtime.STOPPING:
            return
        time.sleep(20)
    logger.error('Harness 每日提炼提醒对账连续失败：提炼不会自动跑，先在 Harness「自动化任务」里确认它还在')


def _start_learner_reconcile(logger):
    threading.Thread(target=_reconcile_learner_task, args=(logger,), daemon=True,
                     name='dsh-learner-reconcile').start()


def main():
    logger = log.setup_logging()
    acquire_instance_lock()
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    _check_disk_access(logger)
    # 先恢复自动拉起总开关的持久值再启动服务；守护自身启动不算"掉线"，无条件补齐全家桶。
    # 单个服务起不来（二进制缺失、TCC 拦截）绝不能把整个守护拖进 launchd 崩溃循环：
    # 监听 8888 还没绑定就退出，等于全部能力不可用——监督线程带退避会自行重试。
    proc.load_auto_relaunch()
    for n in config.MANAGED_SERVICES:
        try:
            proc.spawn(n)
        except Exception as exc:
            logger.error(f'{n} 启动失败，监督线程将退避重试: {exc}')
    # Practice 前端由同一 HTTP 服务托管，不重复启动第二个进程。
    proc.start_supervisors()
    # 定时任务统一排班：情绪面样本/临时目录清理/88FRP 签到/元衡签到等，
    # 清单、开关、触发时刻与重试都在 schedule.py（守护 App「定时任务」页管理，无需重启）。
    # 每日提炼不在其中：它由 Harness 侧「自动化任务」每天 03:00 投递给专用会话，
    # 守护只在启动时对账那条提醒还在不在（learner.ensure_daily_task）。
    schedule.start()
    _start_learner_reconcile(logger)
    quota_relay.start()  # 额度页 b.ai 的定向转发口（只放行 api.b.ai:443，见 quota_relay.py）
    # 静默播放监督：引擎意外死掉且还显式处于启动态时重拉（限流）；引擎进程独立于守护，
    # 守护升级重启不打断正在循环的播放，本线程只负责"死了再拉活"。
    global _LOOP_STOP_EVENT
    _LOOP_STOP_EVENT = threading.Event()
    threading.Thread(target=loop.supervisor_forever, args=(_LOOP_STOP_EVENT,), daemon=True,
                     name='dsh-loop-supervisor').start()
    # 额度页不再有守护侧轮询：App 首次进页面取一次凭证，之后四家余额由手机直连（见 snapshot.provider_credentials）
    # 单监听双面（2026-09-06 端口统一）：8888 同时承载管理路由与工具路由。
    # 工具路由 /v1/* 仅本机回环可调（tools.GatewayHandler 来源闸门）。
    # 切走旧 tool-service 子进程的几秒空窗里端口可能仍被占用，
    # 重试绑定而不是让守护崩溃循环。
    server = None
    for attempt in range(6):
        try:
            server = http.server.ThreadingHTTPServer(
                (config.CONTROL_HOST, config.CONTROL_PORT), tools.GatewayHandler)
            break
        except OSError:
            if attempt == 5:
                raise
            if runtime.STOPPING:  # 停机信号已触发，不再拖着重试
                break
            logger.warning(f'网关 {config.CONTROL_HOST}:{config.CONTROL_PORT} 绑定失败，2 秒后重试')
            time.sleep(2)
    if server is None:
        shutdown()
        return
    server.daemon_threads = True
    globals()['_CONTROL_SERVER'] = server
    if runtime.STOPPING:
        # SIGTERM 落在"绑定成功之前、赋值之后"的窗口：shutdown 当时拿不到 server，
        # 只能在这里补查一次，否则会带着停止意图永久 serve_forever。
        server.server_close()
        shutdown()
        return
    logger.info(f'unified supervisor {config.CONTROL_HOST}:{config.CONTROL_PORT} pid={os.getpid()}')
    try:
        server.serve_forever()
    finally:
        server.server_close()
        shutdown()


if __name__ == '__main__':
    main()
