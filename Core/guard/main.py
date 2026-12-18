"""入口编排：实例锁、信号处理、后台循环线程与 HTTP 控制面。

本模块是守护进程的启动入口（main），业务逻辑全部在包内其他模块完成；
对外只暴露 HTTP 控制面，不暴露任何 Python 调用入口。
"""
import http.server
import os
import signal
import threading
import time

from . import (api_doc_md, api_usage, chat_contract, config,
               control, edition, log, platform as host, proc,
               runtime, schedule, snapshot, tokenhub_proxy, tools, update)

if not edition.lite():
    # mDNS 上线监听是 macOS 本机能力（dns-sd / adb 保活）；Windows 精简版不带也不启动。
    from . import android_mdns_listen

# 主控制面 server 引用：信号处理器用它触发 serve_forever 优雅退出。
_CONTROL_SERVER = None


def shutdown(*_):
    runtime.STOPPING = True
    api_usage.stop()  # 接口热度计数：置停止事件并在刷盘线程退出前落最后一笔
    # tool-service 内嵌于本进程，退出时不需要单独处理；
    # 本守护托管的子服务里非 DETACHED 的必须回收，避免退出后遗留
    # （DETACHED 含 bridge：守护重启不连坐聊天桥，2026-11-05 换代 OpenCode；旧聊天桥进程已随 Pi 退役删除）。
    proc.stop_all()
    # 转发口跑在本进程的线程里，退出时显式收掉，不让 LISTEN 留在端口上
    if not edition.lite():
        android_mdns_listen.stop()  # mDNS 监听子进程跟守护一起收
    tokenhub_proxy.stop()
    # serve_forever 只认 server.shutdown() 置位的停止标志；不在标志位上它永远轮询，
    # 进程就会挂着不退（SIGTERM 卡死）。shutdown() 会阻塞到循环退出，信号处理器
    # 运行在主线程，必须丢到独立线程执行，否则死锁。
    server = _CONTROL_SERVER
    if server is not None:
        threading.Thread(target=server.shutdown, daemon=True).start()


def acquire_instance_lock():
    runtime.INSTANCE_LOCK_FILE = open(config.INSTANCE_LOCK_PATH, 'a+')
    if not host.try_lock(runtime.INSTANCE_LOCK_FILE):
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
    if not state.get('available', True):
        logger.info(f'磁盘访问自检跳过：{state.get("note") or "当前平台无 TCC 授权"}')
        return
    if state['ok']:
        logger.info(f'磁盘访问自检通过：可读取 {state["path"]}')
    else:
        logger.error(
            f'磁盘访问自检失败：{state["path"]} 无法读取（{state["error"]}）。'
            f'请在 系统设置 > 隐私与安全性 > 完整磁盘访问 中，为 {config.PYTHON_BIN} '
            f'添加并允许授权，然后重启本守护进程。'
        )


def _sync_api_docs():
    """接口文档静态正文：启动时与现场对齐一次（内容没变不落盘）。

    放后台线程：一份 200KB 的渲染不该挡在 8888 绑定前面；生成失败只记日志，
    文档页拿不到正文时如实回 404，不拖垮守护。
    """
    try:
        changed = api_doc_md.sync()
        if changed:
            log.get_logger().info(f'api-docs 静态正文已更新: {", ".join(changed)}')
    except Exception as exc:  # noqa: BLE001 — 文档生成失败不能影响守护启动
        log.get_logger().warning(f'api-docs 静态正文生成失败: {exc}')


def main():
    logger = log.setup_logging()
    acquire_instance_lock()
    # SIGBREAK 是 Windows 独有的控制台事件（Ctrl+Break / 关闭控制台窗口）；没有就跳过。
    for _sig in ('SIGTERM', 'SIGINT', 'SIGBREAK'):
        _handler = getattr(signal, _sig, None)
        if _handler is not None:
            try:
                signal.signal(_handler, shutdown)
            except (OSError, ValueError):
                pass
    _check_disk_access(logger)
    # 先恢复自动拉起总开关的持久值再启动服务；守护自身启动不算"掉线"，无条件补齐全家桶。
    # 单个服务起不来（二进制缺失、TCC 拦截）绝不能把整个守护拖进 launchd 崩溃循环：
    # 监听 8888 还没绑定就退出，等于全部能力不可用——监督线程带退避会自行重试。
    proc.load_auto_relaunch()
    proc.sync_device_allowlist()
    if config.SKIP_MANAGED_SERVICES:
        # 并跑演练 / 打包自检：只验证 HTTP 面本身，绝不去认领或启停线上子服务
        logger.info('GUARD_SKIP_MANAGED_SERVICES=1：跳过子服务启动与监督（自检模式）')
    else:
        for n in config.MANAGED_SERVICES:
            if not edition.service_enabled(n):
                # lite 版：隧道（frpc）与联网搜索（node）在 Windows 上没有对应物，不拉起。
                logger.info(f'lite 版跳过托管服务：{n}')
                continue
            try:
                proc.spawn(n)
            except Exception as exc:
                logger.error(f'{n} 启动失败，监督线程将退避重试: {exc}')
        proc.start_supervisors()
    # 定时任务统一排班：情绪面样本/临时目录清理/88FRP 签到等，
    # 清单、开关、触发时刻与重试都在 schedule.py（守护 App「定时任务」页管理，无需重启）。
    schedule.start()
    update.start()  # Windows 精简版：定时查更新通道并自动拉包换新（Mac full 直接跳过）
    # 聊天轮次提醒音：让聊天域事件中枢常驻（没人订阅也不退出），
    # 这样手机没开 App 时"一轮任务结束"仍能立刻响一声（见 chat_contract.Hub.always_on）。
    try:
        chat_contract.hub().always_on()
    except Exception as exc:  # noqa: BLE001 — 提醒旁路起不来不能拖垮守护
        logger.warning(f'聊天提醒中枢启动失败（提醒音将不可用）：{exc}')
    if not edition.lite():
        android_mdns_listen.start()  # 设备上线 mDNS 事件 → 立即跑一轮保活（无轮询，见模块注释）
    # 设备发现预热：/status 快路的缓存先在后台算一版，守护重启后的第一个下拉不等冷缓存
    snapshot.device_discovery_cached(warm=True)
    api_usage.start()  # 接口调用热度计数（接口文档页数据源）：加载历史 + 60 秒脏刷盘线程
    threading.Thread(target=_sync_api_docs, daemon=True).start()  # 接口文档静态正文跟上规格
    tokenhub_proxy.start()  # TokenHub 定向转发口（上游默认边缘证书过期，见 tokenhub_proxy.py）
    # 额度页不再有守护侧轮询：App 首次进页面取一次凭证，之后各家余额由手机直连（见 snapshot.provider_credentials）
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
