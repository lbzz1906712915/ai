"""状态快照与服务发现。"""
import os
import pathlib
import time

from . import config, health, runtime, util


def discover_listeners():
    """读取真实监听端口，并将临时开发工具端口单独归类。"""
    services, temporary = {}, {}
    # 管理界面只展示常用业务入口；Practice 由统一控制器登记。
    known_names = {19531: 'Practice', 3082: 'Harness 局域网代理', 3080: 'Harness 本体', 18883: 'DSH Gateway 工具面'}
    known_names[config.GOOSE_PORT] = 'Goose ACP 服务'
    result = util.run_cmd(['/usr/sbin/lsof', '-nP', '-iTCP', '-sTCP:LISTEN'])
    for line in result.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 10:
            continue
        command, pid = fields[0], fields[1]
        endpoint = fields[-2] if fields[-1] == '(LISTEN)' else fields[-1]
        if ':' not in endpoint:
            continue
        raw_port = endpoint.rsplit(':', 1)[-1].rstrip(')')
        if not raw_port.isdigit() or int(raw_port) == config.CONTROL_PORT:
            continue
        port = int(raw_port)
        key = f'{command.lower()}-{port}'
        if port in known_names:
            category, lifecycle = '项目服务', '常驻'
        elif command == 'java':
            category, lifecycle = '开发工具', '可关闭'
        elif command == 'adb':
            category, lifecycle = '开发工具', '按需常驻'
        elif command in ('rapportd', 'ControlCe'):
            category, lifecycle = '系统服务', '系统常驻'
        elif command in ('clash-ver', 'verge-mih'):
            category, lifecycle = '第三方代理', '按需常驻'
        else:
            category, lifecycle = '其他', '未知'
        item = {'id': key, 'name': known_names.get(port, f'{command} 服务'),
                'port': port, 'pid': int(pid) if pid.isdigit() else None,
                'process': command, 'healthy': True, 'discovered': True,
                'category': category, 'lifecycle': lifecycle}
        (services if port in known_names else temporary)[key] = item
    return services, temporary


def lan_address():
    result = util.run_cmd(['/sbin/ifconfig'])
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith('inet ') and not line.startswith('inet 127.') and '169.254.' not in line:
            return line.split()[1]
    return None


def harness_launch_token():
    """从 harness.out.log 读当前 3080 进程打印的最新 launch token。

    dsh web 每次启动随机重发 token（进程存活期内稳定），壳写死 token 必然失效；
    壳经发现服务动态取用，3080 重启后壳下一次冷启动即恢复局域网直连。
    """
    import re
    try:
        text = pathlib.Path('/Users/mac/.dsh/harness.out.log').read_text(
            encoding='utf-8', errors='replace')
        matches = re.findall(r'dsh web: \S+\?token=([A-Za-z0-9_-]+)', text)
        return matches[-1] if matches else None
    except OSError:
        return None


def gateway_discovery():
    host = lan_address()
    lan_url = f'http://{host}:{config.HARNESS_LAN_PORT}/' if host else None
    tunnel_url = f'http://{config.HARNESS_TUNNEL_HOST}:{config.HARNESS_TUNNEL_PORT}/' if config.HARNESS_TUNNEL_PORT else None
    # 401 token 门也算可达：壳拿路由后再自己探测，healthy 只回答"网络通不通"。
    lan_healthy = bool(lan_url and health.reachable(lan_url))
    tunnel_healthy = bool(tunnel_url and health.reachable(tunnel_url))
    launch_token = harness_launch_token()
    return {
        'schema': 'dsh.discovery.v1',
        'instanceId': f'{os.uname().nodename}:{os.getuid()}',
        'generatedAt': util.now_iso_utc(),
        'ttlSec': 30,
        'launchToken': launch_token,
        'services': {
            'harness-gateway': {
                'state': 'running' if lan_healthy or tunnel_healthy else 'unreachable',
                'routes': ([{'name': 'lan', 'baseUrl': lan_url, 'transport': 'lan', 'priority': 10, 'healthy': lan_healthy}] if lan_url else []) + ([
                    {'name': 'frp', 'baseUrl': tunnel_url, 'transport': 'frp', 'priority': 20, 'healthy': tunnel_healthy}
                ] if tunnel_url else []),
            }
        }
    }


def full_disk_access():
    """实时探测本进程树对受 TCC 保护的 ~/Documents 的读取权限。

    这是守护能否读用户目录的硬指标：授权一旦失效会立刻报 EPERM（Operation not permitted），
    症状是全部接口 500/读取失败而非崩溃。把它放进 /status，授权健康对用户/客户端直接可见。
    """
    try:
        os.listdir(config.BASE)
        return {'ok': True, 'path': str(config.BASE), 'interpreter': config.PYTHON_BIN}
    except OSError as exc:
        return {'ok': False, 'path': str(config.BASE), 'error': str(exc), 'interpreter': config.PYTHON_BIN}


def snapshot():
    discovered, _temporary = discover_listeners()
    discovered_by_port = {item.get('port'): item for item in discovered.values()}
    # 固定服务槽位的状态必须以真实监听端口/健康探针为准，而不是只看本守护进程是否持有 Popen。
    services = {}
    for service_id, meta in config.FIXED_SERVICES.items():
        proc = runtime.PROCS.get(service_id) or (runtime.PROCS.get('practice') if service_id == 'practice-front' else None)
        port = meta['port']
        endpoint = meta.get('health_url', f"http://127.0.0.1:{port}{meta.get('health_path', '/')}")
        discovered_item = discovered_by_port.get(port)
        is_listening = discovered_item is not None
        process_running = bool(proc and proc.poll() is None)
        # FRP 的 remotePort 只存在于远端 frps，本机不会监听 10585；隧道健康以
        # frpc 进程存活为主，避免把正常运行的公网代理误判为故障。
        if meta.get('health_skip'):
            # practice-front 与后端同进程：不发探测请求（日志里不再刷无名 GET /），循环后复用后端结果。
            is_healthy = False
        else:
            is_healthy = process_running if meta.get('listener_only') else (
                health.reachable(endpoint) if meta.get('health_reachable') else health.healthy(endpoint)
            )
        running = process_running or is_listening or is_healthy
        services[service_id] = {
            'id': service_id, 'name': meta['name'], 'port': port,
            'pid': proc.pid if proc and (proc.poll() is None) else (discovered_item.get('pid') if discovered_item else None), 'process': meta['process'],
            'healthy': is_healthy,
            'running': running, 'discovered': is_listening,
            'category': '项目服务', 'lifecycle': '常驻',
        }
    # 复用槽位：practice-front 直接跟随 practice 的健康结论。
    if 'practice-front' in services and 'practice' in services:
        services['practice-front']['healthy'] = services['practice']['healthy']
    return {
        'ok': True,
        'service': config.GATEWAY_NAME,
        'version': config.GATEWAY_VERSION,
        'control': {'host': config.CONTROL_HOST, 'port': config.CONTROL_PORT, 'pid': os.getpid()},
        'full_disk_access': full_disk_access(),
        'services': services,
        'temporary_services': _temporary,
    }
