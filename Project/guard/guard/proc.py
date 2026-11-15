"""受管服务进程的启停与监督（事件驱动：退出后按自动拉起总开关与手动停止意图决定去留）。"""
import json
import os
import pathlib
import re
import signal
import subprocess
import tempfile
import threading
import time

from . import config, log, runtime, snapshot, util

# 启停互斥统一由 runtime 持有，控制面、监督线程和启动流程共享同一把锁。
START_LOCK = runtime.START_LOCK

# 设备令牌清单文件只是分发产物，真相是 config.DEVICE_TOKENS（守护 App 实测回显的
# X-Android-ID，每台设备一个）。adb shell 读到的 ANDROID_ID 属于 shell 签名，App 从不
# 发送它，历史上被误抄进清单造成两台幽灵设备（2026-09-14 审计清理）。
def device_tokens():
    """当前已知设备真实会发送的身份令牌：小写、去重、按 key 稳定排序。"""
    out = []
    for key in sorted(config.DEVICE_TOKENS):
        token = str(config.DEVICE_TOKENS.get(key) or '').strip().lower()
        if token and token not in out:
            out.append(token)
    return out


def sync_device_allowlist():
    """把设备令牌分发到共享允许清单，返回生效清单。

    该文件同时被守护控制面（文件读写鉴权）和 Practice 设备白名单读取；每次启动受管
    practice 都会先分发，改令牌后重启 practice 即生效，不必重启守护。
    令牌为空时只告警不动文件：宁可维持上一次可用清单，也不把所有设备锁在门外。
    """
    ids = device_tokens()
    if not ids:
        log.get_logger().warning('DEVICE_TOKENS 为空，跳过设备允许清单分发')
        return ids
    path = pathlib.Path(config.DEVICE_ALLOWLIST)
    try:
        try:
            current = [line.strip().lower()
                       for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
        except OSError:
            current = None
        if current != ids:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.allowlist-')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                    handle.write('\n'.join(ids) + '\n')
                os.replace(tmp, path)
            except OSError:
                pathlib.Path(tmp).unlink(missing_ok=True)
                raise
            log.get_logger().info(
                f'设备允许清单已按 DEVICE_TOKENS 分发：{len(ids)} 台 -> {path}')
    except OSError as exc:
        log.get_logger().warning(f'设备允许清单分发失败，沿用现有清单：{exc}')
    return ids


class ExistingProcess:
    """对启动前已经存在的同类进程提供最小的 Popen 兼容接口。"""

    def __init__(self, pid):
        self.pid = int(pid)

    def poll(self):
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return 1
        except PermissionError:
            return None
        return None

    def wait(self, timeout=None):
        deadline = time.time() + (timeout or 0)
        while self.poll() is None:
            if timeout is not None and time.time() >= deadline:
                raise subprocess.TimeoutExpired('existing process', timeout)
            time.sleep(0.5)
        return 0


def existing_pid(name):
    """按该服务的权威监听端口认领已存在实例，避免状态与真实服务脱节。"""
    meta = config.FIXED_SERVICES.get(name)
    if not meta:
        return None
    if meta.get('cmd_match'):
        # 无监听端口的进程型服务（MCP 中枢）：按命令行认领，避免拉起第二个
        result = util.run_cmd(['/usr/bin/pgrep', '-f', meta['cmd_match']])
        for line in result.stdout.splitlines():
            if line.strip().isdigit():
                return int(line.strip())
        return None
    result = util.run_cmd(['/usr/sbin/lsof', '-nP', '-t', f"-iTCP:{meta['port']}", '-sTCP:LISTEN'])
    for line in result.stdout.splitlines():
        if line.strip().isdigit():
            return int(line.strip())
    # frpc 的 remotePort 只存在于远端 frps，本机无监听端口可查；
    # 崩溃接管时按命令行匹配认领，防止拉起第二个 frpc 造成双隧道互抢。
    # 同时匹配源配置与运行时配置两种路径（接管历史遗留实例）。
    if name == 'tunnel':
        result = util.run_cmd(['/usr/bin/pgrep', '-f', r'frpc.*frpc-mac\.toml'])
        for line in result.stdout.splitlines():
            if line.strip().isdigit():
                return int(line.strip())
    return None


_tunnel_lan_ip = None  # 上次拉起隧道时使用的局域网 IP，漂移探测据此感知外部网络变化


def _frpc_toml_with_localip(text, ip):
    """把 practice/管理面两条代理的 localIP 改写为 ip，其余代理不动。
    返回 (新文本, 是否发生变化)。公网与局域网流量因此被服务识别为非回环来源，触发设备白名单。"""
    ports = f'{config.PRACTICE_PORT}|{config.CONTROL_PORT}'
    parts = re.split(r'(?=^\[\[proxies\]\])', text, flags=re.M)
    changed = False
    for i, part in enumerate(parts):
        if re.search(rf'localPort\s*=\s*(?:{ports})\b', part):
            new = re.sub(r'localIP\s*=\s*"[^"]*"', f'localIP = "{ip}"', part, count=1)
            if new != part:
                parts[i] = new
                changed = True
    return ''.join(parts), changed


def refresh_frpc_localip():
    """拉起隧道前渲染 frpc 运行时配置：把业务代理的拨号地址刷成当前局域网 IP（端口一律不变）。
    源配置在项目 config/ 下（守护可读写）；结果写到 Documents 之外的运行时路径——
    launchd 环境里 frpc 自己打开 Documents 内的文件会撞 TCC 同意墙（open 永久挂起）。
    返回 True 表示运行时配置有变化——运行中的 frpc 不会重读配置，调用方须换新实例。"""
    global _tunnel_lan_ip
    ip = snapshot.lan_address()
    try:
        text = config.FRPC_CONFIG.read_text(encoding='utf-8')
    except OSError as exc:
        log.get_logger().warning(f'frpc 源配置读取失败，隧道将沿用现有运行时配置: {exc}')
        return False
    if ip:
        _tunnel_lan_ip = ip
        text, _ = _frpc_toml_with_localip(text, ip)
    try:
        config.FRPC_RUNTIME_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        old = None
        if config.FRPC_RUNTIME_CONFIG.exists():
            old = config.FRPC_RUNTIME_CONFIG.read_text(encoding='utf-8')
        if old != text:
            # 同目录临时文件 + fsync + replace，避免 frpc 读到半截 TOML。
            fd, tmp_name = tempfile.mkstemp(prefix=f'.{config.FRPC_RUNTIME_CONFIG.name}.',
                                            dir=str(config.FRPC_RUNTIME_CONFIG.parent))
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as tmp:
                    tmp.write(text)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tmp_name, config.FRPC_RUNTIME_CONFIG)
            finally:
                try:
                    os.unlink(tmp_name)
                except FileNotFoundError:
                    pass
            if ip:
                log.get_logger().info(f'frpc 运行时配置已渲染（localIP={ip}）')
            return True
        return False
    except OSError as exc:
        log.get_logger().warning(f'frpc 运行时配置写入失败，隧道将沿用现有配置: {exc}')
        return False


def _spawn_unlocked(name):
    if name in config.BUILTIN_SERVICES:
        # 内置服务（工具面随守护进程运行）：没有独立子进程，无可 spawn。
        return
    meta = config.FIXED_SERVICES.get(name) or {}
    if meta.get('external') or meta.get('process_only'):
        # 外部/进程型服务（opencode serve、MCP 中枢）不归守护拉起：
        # 只按端口或命令行认领现有实例，认不到就让它保持"未运行"，绝不代拉。
        pid = existing_pid(name)
        if pid:
            runtime.PROCS[name] = ExistingProcess(pid)
        return
    if runtime.PROCS.get(name) and runtime.PROCS[name].poll() is None:
        return
    if name == 'tunnel':
        # frpc 不会重读配置：运行时配置（含拨号地址与当前局域网 IP 的一致性）有变化时，
        # 杀掉旧实例换新配置重启。spawn cwd 已在 Popen 处针对 tunnel 用 /private/tmp。
        if refresh_frpc_localip():
            old = existing_pid(name)
            if old:
                try:
                    os.killpg(old, signal.SIGTERM)
                    time.sleep(1)
                except OSError:
                    pass
    # LaunchAgent/手动启动切换期间，旧进程可能仍在运行但不再登记在本进程内。
    # 先认领它；只有确认不存在时才真正启动新实例。
    pid = existing_pid(name)
    if pid:
        runtime.PROCS[name] = ExistingProcess(pid)
        return
    # frpc 在 launchd 环境里打开 Documents 内任何文件都会撞 TCC 同意墙（open 永久挂起）；
    # 它只需读 ~/.guard 下的运行时配置，但 stdout/stderr 日志若落在 Documents 同样会挂——
    # 因此 tunnel 的日志统一放 /private/tmp，由 supervisor 侧按需搬运或直接读取。
    if name == 'tunnel':
        out_path = pathlib.Path('/private/tmp/unified-tunnel.log')
    else:
        out_path = config.LOGS / f'unified-{name}.log'
    out = open(out_path, 'ab', buffering=0)
    env = dict(os.environ)
    env['PYTHONUNBUFFERED'] = '1'
    if name == 'practice':
        # Practice 使用统一控制器登记的业务端口，状态接口对外提供真实入口。
        env['PRACTICE_BACKEND_ADDRESS'] = f'0.0.0.0:{config.PRACTICE_PORT}'
        # 开启 practice 自带的设备白名单校验：本机回环免检（handler 内判断），
        # 局域网/公网来源必须带清单内 X-Android-ID。改清单后重启 practice 生效。
        env['PRACTICE_REQUIRE_DEVICE_AUTH'] = '1'
        # 清单由守护按 DEVICE_TOKENS 分发后注入，practice 侧只读环境变量。
        ids = sync_device_allowlist()
        if not ids:
            log.get_logger().error('practice 设备白名单为空，仅本机回环可用')
        env['PRACTICE_PUBLIC_DEVICE_IDS'] = ','.join(ids)
        # 数据落点由守护单一决定：接口日志与模型配置 vault 都在守护状态目录，
        # 技能库直接指向 assets/skill（practice 侧只留同名兜底默认，不再自己猜路径）。
        env['PRACTICE_API_LOG_DIR'] = str(config.API_LOGS)
        env['GUARD_CONFIG_VAULT'] = str(config.VAULT_FILE)
        env['WENZHI_DIR'] = str(config.SKILL_ROOT / 'wenzhi')
        env['PRACTICE_SKILL_DIR'] = str(config.SKILL_ROOT / 'practice')
    if name == 'websearch':
        # 上游只认环境变量：默认引擎与可用引擎白名单由守护定死（本机网络面实测：
        # baidu 相关度最好、bing 可用、sogou 返 0 条、duckduckgo/brave 直连不通）。
        # daemon 本身零鉴权，绑定地址必须由守护锁死回环，不许外部配置推翻。
        env['DEFAULT_SEARCH_ENGINE'] = config.WEBSEARCH_DEFAULT_ENGINE
        env['ALLOWED_SEARCH_ENGINES'] = config.WEBSEARCH_ALLOWED_ENGINES
        env['SEARCH_MODE'] = os.environ.get('GUARD_WEBSEARCH_SEARCH_MODE', 'request')
        env['ENABLE_CORS'] = 'false'
        env['HOME'] = env.get('HOME', str(pathlib.Path.home()))
        if not config.WEBSEARCH_ENTRY.exists():
            raise RuntimeError(f'联网搜索上游未安装：{config.WEBSEARCH_ENTRY}')
    try:
        proc = subprocess.Popen(config.COMMANDS[name],
                                cwd=str(config.PRACTICE_ROOT) if name == 'practice' else
                                    (str(config.WEBSEARCH_ROOT) if name == 'websearch' else
                                        ('/private/tmp' if name == 'tunnel' else str(config.PROJECT_ROOT))),
                                env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
    except OSError as exc:
        out.close()
        log.get_logger().error(f'{name} 启动失败: {exc}')
        raise
    runtime.PROCS[name] = proc
    runtime.LOG_HANDLES[name] = out


def spawn(name):
    """统一启停锁，供 HTTP、监督线程和启动流程共享。"""
    with START_LOCK:
        # 任何显式启动都撤销手动停止意图（含 start/restart 与隧道漂移换新）。
        runtime.MANUAL_STOP.discard(name)
        # 显式启动同样撤销"自愈已放弃"：放弃态只有人来 start/restart 或重开开关能救。
        runtime.SELF_HEAL_GIVEUP.discard(name)
        runtime.SELF_HEAL_INFO.pop(name, None)
        return _spawn_unlocked(name)


def _close_log(name):
    handle = runtime.LOG_HANDLES.pop(name, None)
    if handle is not None:
        try:
            handle.close()
        except OSError:
            pass


def stop_external_pid(pid):
    """关闭当前用户拥有的外部进程；禁止关闭守护自身、PID 1 或 root 进程。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False, 'pid 必须是整数'
    if pid <= 1 or pid == os.getpid():
        return False, '不能关闭守护进程或系统进程'
    result = util.run_cmd(['/bin/ps', '-o', 'uid=', '-p', str(pid)], timeout=3)
    owner = result.stdout.strip()
    if not owner:
        return False, '进程不存在'
    if owner == '0' or owner != str(os.getuid()):
        return False, '只能关闭当前用户拥有的进程'
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return False, '进程已结束'
    except PermissionError:
        return False, '没有权限关闭该进程'
    return True, '已发送关闭信号'


def stop_proc(name):
    """只停止本进程登记的实例；未登记实例绝不按端口/命令行误杀。"""
    if name in config.BUILTIN_SERVICES:
        return False
    with START_LOCK:
        # 先立"手动停止"意图：即使此刻无登记实例（崩溃窗口期），也不许监督线程补拉。
        runtime.MANUAL_STOP.add(name)
        proc = runtime.PROCS.get(name)
        if not proc or proc.poll() is not None:
            runtime.PROCS.pop(name, None)
            _close_log(name)
            return False
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=8)
        except Exception:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                pass
        finally:
            runtime.PROCS.pop(name, None)
            _close_log(name)
    return True


def stop_all(deadline_seconds=4):
    """停机/整体重启用的批量停止：一次齐发 SIGTERM，锁外共同等待，到期升 SIGKILL。

    串行 stop_proc 每个最多等 8 秒，四个服务最坏 32 秒，远超 launchd ExitTimeOut=5——
    守护会被 launchd 直接 SIGKILL，日志句柄没关、半截子进程可能留下（2026-09-14 审计）。
    先批量发终止信号再统一等待，总耗时≈最慢一个服务的退出时间。
    """
    targets = {}
    with START_LOCK:
        for n in config.MANAGED_SERVICES:
            if n in config.DETACHED_SERVICES:
                # 设计为跨守护重启存活：停机不杀、也不立停止意图，
                # 守护回来经 existing_pid 认领继续监督（DETACHED 现为空，机制保留）。
                continue
            runtime.MANUAL_STOP.add(n)  # 先立停止意图，杜绝监督线程在退出前补拉
            proc = runtime.PROCS.get(n)
            if proc is None or proc.poll() is not None:
                runtime.PROCS.pop(n, None)
                _close_log(n)
                continue
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                targets[n] = proc
            except OSError:
                runtime.PROCS.pop(n, None)
                _close_log(n)
    deadline = time.time() + deadline_seconds
    while targets:
        for n, proc in list(targets.items()):
            if proc.poll() is not None:
                targets.pop(n)
                runtime.PROCS.pop(n, None)
                _close_log(n)
        if not targets:
            break
        if time.time() >= deadline:
            log.get_logger().warning(f'批量停止超时，强杀剩余: {",".join(targets)}')
            for n, proc in targets.items():
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                runtime.PROCS.pop(n, None)
                _close_log(n)
            break
        time.sleep(0.2)


def builtin_control(operation):
    """内置服务（工具面）的控制应答：随守护进程运行，无独立生命周期。

    返回 (ok, message)。restart/start 语义上等价于重启守护进程，不在这里执行。
    """
    if operation == 'stop':
        return False, '工具面已内置于守护进程，不能单独停止；如需重启请用守护进程重启'
    return True, '工具路由（/v1/*）随守护进程内嵌运行（8888 监听，仅本机回环可调），健康状态见 /health；重启守护进程即重启工具面'


def _self_heal_give_up(name, reason):
    """放弃自愈：进放弃名单并记原因，供 /status 如实回答；显式 start/restart 可撤销。

    整段吞异常：这里抛出会让监督线程直接死掉，那台服务从此无人看护（静默永久失效），
    比放弃本身严重得多；放弃名单能落笔就先落笔，时间戳与日志都可缺。
    """
    try:
        at = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    except Exception:  # noqa: BLE001
        at = None
    with START_LOCK:
        runtime.SELF_HEAL_GIVEUP.add(name)
        runtime.SELF_HEAL_INFO[name] = {'attempt': config.SELF_HEAL_MAX_ATTEMPTS,
                                        'reason': reason, 'at': at}
    _self_heal_log(f'{name} 自愈失败，放弃自动拉起：{reason}（需 start/restart 或重开自动拉起恢复）')


def _self_heal_log(text):
    """自愈动态双写：守护运行日志 + App 守护日志页（8888 接口日志）。

    用户要在 App 的守护日志里确认「第一次 5 秒、失败后递增」真的生效；
    只写 guard.log 端上看不到。行首带时间戳，App 的日志行解析器能正常归类成「守护」。
    """
    try:
        log.get_logger().warning(text)
    except Exception:  # noqa: BLE001
        pass
    try:
        util.append_api_log(config.CONTROL_PORT,
                            time.strftime('%Y-%m-%d %H:%M:%S') + ' [守护程序] ' + text)
    except Exception:  # noqa: BLE001
        pass


def _self_heal_delay(attempt):
    """第 attempt 次重试前该等多久：5s、15s、45s…，单次上限 config.SELF_HEAL_MAX_DELAY_SEC。"""
    delay = config.SELF_HEAL_RETRY_SEC * (config.SELF_HEAL_BACKOFF_FACTOR ** max(0, attempt - 1))
    return int(min(delay, config.SELF_HEAL_MAX_DELAY_SEC))


def _self_heal_note(name, attempt, reason=None):
    """把当前重试档位写进 /status（attempt=0 表示没有在途重试）。"""
    with START_LOCK:
        if attempt <= 0:
            runtime.SELF_HEAL_INFO.pop(name, None)
            return
        runtime.SELF_HEAL_INFO[name] = {
            'attempt': attempt,
            'nextDelaySec': _self_heal_delay(attempt),
            'reason': reason,
            'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        }


def _supervise(name):
    """事件驱动的单服务监督：异常断开后按 5s→15s→45s… 递进等待重试拉起。

    真正由本守护拉起的子进程（Popen）用无超时 wait()——操作系统在该信号上唤醒，
    全程零轮询、零 CPU；只有"启动前就存在、被我们认领"的旧实例（ExistingProcess）
    不是我们的子进程、无法阻塞 wait，才用带超时的兜底探测（仅这种情况）。

    自愈口径（2026-11-13 用户定案，参数见 config.SELF_HEAL_*）：非手动停止、非守护停机的
    退出算异常断开，第一次等 5 秒拉起；再失败就按 3 倍递增（5s→15s→45s→135s→300s），
    最多 5 次。拉起来的实例活不过 60 秒算这次重试失败，继续下一档；连续 5 次都拉不起
    才放弃，不再无限重启。放弃后线程只挂起，直到显式 start/restart 或重开自动拉起撤销标记。
    """
    fails = 0  # 这一轮连续失败的拉起次数（稳住 60 秒后清零）
    while not runtime.STOPPING:
        spawned_at = time.time()
        if name in runtime.SELF_HEAL_GIVEUP:
            # 已放弃：不主动拉起，只等显式动作摘标记（与 MANUAL_STOP 挂起同一形状）。
            time.sleep(1)
            continue
        try:
            if name in runtime.MANUAL_STOP:
                time.sleep(1)
                continue
            # 不加锁：spawn 自带 START_LOCK 且幂等（存活即直接返回）；PROCS 的读写
            # 统一收敛到 START_LOCK 一把锁，杜绝跨秒级外部 IO 持任何全局锁。
            if not runtime.PROCS.get(name) or runtime.PROCS[name].poll() is not None:
                spawn(name)
                spawned_at = time.time()
        except Exception as exc:
            # 启动抛错＝这次拉起失败：记一档，按递进间隔再试；次数用尽才放弃。
            log.get_logger().error(f'{name} 启动/监督异常: {exc}')
            fails += 1
            if fails > config.SELF_HEAL_MAX_ATTEMPTS:
                _self_heal_give_up(name, f'连续 {fails - 1} 次拉起均启动失败：{exc}')
                fails = 0
                continue
            delay = _self_heal_delay(fails)
            _self_heal_note(name, fails, str(exc))
            _self_heal_log(f'{name} 第 {fails} 次拉起失败，{delay} 秒后再试')
            time.sleep(delay)
            continue
        proc = runtime.PROCS.get(name)
        if proc is None:
            time.sleep(1)
            continue
        if isinstance(proc, subprocess.Popen):
            proc.wait()  # 阻塞到子进程退出；守护停机时 stop_proc 会终止子进程使其返回
        else:
            # ExistingProcess：非本守护的子级，无法阻塞 wait，只能低频探测其存活（每 2 秒）。
            while not runtime.STOPPING and proc.poll() is None:
                time.sleep(2)
        if runtime.STOPPING:
            break
        # 控制面可能已在 wait 返回前替换了实例（restart/换新）：实例已被换掉就不能再按
        # "退出"处理，否则会把刚拉起的服务误标成停止意图。PROCS 的写者（spawn/stop）
        # 都持 START_LOCK，读者必须同锁，否则"发现已退出→摘登记"与"拉起新实例"会竞态。
        with START_LOCK:
            if runtime.PROCS.get(name) is proc:
                runtime.PROCS.pop(name, None)
                _close_log(name)
                replaced = False
            else:
                cur = runtime.PROCS.get(name)
                replaced = cur is not None and cur.poll() is None
        if replaced:
            continue
        with START_LOCK:
            # 保活关闭或用户手动停止：立停止意图并挂起，等待 start/restart 撤旗。
            keep_down = (not runtime.AUTO_RELAUNCH) or (name in runtime.MANUAL_STOP)
            if keep_down:
                runtime.MANUAL_STOP.add(name)
        if keep_down:
            fails = 0
            _self_heal_note(name, 0)
            log.get_logger().info(f'{name} 进程退出；自动拉起关闭或为手动停止，保持停止等待启动指令')
            while not runtime.STOPPING and name in runtime.MANUAL_STOP:
                time.sleep(1)
            continue
        # 上一轮拉起来的实例活够了稳定期：这算新一起异常，重试档位归零重来。
        if time.time() - spawned_at >= config.SELF_HEAL_STABLE_SEC:
            fails = 0
        fails += 1
        if fails > config.SELF_HEAL_MAX_ATTEMPTS:
            _self_heal_give_up(
                name, f'连续 {fails - 1} 次拉起后都没能稳住 {config.SELF_HEAL_STABLE_SEC} 秒')
            fails = 0
            continue
        delay = _self_heal_delay(fails)
        _self_heal_note(name, fails, '进程异常退出')
        _self_heal_log(
            f'{name} 进程异常退出，{delay} 秒后第 {fails} 次拉起'
            f'（最多 {config.SELF_HEAL_MAX_ATTEMPTS} 次）')
        time.sleep(delay)
        if runtime.STOPPING or name in runtime.MANUAL_STOP or not runtime.AUTO_RELAUNCH:
            continue


AUTO_RELAUNCH_FILE = config.AUTO_RELAUNCH_PATH  # 测试/演练用 GUARD_AUTO_RELAUNCH_PATH 指到临时文件


def load_auto_relaunch():
    """启动时读取持久化的自动拉起总开关；缺失或损坏按默认开（传统保活行为）。"""
    try:
        data = json.loads(AUTO_RELAUNCH_FILE.read_text(encoding='utf-8'))
        runtime.AUTO_RELAUNCH = bool(data.get('enabled', True))
    except Exception:
        runtime.AUTO_RELAUNCH = True


def set_auto_relaunch(enabled):
    """切保活总开关并落盘。开启瞬间把所有未运行的托管服务补拉起（含之前手动停下的）。"""
    with START_LOCK:
        runtime.AUTO_RELAUNCH = bool(enabled)
        try:
            AUTO_RELAUNCH_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = AUTO_RELAUNCH_FILE.with_name(f'{AUTO_RELAUNCH_FILE.name}.tmp-{os.getpid()}')
            tmp.write_text(json.dumps({'enabled': runtime.AUTO_RELAUNCH}) + '\n', encoding='utf-8')
            os.chmod(tmp, 0o600)
            os.replace(tmp, AUTO_RELAUNCH_FILE)
        except OSError:
            # 落盘失败不回滚本次生效值；守护重启后按默认开兜底。
            log.get_logger().error('自动拉起开关落盘失败，重启后将回到默认开启')
        if runtime.AUTO_RELAUNCH:
            for n in config.MANAGED_SERVICES:
                runtime.MANUAL_STOP.discard(n)
                # 重开总开关同时撤销自愈放弃标记：用户把开关关掉再打开，就是要它重新尝试。
                runtime.SELF_HEAL_GIVEUP.discard(n)
                runtime.SELF_HEAL_INFO.pop(n, None)
                cur = runtime.PROCS.get(n)
                if cur is None or cur.poll() is not None:
                    runtime.PROCS.pop(n, None)
                    _close_log(n)
                    try:
                        _spawn_unlocked(n)
                    except Exception as exc:
                        log.get_logger().error(f'{n} 开启自动拉起时启动失败: {exc}')
    return runtime.AUTO_RELAUNCH


def _tunnel_drift_probe():
    """frp 拨号地址随局域网 IP 漂移时须换新配置重启隧道。

    这不是内部可观测的状态，而是外部网络变化（DHCP 重分配/换网），本机没有可直接
    挂钩的进程事件；故保留一个低频探测，且仅在隧道进程确实存活时才唤醒，避免空转。
    """
    while not runtime.STOPPING:
        time.sleep(60)
        if runtime.STOPPING:
            return
        # 不加锁：lan_address/stop/spawn 都是秒级外部操作，持全局锁会把 /status 卡住；
        # 整段兜异常——探测线程若因一次异常死掉，IP 漂移换址功能会静默永久失效。
        try:
            proc = runtime.PROCS.get('tunnel')
            if proc is None or proc.poll() is not None:
                continue
            if not _tunnel_lan_ip:
                continue
            ip = snapshot.lan_address()
            if ip and ip != _tunnel_lan_ip:
                log.get_logger().info(f'局域网 IP 变化 {_tunnel_lan_ip} → {ip}，重启隧道')
                stop_proc('tunnel')
                spawn('tunnel')
        except Exception as exc:
            log.get_logger().warning(f'隧道漂移探测异常（下轮重试）: {exc}')


def start_supervisors():
    """为每个受管子服务启用一个独立监督线程（事件驱动），并启动隧道漂移探测。"""
    for n in config.MANAGED_SERVICES:
        threading.Thread(target=_supervise, args=(n,), daemon=True).start()
    threading.Thread(target=_tunnel_drift_probe, daemon=True).start()
