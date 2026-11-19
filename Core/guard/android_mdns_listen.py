"""无线设备 mDNS 上线监听（事件驱动，不打轮询）。

设备和 Mac 同处一个局域网时，adbd 会持续广播 _adb-tls-connect 服务；Mac 侧以组播推送
收广播（dns-sd -B 长驻订阅），应用层零轮询。设备进入局域网、或无线调试开关重新打开的
时刻，本监听收一次 Add 事件——立即跑一轮无线设备保活（android_keepalive 任务本体：
逐台核对，缺哪台只补哪台，救不回来再升级扫描）。

上线信号三路互补，各自独立兜到：
- 本监听（mDNS 组播事件）：覆盖"没装 App 的设备"；但本 Wi-Fi 实测会挡平板的新广播，
  广播到不了 Mac 就收不到事件。
- 设备 App 主动信号（守护 App 网络可用时 POST android_keepalive/run）：单播可靠，
  覆盖广播被挡的场景；App 进程被系统冻结时发不出。
- 兜底定时（每 1.5 小时一班 android_keepalive）：前两路双哑（广播被挡 + 系统冻结 App）
  的最后防线。

三个动作源最终都汇到 schedule.run_now('android_keepalive')：与定时一班共用任务锁，
绝不双跑；设备都在线时只是读一次 adb 设备列表（毫秒级），无感。
"""
import re
import threading
import time

from . import config, log, platform as host, runtime

_REPLAY_GRACE_SECONDS = 5.0   # dns-sd 启动会把现存服务全部重放一遍，这批不算"新上线"
_EVENT_DEBOUNCE_SECONDS = 60.0
_RESTART_DELAY_SECONDS = 5.0
_LINE = re.compile(r'^\d+:\d+:\d+\.\d+\s+(Add|Rmv)\s+')


def _parse_add_event(line):
    """一行 dns-sd 输出 → (实例名, 设备名) 或 None；只认清单内目标的 Add 事件。"""
    stripped = line.strip()
    m = _LINE.match(stripped)
    if not m or m.group(1) != 'Add':
        return None
    # 行尾是实例名（列头会随事件整行打印，取最后一个空格段最稳）
    instance = stripped.rsplit(None, 1)[-1]
    for label, serial, _ip in getattr(config, 'ANDROID_KEEPALIVE_DEVICES', ()):
        if serial and serial in instance:
            return instance, label
    return None


class MdnsListener:
    """dns-sd 子进程 + 读事件线程；守护停机时子进程一并收掉。"""

    def __init__(self):
        self._proc = None

    def start(self):
        if self._thread_alive():
            return
        threading.Thread(target=self._loop, daemon=True,
                         name='guard-android-mdns-listen').start()

    def _thread_alive(self):
        return self._proc is not None or getattr(self, '_started', False)

    def stop(self):
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001 —— 收尾永远不抬错误
                pass

    def _fire(self, logger, instance, label):
        """事件 → 跑一轮保活；run_now 与定时一班共锁，正在跑时排队不双跑。

        先过 `schedule.keepalive_gate()`：设备都在线、或离线设备还在退避冷却时直接跳过，
        不产生运行记录（2026-11-13 用户报"报警太多"，闸门把事件噪声压掉）。"""
        from . import schedule
        try:
            need, why = schedule.keepalive_gate()
        except Exception as exc:  # noqa: BLE001 —— 闸门出错按"要跑"处理，不误挡
            need, why = True, f'闸门异常：{exc}'
        if not need:
            logger.info(f'mDNS 上线事件（{label}）跳过：{why}')
            return
        try:
            out = schedule.run_now('android_keepalive')
        except ValueError as exc:   # 任务被删除后的口径（_require_live 抛出）
            logger.info(f'mDNS 上线事件（{label}）放下：{str(exc)[:120]}')
            return
        except Exception as exc:    # noqa: BLE001 —— 单次触发失败不影响监听续命
            logger.warning(f'mDNS 上线事件（{label}）触发失败：{exc}')
            return
        if isinstance(out, dict) and out.get('ok') is False:
            logger.warning(f'mDNS 上线事件（{label}）：{out.get("result")}')

    def _loop(self):
        logger = log.get_logger()
        started = time.monotonic()
        last_fired = {}   # instance → 上次触发时刻（同一实例去抖）
        self._started = True
        while not runtime.STOPPING:
            proc = None
            try:
                proc = host.mdns_listen('_adb-tls-connect._tcp')
                if proc is None:
                    logger.info('当前平台没有 mDNS 订阅工具，跳过设备上线事件通道（靠 App 信号与兜底定时）')
                    return
                self._proc = proc
                for raw in proc.stdout:
                    if runtime.STOPPING:
                        break
                    event = _parse_add_event(raw.decode('utf-8', errors='replace'))
                    if event is None:
                        continue
                    instance, label = event
                    if time.monotonic() - started < _REPLAY_GRACE_SECONDS:
                        continue  # 启动回放：现存服务不算上线事件
                    if time.monotonic() - last_fired.get(instance, 0) < _EVENT_DEBOUNCE_SECONDS:
                        continue
                    last_fired[instance] = time.monotonic()
                    logger.info(f'mDNS 收到设备上线事件：{instance}（{label}）')
                    self._fire(logger, instance, label)
            except Exception as exc:  # noqa: BLE001 —— 读流中断只重建订阅，不带走守护
                logger.warning(f'mDNS 监听读流中断，重建订阅：{exc}')
            finally:
                if proc is not None:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                self._proc = None
            if runtime.STOPPING:
                break
            time.sleep(_RESTART_DELAY_SECONDS)
            started = 0.0   # 重建订阅不再是启动回放；后到的 Add 都算真事件


_LISTENER = MdnsListener()


def start():
    """守护启动装配入口（main.py 调用）：按事件跑保活，不占轮询。"""
    _LISTENER.start()


def stop():
    _LISTENER.stop()
