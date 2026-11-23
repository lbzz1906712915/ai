"""88FRP 面板（https://88frp.com/）：登录、签到与流量额度查询。

本模块只负责面板业务逻辑；所有能力通过守护程序 HTTP 控制面暴露，
不对外提供任何直接调用入口。
"""
import json
import os
import pathlib
import re
import socket
import threading
import time
import urllib.error
import urllib.request

from . import config, util

# 面板 token 是本模块自己的运行态（2026-09-14 审计：此前藏在"只放常量"的 config 里）。
# 缓存读写统一过锁：并发 401 时曾有检查后行动的窗口（旧 token 覆盖新 token）。
PANEL_AUTH = {'token': None}
_PANEL_LOCK = threading.Lock()


def _panel_token():
    with _PANEL_LOCK:
        return PANEL_AUTH.get('token')


def _panel_token_set(token):
    with _PANEL_LOCK:
        PANEL_AUTH['token'] = token


def panel_account():
    data = util.read_json_file(config.PANEL_ACCOUNT_FILE)
    if not isinstance(data, dict):
        return None, None
    return data.get('username'), data.get('password')


def panel_login():
    username, password = panel_account()
    if not username or not password:
        return None, '88FRP 面板账号未配置'
    body = json.dumps({'username': username, 'password': password}).encode()
    req = urllib.request.Request(config.PANEL_BASE + '/auth/login', data=body, method='POST',
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode())
        token = (payload.get('data') or {}).get('token')
        if not token:
            return None, '面板登录响应缺少 token'
        _panel_token_set(token)
        return token, None
    except Exception as exc:
        return None, f'面板登录失败：{exc}'


def panel_call(path, method='GET', data=None):
    token = _panel_token() or panel_login()[0]
    if not token:
        return None, '88FRP 面板账号未配置'
    for attempt in (0, 1):
        headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(config.PANEL_BASE + path, method=method, data=data,
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode()), None
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 0:
                with _PANEL_LOCK:
                    if PANEL_AUTH.get('token') == token:
                        PANEL_AUTH['token'] = None
                        relogin = True
                    else:
                        # 别的线程已换上新 token：直接复用，不再重复登录
                        token = PANEL_AUTH['token']
                        relogin = False
                if relogin:
                    token = panel_login()[0]
                if not token:
                    return None, '面板登录失败'
                continue
            # 面板对重复签到等场景会回 4xx，但响应体仍是正常 JSON（如"今日已签到"），
            # 读出来按正常响应返回，由调用方按 success/message 判断语义。
            try:
                return json.loads(exc.read().decode()), None
            except Exception:
                return None, f'面板请求失败：HTTP {exc.code}'
        except Exception as exc:
            return None, f'面板请求失败：{exc}'
    return None, '面板请求失败'


def _signed_today(right):
    last_sign_in = str(right.get('lastSignInTime') or '')
    # lastSignInTime 是北京时间的裸时间却带 Z 后缀，取日期段与本地当天比对即可。
    if last_sign_in[:10] == util.today_local():
        return True
    state = util.read_json_file(config.CHECKIN_STATE_FILE)
    return isinstance(state, dict) and state.get('date') == util.today_local()


def today_gift_gb():
    """今天这一班签到实际到手的流量（GB）。

    注意它**不是**面板的 giftTraffic（赠送余额）：签到成功后守护立刻自动兑换进套餐，
    面板余额马上归零，拿它当"今日获取"恒为 0（2026-11-07 用户报的 0 兆 bug 根因）。
    真实到手数在签到成功的当场写进 CHECKIN_STATE_FILE（addedGb），这里按日取。
    """
    state = util.read_json_file(config.CHECKIN_STATE_FILE)
    if not isinstance(state, dict) or state.get('date') != util.today_local():
        return 0.0
    try:
        return float(state.get('addedGb') or 0)
    except (TypeError, ValueError):
        return 0.0


def tunnel_quota():
    if not all(panel_account()):
        return {'ok': False, 'configured': False, 'error': '88FRP 面板账号未配置'}
    sub_payload, err = panel_call('/subscriptions/mine')
    if err:
        return {'ok': False, 'configured': True, 'error': err}
    subs = (sub_payload or {}).get('data')
    if isinstance(subs, dict):
        subs = [subs]
    sub = (subs or [{}])[0]
    # 套餐是永久的：traffic_limit_gb 是套餐给的总量，无月度重置；签到送的进赠送余额。
    user_payload, _ = panel_call('/users/mine')
    right = (((user_payload or {}).get('data') or {}).get('valueAddedRight')) or {}
    signed_today = _signed_today(right)
    try:
        gift = float(right.get('giftTraffic') or 0)
    except (TypeError, ValueError):
        gift = 0.0
    return {'ok': True, 'configured': True, 'signedInToday': signed_today,
            'todayGiftGb': today_gift_gb(),
            'giftTrafficGb': gift, 'subscription': sub}


def _frpc_proxy_states():
    """从 frpc 运行日志提取各通道最近一次状态：'运行中' / 最近错误文本。

    frpc 每条代理状态行形如 `... [proxies_name] start proxy success` 或含 error/fatal。
    """
    try:
        # frpc 日志在 /private/tmp（Documents 内文件会触发 launchd 环境 TCC 同意墙，见 proc.spawn）。
        raw = pathlib.Path(config.TUNNEL_LOG_PATH).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return {}
    states = {}
    for line in util.strip_ansi(raw).splitlines():
        for name in re.findall(r'\[([A-Za-z0-9]{12,16})\]', line):
            low = line.lower()
            if 'start proxy success' in low:
                states[name] = '运行中'
            elif ('error' in low or 'fatal' in low) and 'proxy' in low:
                # 只留每个通道最近一条错误行
                states[name] = line.split('] ', 1)[-1][:80]
    return states


def _probe_tunnel(remote_port):
    """真连一次公网通道：TCP 握手成功且能等到 HTTP 响应头才算通。

    空探测（探测完立刻断开）：不发数据、不计流量，只证明 frps 与本机代理之间的
    这条链路当前真实可达；日志里旧的 "start proxy success" 证明不了这一点。
    """
    try:
        with socket.create_connection((config.frp_server_host(), remote_port), timeout=4) as s:
            s.settimeout(4)
            s.sendall(b'GET / HTTP/1.0\r\nHost: probe.invalid\r\n\r\n')
            data = s.recv(256)
            head = data.decode('latin-1', 'replace')
            status = head.split(' ', 1)
            return len(data) > 12 and status[0].startswith('HTTP/')
    except OSError:
        return False


def probe_tunnels():
    """并发探测全部通道，返回 {proxies_name: '运行中'|'已断开'}。

    必须并发：串行逐个 4 秒超时最坏要 12 秒，通道列表接口会明显变慢。
    """
    ports = {}
    try:
        # 通道与端口的权威来源是 frpc 配置（面板数据有延迟，且探测对象必须是公网端口）。
        text = config.FRPC_RUNTIME_CONFIG.read_text(encoding='utf-8')
    except OSError:
        try:
            text = config.FRPC_CONFIG.read_text(encoding='utf-8')
        except OSError:
            return {}
    blocks = re.split(r'(?=^\[\[proxies\]\])', text, flags=re.M)
    for block in blocks:
        m_name = re.search(r'^name\s*=\s*"([^"]+)"', block, re.M)
        m_port = re.search(r'^remotePort\s*=\s*(\d+)', block, re.M)
        if m_name and m_port:
            ports[m_name.group(1)] = int(m_port.group(1))
    results, threads = {}, []
    lock = threading.Lock()

    def _run(name, port):
        ok = _probe_tunnel(port)
        with lock:
            results[name] = '运行中' if ok else '已断开'

    for name, port in ports.items():
        th = threading.Thread(target=_run, args=(name, port), daemon=True)
        th.start()
        threads.append(th)
    for th in threads:
        th.join(timeout=6)
    return results


# ---- 节点自愈：跟随面板换节点 + 自动切到可用节点 ----
# 2026-11-23：成都节点整机失联（22/80/443/1210 全超时），frpc 只会无限重连，
# 面板换节点后本机配置也没人改。这里把"探测 → 对齐面板 → 换节点 → 写回配置"
# 收成一条链，进程重启由调用方（proc 的隧道探测线程）负责，本模块不碰进程。

def _tcp_reachable(host, port, timeout=4):
    try:
        with socket.create_connection((str(host), int(port)), timeout=timeout):
            return True
    except (OSError, TypeError, ValueError):
        return False


def _subscription_info():
    payload, err = panel_call('/subscriptions/mine')
    if err:
        return None, err
    subs = (payload or {}).get('data')
    if isinstance(subs, dict):
        subs = [subs]
    sub = (subs or [{}])[0]
    if sub.get('id') is None:
        return None, '未找到套餐订阅'
    return sub, None


def panel_tunnels(sub_id):
    payload, err = panel_call(f'/tunnels/subscription/{sub_id}')
    if err:
        return None, err
    return ((payload or {}).get('data') or []), None


def available_nodes(sub_id):
    payload, err = panel_call(f'/tunnels/subscription/{sub_id}/available-nodes')
    if err:
        return None, err
    return (((payload or {}).get('data') or {}).get('nodes') or []), None


def switch_node(sub_id, old_node_id, new_node_id):
    body = json.dumps({'oldNodeId': old_node_id, 'newNodeId': new_node_id}).encode()
    payload, err = panel_call(f'/subscriptions/switch-node/{sub_id}', method='POST', data=body)
    if err:
        return False, err
    data = payload if isinstance(payload, dict) else {}
    if data.get('success') is True:
        return True, None
    return False, str(data.get('message') or data.get('msg') or '切换节点失败')


def _panel_node_of(tunnels, sub):
    """隧道实际所在节点：以隧道记录为准，订阅上的 node_address 会滞后（换节点后仍是旧值）。"""
    for t in tunnels or []:
        if isinstance(t, dict) and t.get('node_address'):
            return {'id': t.get('node_id'), 'address': t.get('node_address'),
                    'port': int(t.get('node_port') or 1210), 'name': t.get('node_name') or ''}
    if isinstance(sub, dict) and sub.get('node_address'):
        return {'id': sub.get('node_id'), 'address': sub.get('node_address'),
                'port': int(sub.get('node_port') or 1210), 'name': sub.get('node_name') or ''}
    return None


def sync_frpc_config(node, tunnels):
    """把面板的节点地址与各通道公网端口写回源配置。

    remotePort 也可能随换节点变（面板允许该端口范围时），所以按 proxies_name 逐块对齐，
    不只改 serverAddr。返回 {'changed': bool, ...}；写盘用临时文件原子替换。
    """
    try:
        text = config.FRPC_CONFIG.read_text(encoding='utf-8')
    except OSError as exc:
        return {'changed': False, 'error': f'读取 frpc 配置失败：{exc}'}
    new = text
    if node:
        new = re.sub(r'^serverAddr\s*=\s*"[^"]*"',
                     f'serverAddr = "{node["address"]}"', new, flags=re.M)
        new = re.sub(r'^serverPort\s*=\s*\d+',
                     f'serverPort = {int(node["port"])}', new, flags=re.M)
    ports = {}
    for t in tunnels or []:
        if not isinstance(t, dict):
            continue
        name, port = str(t.get('proxies_name') or ''), t.get('remote_port')
        if name and isinstance(port, int):
            ports[name] = port
    if ports:
        parts = re.split(r'(?=^\[\[proxies\]\])', new, flags=re.M)
        for i, part in enumerate(parts):
            m = re.search(r'^name\s*=\s*"([^"]+)"', part, re.M)
            if m and m.group(1) in ports:
                parts[i] = re.sub(r'^remotePort\s*=\s*\d+',
                                  f'remotePort = {ports[m.group(1)]}', part,
                                  count=1, flags=re.M)
        new = ''.join(parts)
    changed = new != text
    if changed:
        try:
            tmp = config.FRPC_CONFIG.with_name(config.FRPC_CONFIG.name + '.tmp')
            tmp.write_text(new, encoding='utf-8')
            os.replace(tmp, config.FRPC_CONFIG)
        except OSError as exc:
            return {'changed': False, 'error': f'写入 frpc 配置失败：{exc}'}
    return {'changed': changed, 'node': node, 'remotePorts': ports}


_ROUTE_LOCK = threading.Lock()
_SWITCH_COOLDOWN = 600  # 秒：两次自动换节点之间的最短间隔，避免节点刚恢复又被频繁切走


def _route_state():
    state = util.read_json_file(config.TUNNEL_ROUTE_STATE_FILE)
    return state if isinstance(state, dict) else {}


def heal_route(force=False):
    """隧道不通时的一条龙自愈（只改配置，不重启进程）。

    调用方（proc 的隧道探测线程）发现所有通道探测失败后调用；返回的 action：
    - 'config'：面板上的节点/端口已变（用户手动换节点），配置已同步，需重启 frpc；
    - 'switch'：自动切到另一个在线且 TCP 可达的节点，配置已同步，需重启 frpc；
    - 'none'：还没到换节点时机（冷却中）或无需动作；
    - 'failed'：面板不可用 / 没有可切换的在线节点，detail 说明原因。
    """
    with _ROUTE_LOCK:
        sub, err = _subscription_info()
        if err:
            return {'action': 'failed', 'detail': err}
        tunnels, err = panel_tunnels(sub['id'])
        if err:
            return {'action': 'failed', 'detail': err}
        node = _panel_node_of(tunnels, sub)
        synced = sync_frpc_config(node, tunnels)
        if synced.get('changed'):
            return {'action': 'config', 'node': node,
                    'detail': f'面板节点已变化，配置已同步到 {node and node.get("address")}'}

        state = _route_state()
        now = time.time()
        try:
            last_at = float(state.get('lastSwitchAt') or 0)
        except (TypeError, ValueError):
            last_at = 0.0
        if not force and now - last_at < _SWITCH_COOLDOWN:
            left = int(_SWITCH_COOLDOWN - (now - last_at))
            return {'action': 'none', 'detail': f'换节点冷却中（还剩 {left} 秒）'}

        nodes, err = available_nodes(sub['id'])
        if err:
            return {'action': 'failed', 'detail': err}
        current_id = (node or {}).get('id')
        tried = set(state.get('deadNodes') or [])

        def _load(n):
            try:
                return int(n.get('client_counts') or 10 ** 9)
            except (TypeError, ValueError):
                return 10 ** 9

        # 只从"可用"（在线）里挑：网页上的负载就是 client_counts（接入客户端数），取最低；
        # 面板说在线但 TCP 实测不通的跳过（成都那次就是面板状态滞后于整机失联）。
        candidates = [n for n in nodes if isinstance(n, dict)
                      and n.get('id') != current_id
                      and str(n.get('status')).lower() == 'online'
                      and n.get('can_select') is not False
                      and n.get('id') not in tried]
        candidates.sort(key=lambda n: (_load(n), n.get('id') or 0))
        for cand in candidates:
            cid = cand.get('id')
            if not _tcp_reachable(cand.get('address'), cand.get('port') or 1210):
                tried.add(cid)   # 面板说在线但实测不通：记下来，本轮不再试
                continue
            ok, err = switch_node(sub['id'], current_id, cid)
            if not ok:
                return {'action': 'failed', 'detail': err}
            util.write_json_file(config.TUNNEL_ROUTE_STATE_FILE,
                                 {'lastSwitchAt': now, 'from': current_id, 'to': cid,
                                  'address': cand.get('address'), 'load': _load(cand),
                                  'deadNodes': []})
            time.sleep(1)
            tunnels, err = panel_tunnels(sub['id'])
            node2 = _panel_node_of(tunnels or [], sub)
            sync_frpc_config(node2, tunnels or [])
            return {'action': 'switch', 'from': node, 'to': node2,
                    'detail': (f'已换节点 {node and node.get("address")} → '
                               f'{node2 and node2.get("address")}'
                               f'（可用节点里负载最低，client_counts={_load(cand)}）')}
        util.write_json_file(config.TUNNEL_ROUTE_STATE_FILE,
                             {'deadNodes': sorted(x for x in tried if x is not None),
                              'lastCheckAt': now})
        return {'action': 'failed', 'detail': '没有可切换的在线节点'}


def route_status():
    """当前节点、最近一次切换记录（供隧道页/排查用，不打网络）。"""
    state = _route_state()
    return {'serverHost': config.frp_server_host(), 'lastSwitchAt': state.get('lastSwitchAt'),
            'from': state.get('from'), 'to': state.get('to'), 'deadNodes': state.get('deadNodes') or []}


def tunnel_healthcheck():
    """每日巡检：真实探测两条公网通道；失联就对齐面板，再切到可用且负载最低的节点。

    返回 needRestart=True 时由调用方（schedule 的 tunnel_check 任务）重启 frpc 使新配置生效；
    本模块不碰进程。每天只跑一班是用户 2026-11-23 的定案，不做 60 秒轮询。
    """
    live = probe_tunnels()
    if live and all(v == '运行中' for v in live.values()):
        return {'ok': True, 'action': 'none',
                'detail': f'两条通道均通畅（{config.frp_server_host()}）',
                'live': live, 'needRestart': False}
    # 守护刚启动/任务启动补跑时 frpc 可能还在登录，首次探测失败不代表节点挂了：
    # 给它 10 秒再复测一次，仍不通才进入换节点（避免把正常节点误切走）。
    time.sleep(10)
    live = probe_tunnels()
    if not live:
        return {'ok': False, 'action': 'failed', 'detail': '读不到 frpc 通道配置',
                'live': live, 'needRestart': False}
    if all(v == '运行中' for v in live.values()):
        return {'ok': True, 'action': 'none',
                'detail': f'两条通道均通畅（{config.frp_server_host()}）',
                'live': live, 'needRestart': False}
    result = heal_route(force=True)
    action = result.get('action')
    return {'ok': action in ('config', 'switch'), 'action': action,
            'detail': result.get('detail') or '',
            'live': live, 'needRestart': action in ('config', 'switch'), 'heal': result}


_OVERVIEW_CACHE = {'at': 0.0, 'data': None}
_OVERVIEW_CACHE_LOCK = threading.Lock()
_OVERVIEW_TTL = 15  # 秒：App 进隧道页/签到后会反复拉，15 秒内的重复请求直接回缓存


def _panel_get_multi(paths):
    """并行拉多个面板 GET：串行一发约 0.4s，4 发要 1.6s+；并发后只等最慢的一发。"""
    out = {}
    lock = threading.Lock()

    def _run(key, path):
        payload, err = panel_call(path)
        with lock:
            out[key] = (payload, err)

    threads = []
    for key, path in paths.items():
        th = threading.Thread(target=_run, args=(key, path), daemon=True)
        th.start()
        threads.append(th)
    for th in threads:
        th.join(timeout=20)
    return out


def _tunnel_overview_fetch():
    """通道列表 + 运行状态 + 官方按天流量汇总（今天/近7天/近30天）。原始拉取实现。"""
    if not all(panel_account()):
        return {'ok': False, 'configured': False, 'error': '88FRP 面板账号未配置'}
    sub_payload, err = panel_call('/subscriptions/mine')
    if err:
        return {'ok': False, 'configured': True, 'error': err}
    subs = (sub_payload or {}).get('data')
    if isinstance(subs, dict):
        subs = [subs]
    sub = (subs or [{}])[0]
    sub_id = sub.get('id')
    if sub_id is None:
        return {'ok': False, 'configured': True, 'error': '未找到套餐订阅'}
    # 其余三发互不依赖（都只要 sub_id），并行拉； tunnels 里 FAIL 也先降级成空列表，
    # 让通道状态（本地真连探测）尽量照常输出，而不是整页报错。
    results = _panel_get_multi({'tunnels': f'/tunnels/subscription/{sub_id}',
                                'user': '/users/mine',
                                'traffic': f'/traffic-logs/subscription/{sub_id}'})
    tunnels_payload, terr = results.get('tunnels', ({}, '面板请求失败'))
    user_payload = (results.get('user') or ({}, None))[0]
    traffic_payload, ferr = results.get('traffic', ({}, '面板请求失败'))
    if terr:
        return {'ok': False, 'configured': True, 'error': terr}
    tunnels = (tunnels_payload or {}).get('data') or []
    states = _frpc_proxy_states()
    live = probe_tunnels()
    items = []
    for t in tunnels:
        name = str(t.get('proxies_name') or '')
        # 状态以真连结果为准：通了就是运行中；没通就是已断开——不再沿用日志里
        # 过去的 "start proxy success"（连接断掉后那行不会消失，曾把断链显示成运行中）。
        # 日志里的最近错误仍保留：断开时比"已断开"三个字更有用，能看到断的原因。
        if live.get(name) == '运行中':
            status = '运行中'
        elif live.get(name) == '已断开':
            status = states.get(name) if states.get(name) not in (None, '运行中') else '已断开'
        else:
            status = '状态未知'
        items.append({'name': t.get('name') or name, 'protocol': t.get('protocol') or 'tcp',
                      'remotePort': t.get('remote_port'), 'localPort': t.get('local_port'),
                      'active': bool(t.get('is_active')),
                      'status': status})
    right = (((user_payload or {}).get('data') or {}).get('valueAddedRight')) or {}
    try:
        gift = float(right.get('giftTraffic') or 0)
    except (TypeError, ValueError):
        gift = 0.0
    if ferr:
        return {'ok': False, 'configured': True, 'error': ferr}
    rows = (traffic_payload or {}).get('data') or []
    rows = [r for r in rows if isinstance(r, dict) and str(r.get('date') or '')]
    rows.sort(key=lambda r: r['date'], reverse=True)
    def _day(r):
        try:
            return int(r.get('inboundTraffic') or 0) + int(r.get('outboundTraffic') or 0)
        except (TypeError, ValueError):
            return 0
    days = [{'date': r['date'], 'bytes': _day(r)} for r in rows]
    def _sum(n):
        return sum(d['bytes'] for d in days[:n])
    used, limit = sub.get('traffic_used_gb'), sub.get('traffic_limit_gb')
    used_val = used if isinstance(used, (int, float)) else float(used or 0)
    used_val = _refine_used(used_val, days)
    return {'ok': True, 'configured': True, 'signedInToday': _signed_today(right), 'giftTrafficGb': gift,
            'todayGiftGb': today_gift_gb(),
            'serverHost': config.frp_server_host(),
            'route': route_status(),
            'tunnels': items,
            'traffic': {'today': _sum(1), 'sevenDays': _sum(7), 'thirtyDays': _sum(30), 'days': days},
            'usedGb': used_val,
            'usedGbOfficial': used if isinstance(used, (int, float)) else float(used or 0),
            'limitGb': limit if isinstance(limit, (int, float)) else float(limit or 0)}


# ---- 精确用量：官方 traffic_used_gb 只保留两位小数，靠"阶梯式 0.01 跳变"前进（0.87→0.90 一次跳 3 个百分点）。 ----
# 真实总量 = 官方值（±0.005 舍入误差）+ 当日字节增量。做法：记住上次显示值和当日字节数，
# 每次在显示值上加字节增量保持连续；官方值小幅步进被吸收（显示不动），
# 偏差超 0.02（新的一天/重置/兑换赠送）才重新锚定到官方值。锚点落盘跨守护重启。
def _refine_used(official_gb, days):
    today = util.today_local()
    today_bytes = next((d['bytes'] for d in days if d['date'] == today), 0)
    state = util.read_json_file(config.TUNNEL_USED_ANCHOR_FILE)
    if not isinstance(state, dict):
        state = {}
    try:
        prev_official = float(state.get('officialGb') or 0)
        prev_display = float(state.get('displayGb') or 0)
        prev_bytes = int(state.get('todayBytes') or 0)
    except (TypeError, ValueError):
        prev_official = prev_display = 0.0
        prev_bytes = 0

    def _anchor(display):
        util.write_json_file(config.TUNNEL_USED_ANCHOR_FILE,
                             {'officialGb': official_gb, 'displayGb': display,
                              'todayBytes': today_bytes, 'at': time.time()})
        return round(display, 4)

    if prev_bytes <= 0 or official_gb < prev_official - 1e-9:
        return _anchor(official_gb)                      # 首次或官方回退（新周期）→ 锚定官方值
    estimate = prev_display + (today_bytes - prev_bytes) / 1e9
    if abs(estimate - official_gb) > 0.02:
        return _anchor(official_gb)                      # 官方大幅变动 → 重新锚定
    return _anchor(max(estimate, official_gb - 0.005))   # 真实总量不会低于官方值减半个舍入单位


def tunnel_overview(force=False):
    """通道列表 + 运行状态 + 官方按天流量汇总（今天/近7天/近30天）。

    官方流量明细按订阅汇总（/traffic-logs/subscription/{id}），没有分通道数据，
    所以各通道只给端口与运行状态；总流量明细最近 30 天。
    成功结果缓存 15 秒：慢的从来不是数据量（响应只有 ~1.8KB），是面板要串行/并发
    拉 4 发 HTTPS；缓存让 App 短时间内的重复刷新瞬时返回。
    """
    with _OVERVIEW_CACHE_LOCK:
        cached = _OVERVIEW_CACHE
        if not force and cached['data'] is not None and time.time() - cached['at'] < _OVERVIEW_TTL:
            return cached['data']
    result = _tunnel_overview_fetch()
    if result.get('ok'):
        with _OVERVIEW_CACHE_LOCK:
            _OVERVIEW_CACHE['at'] = time.time()
            _OVERVIEW_CACHE['data'] = result
    return result


def tunnel_redeem_gift():
    """把签到赠送流量按账面余额一次性兑换进套餐（等价官网"赠送转套餐"按钮）。

    兑换后 giftTraffic 归零、套餐 traffic_limit_gb 相应增大；无赠送余额时是安全空操作。
    """
    # 两个前置读互不依赖，并行拉：串行一发 0.4s，签到+兑换链路每次都要走这里。
    results = _panel_get_multi({'user': '/users/mine', 'subs': '/subscriptions/mine'})
    user_payload, uerr = results.get('user', ({}, '面板请求失败'))
    sub_payload, serr = results.get('subs', ({}, '面板请求失败'))
    if uerr or serr:
        return {'ok': False, 'error': uerr or serr}
    right = (((user_payload or {}).get('data') or {}).get('valueAddedRight')) or {}
    try:
        gift = float(right.get('giftTraffic') or 0)
    except (TypeError, ValueError):
        gift = 0.0
    if gift <= 0:
        return {'ok': True, 'redeemed': False, 'message': '没有可兑换的赠送流量'}
    subs = (sub_payload or {}).get('data')
    if isinstance(subs, dict):
        subs = [subs]
    sub_id = ((subs or [{}])[0]).get('id')
    if sub_id is None:
        return {'ok': False, 'error': '未找到套餐订阅，无法兑换'}
    body = json.dumps({'subscriptionId': sub_id, 'trafficValue': gift}).encode()
    payload, err = panel_call('/subscriptions/redeem-gift-traffic', method='POST', data=body)
    if err:
        return {'ok': False, 'error': err}
    data = payload if isinstance(payload, dict) else {}
    inner = data.get('data') or {}
    if data.get('success') is True:
        return {'ok': True, 'redeemed': True, 'addedTrafficGb': inner.get('addedTraffic'),
                'remainingGiftTrafficGb': inner.get('remainingGiftTraffic')}
    return {'ok': False, 'error': str(data.get('message') or data.get('msg') or '兑换失败'), 'raw': data}


def tunnel_checkin():
    if not all(panel_account()):
        return {'ok': False, 'configured': False, 'error': '88FRP 面板账号未配置'}
    payload, err = panel_call('/domain/value-added-rights/signIn', method='POST')
    if err:
        return {'ok': False, 'configured': True, 'error': err}
    data = payload if isinstance(payload, dict) else {}
    message = str(data.get('message') or data.get('msg') or '')
    if message.lower() == 'success':
        message = '签到成功'
    signed = data.get('success') is True or '已签到' in message
    if signed:
        util.write_json_file(config.CHECKIN_STATE_FILE,
                             {'date': util.today_local(), 'at': util.now_iso_utc()})
    result = {'ok': True, 'configured': True, 'signed': signed, 'message': message or '签到完成', 'raw': data}
    # 签到到手（含"今日已签到"补跑）后，把赠送流量自动兑换进套餐；失败不挡签到结果。
    # 兑换到底多少（GB）当场记进签到状态：App 的"今日签到加了 X"读它，不读面板余额——
    # 余额兑换后立刻归零，用它当"今日获取"恒为 0（2026-11-07 用户报的 0 兆 bug 根因）。
    if signed:
        redeem = tunnel_redeem_gift()
        added = 0.0
        if isinstance(redeem, dict):
            try:
                added = float(redeem.get('addedTrafficGb') or 0)
            except (TypeError, ValueError):
                added = 0.0
        util.write_json_file(config.CHECKIN_STATE_FILE,
                             {'date': util.today_local(), 'at': util.now_iso_utc(),
                              'addedGb': round(added, 3), 'redeemed': bool(redeem.get('redeemed')),
                              'redeemMessage': str(redeem.get('message') or redeem.get('error') or '')[:60]})
        result['redeem'] = redeem
        result['addedTrafficGb'] = added
    return result


def checkin_done_today():
    """当天是否已签到成功（只读本地状态文件，供调度判定，不打网络）。"""
    state = util.read_json_file(config.CHECKIN_STATE_FILE)
    return isinstance(state, dict) and state.get('date') == util.today_local()

# 每日自动签到的排班（当天没签成就一直补、未配置账号一小时后再看）统一在 schedule.py：
# 本模块只提供签到动作与"今天签没签"的判定，不再自带 while 循环。
