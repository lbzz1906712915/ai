"""入口编排：实例锁、信号处理、后台循环线程与 HTTP 控制面。

本模块是守护进程的启动入口（main），业务逻辑全部在包内其他模块完成；
对外只暴露 HTTP 控制面，不暴露任何 Python 调用入口。
"""
import http.server
import os
import signal
import threading
import time

from . import (android_mdns_listen, api_doc_md, api_usage, bai_proxy, config, control, log,
               morning_audio, opengo_proxy, platform as host, proc, quota_relay, runtime,
               schedule, snapshot, tools)

# 主控制面 server 引用：信号处理器用它触发 serve_forever 优雅退出。
_CONTROL_SERVER = None


def shutdown(*_):
    runtime.STOPPING = True
    api_usage.stop()  # 接口热度计数：置停止事件并在刷盘线程退出前落最后一笔
    # tool-service 内嵌于本进程，退出时不需要单独处理；
    # 本守护托管的子服务里非 DETACHED 的必须回收，避免退出后遗留
    # （DETACHED 含 bridge：守护重启不连坐聊天桥，2026-11-05 换代 OpenCode；旧聊天桥进程已随 Pi 退役删除）。
    proc.stop_all()
    # 额度转发口跑在本进程的线程里，退出时显式收掉，不让 LISTEN 留在端口上
    quota_relay.stop()
    android_mdns_listen.stop()  # mDNS 监听子进程跟守护一起收
    bai_proxy.stop()
    opengo_proxy.stop()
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
    """接口文档静态正文 + 内容清单：启动时与现场对齐一次（内容没变不落盘）。

    放后台线程：一份 200KB 的渲染不该挡在 8888 绑定前面；生成失败只记日志，
    文档页拿不到正文时如实回 404，不拖垮守护。
    内容清单（assets/Document/内容清单.md）是 AI 侧查参数的唯一入口，排在接口文档之后：
    它的第三节直接取刚渲染好的模块名，前后必须一致。
    """
    try:
        changed = api_doc_md.sync()
        if changed:
            log.get_logger().info(f'api-docs 静态正文已更新: {", ".join(changed)}')
    except Exception as exc:  # noqa: BLE001 — 文档生成失败不能影响守护启动
        log.get_logger().warning(f'api-docs 静态正文生成失败: {exc}')
    try:
        if tools.sync_content_manifest():
            log.get_logger().info(f'内容清单已更新: {tools.MANIFEST_DOC}')
    except Exception as exc:  # noqa: BLE001 — 清单生成失败只影响查参数，不影响能力本身
        log.get_logger().warning(f'内容清单生成失败: {exc}')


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
    if config.SKIP_MANAGED_SERVICES:
        # 并跑演练 / 打包自检：只验证 HTTP 面本身，绝不去认领或启停线上子服务
        logger.info('GUARD_SKIP_MANAGED_SERVICES=1：跳过子服务启动与监督（自检模式）')
    else:
        for n in config.MANAGED_SERVICES:
            try:
                proc.spawn(n)
            except Exception as exc:
                logger.error(f'{n} 启动失败，监督线程将退避重试: {exc}')
        # Practice 前端由同一 HTTP 服务托管，不重复启动第二个进程。
        proc.start_supervisors()
    # 定时任务统一排班：情绪面样本/临时目录清理/88FRP 签到等，
    # 清单、开关、触发时刻与重试都在 schedule.py（守护 App「定时任务」页管理，无需重启）。
    schedule.start()
    # 上一次早听播完没发出去的补 Stop：后台线程被进程重启带走时，音箱会一直挂在
    # 暂停态闪灯（2026-11-08 早上就这样挂了一整天），启动时按 state 里的记录补上。
    morning_audio.resume_pending_stop()
    android_mdns_listen.start()  # 设备上线 mDNS 事件 → 立即跑一轮保活（无轮询，见模块注释）
    # 设备发现预热：/status 快路的缓存先在后台算一版，守护重启后的第一个下拉不等冷缓存
    snapshot.device_discovery_cached(warm=True)
    api_usage.start()  # 接口调用热度计数（接口文档页数据源）：加载历史 + 60 秒脏刷盘线程
    threading.Thread(target=_sync_api_docs, daemon=True).start()  # 接口文档静态正文跟上规格
    quota_relay.start()  # 额度页 b.ai 的定向转发口（只放行 api.b.ai:443，见 quota_relay.py）
    bai_proxy.start()  # Bridge（opencode）侧 b.ai 回环转发口（Node 直连被 DNS 污染，见 bai_proxy.py）
    opengo_proxy.start()  # OpenCode Go 补头转发口（TRAE 无自定义请求头，见 opengo_proxy.py）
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
