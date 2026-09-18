"""状态快照与服务发现。"""
import os
import pathlib
import time
import re
import json
import time
import threading
import concurrent.futures
import urllib.request
import urllib.error
import http.cookiejar

from . import config, health, log, runtime, util


def discover_listeners():
    """读取真实监听端口，并将临时开发工具端口单独归类。"""
    services, temporary = {}, {}
    # 管理界面只展示常用业务入口；Practice 由统一控制器登记。
    known_names = {19531: "Practice", 3082: "Harness 局域网代理", 3080: "Harness 本体"}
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
    # 两条路由并发探测：公网路由不通时要吃满超时，串行会把 /discovery 拖到 3s+。
    probes = health.probe_all([
        ('lan', (lambda u=lan_url: bool(u) and health.reachable(u)) if lan_url else None),
        ('tunnel', (lambda u=tunnel_url: bool(u) and health.reachable(u)) if tunnel_url else None),
    ])
    lan_healthy = bool(lan_url) and probes.get('lan') is True
    tunnel_healthy = bool(tunnel_url) and probes.get('tunnel') is True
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


def mac_process_name(command, args):
    """从完整启动命令生成用户可理解的程序名，避免 ps comm 的 15 字符截断。"""
    text = args or command or ''
    app_paths = re.findall(r'(?:^|/)([^/]+)\.app/(?:Contents/)', text)
    if app_paths:
        return app_paths[-1]
    # 注意转义：raw 串里写 \\ 匹配的是反斜杠字符，'\.appex' 分支此前永远匹配不上（死代码）。
    appex_paths = re.findall(r'(?:^|/)([^/]+)\.appex/(?:Contents/)', text)
    if appex_paths:
        return appex_paths[-1]
    if 'GradleDaemon' in text:
        return 'Gradle Daemon'
    if 'KotlinCompileDaemon' in text:
        return 'Kotlin 编译器守护'
    if '/dsh/lib/bin.js' in text and ' web' in text:
        return 'DeepSeek Harness'
    if 'unified_daemon' in text or 'unified-daemon.py' in text:
        return 'DSH 统一守护'
    if 'Safari' in text or 'safari' in text:
        return 'Safari'
    tokens = text.split()
    if tokens:
        executable = tokens[0].strip(chr(34) + chr(39))
        base = executable.rsplit('/', 1)[-1]
        if base in ('python', 'python3', 'node', 'java') and len(tokens) > 1:
            scripts = [t for t in tokens[1:] if not t.startswith('-')]
            if scripts:
                candidate = scripts[0].rsplit('/', 1)[-1]
                if candidate not in ('-c',):
                    return candidate.rsplit('.', 1)[0]
        if base:
            return base
    return '未知进程'


def mac_processes():
    """Mac 当前进程快照：读取系统 ps 输出，不执行进程命令。"""
    rows = []
    try:
        result = util.run_cmd(['/bin/ps', '-axo', 'pid=,uid=,pcpu=,pmem=,comm=,args='], timeout=3)
        own = os.getpid()
        for line in result.stdout.splitlines():
            parts = line.strip().split(None, 5)
            if len(parts) < 5:
                continue
            try:
                pid = int(parts[0]); uid = int(parts[1]); cpu = float(parts[2]); mem = float(parts[3])
            except ValueError:
                continue
            if pid == own or pid <= 1:
                continue
            command = parts[4].rsplit('/', 1)[-1]
            args = parts[5].strip() if len(parts) > 5 else command
            if cpu < 1.0 and mem < 1.0:
                continue
            name = mac_process_name(command, args)
            rows.append({'pid': pid, 'name': name, 'command': args[:180],
                         'cpuPercent': round(cpu, 1), 'memoryPercent': round(mem, 1),
                         'usagePercent': round(min(100.0, max(0.0, cpu + mem)), 1),
                         'status': 'running', 'closable': uid == os.getuid() and pid not in (os.getpid(),)})
    except Exception:
        return []
    # 列表优先处理总使用率最高的进程；同值时再按 CPU、内存稳定排序。
    rows.sort(key=lambda x: (x['usagePercent'], x['cpuPercent'], x['memoryPercent']), reverse=True)
    return rows[:80]


def mac_apps():
    """Mac 运行程序清单（程序粒度，非 ps 进程粒度）：lsappinfo 一次列出前台应用与
    后台挂起程序（type=BackgroundOnly/UIElement），coalition 里的 pid 集合用于聚合
    ps 的 CPU/内存。进程视图只保留 ≥1% 占用的进程，几乎不耗资源的常驻程序正好被滤掉，
    常驻程序要看这份数据。"""
    try:
        result = util.run_cmd(['/usr/bin/lsappinfo', 'list'], timeout=4)
        text = (result.stdout or '') if result else ''
    except Exception:
        return []
    parsed, cur = [], None
    for line in text.splitlines():
        head = re.match(r'^\s*\d+\)\s+"(.*?)"\s+ASN:', line)
        if head:
            cur = {'name': head.group(1), 'pid': 0, 'bundleId': '', 'path': '',
                   'type': '', 'pids': set(), 'front': '(in front)' in line}
            parsed.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith('pid ='):
            m = re.search(r'pid\s*=\s*(\d+)', s)
            if m:
                cur['pid'] = int(m.group(1))
            t = re.search(r'type="([^"]+)"', s)
            if t:
                cur['type'] = t.group(1)
        elif s.startswith('bundleID='):
            m = re.search(r'bundleID="([^"]+)"', s)
            if m:
                cur['bundleId'] = m.group(1)
        elif s.startswith('bundle path='):
            m = re.search(r'"(.*)"', s)
            if m:
                cur['path'] = m.group(1)
        elif s.startswith('coalition:'):
            m = re.search(r'\{([^}]*)\}', s)
            if m:
                cur['pids'] = {int(x) for x in m.group(1).split() if x.isdigit()}
    stats = {}
    try:
        psres = util.run_cmd(['/bin/ps', '-axo', 'pid=,uid=,pcpu=,pmem='], timeout=3)
        for line in psres.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                try:
                    stats[int(parts[0])] = (int(parts[1]), float(parts[2]), float(parts[3]))
                except ValueError:
                    pass
    except Exception:
        pass
    own = os.getuid()
    # 同一 App 的 helper 进程往往各自注册一条 ASN（如 Electron 系会裂成好几行同名）：
    # 按 bundleID（无 ID 时按名字）合并成一个程序，pid 取并集后再聚合，防重复计数。
    merged = {}
    for a in parsed:
        if a['pid'] <= 1:
            continue
        key = a['bundleId'] or a['name']
        g = merged.get(key)
        if g is None:
            g = {'name': a['name'], 'pid': a['pid'], 'bundleId': a['bundleId'], 'path': a['path'],
                 'pids': set(), 'background': True, 'front': False, 'uid': None}
            merged[key] = g
        g['pids'] |= a['pids'] | {a['pid']}
        g['background'] = g['background'] and a['type'] != 'Foreground'
        g['front'] = g['front'] or a['front']
        if a['type'] == 'Foreground':
            g['name'], g['pid'] = a['name'], a['pid']  # 主登记条的称呼/pid 更权威
        st = stats.get(a['pid'])
        if st and g['uid'] is None:
            g['uid'] = st[0]
    out = []
    for g in merged.values():
        cpu = sum(stats[p][1] for p in g['pids'] if p in stats)
        mem = sum(stats[p][2] for p in g['pids'] if p in stats)
        out.append({'pid': g['pid'], 'name': g['name'], 'bundleId': g['bundleId'],
                    'background': g['background'], 'front': g['front'],
                    'processCount': sum(1 for p in g['pids'] if p in stats),
                    'cpuPercent': round(cpu, 1), 'memoryPercent': round(mem, 1),
                    'closable': g['uid'] == own and g['pid'] != os.getpid()})
    # 第三方程序在前、苹果系统项在后；同组内按占用率降序，让"挂着什么"一眼能扫到。
    out.sort(key=lambda x: (x['bundleId'].startswith('com.apple.'), -(x['cpuPercent'] + x['memoryPercent']), x['name']))
    return out


def _json_get(url, headers, timeout=8):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def _tokenhub_provider():
    # 密钥走 config.provider_api_key：调用时读 vault，改密钥不必重启守护
    key = config.provider_api_key('tokenhub')
    if not key:
        return {'id': 'tokenhub', 'name': 'TokenHub', 'ok': False, 'packages': [], 'message': '未配置 API Token'}
    try:
        packages = _json_get(config.TOKENHUB_API_BASE + '/api/me/packages', {'Authorization': 'Bearer ' + key, 'Accept': 'application/json'}, timeout=9).get('packages', [])
        return {'id': 'tokenhub', 'name': 'TokenHub', 'ok': True, 'packages': packages}
    except Exception:
        return {'id': 'tokenhub', 'name': 'TokenHub', 'ok': False, 'packages': [], 'message': 'TokenHub 读取超时或失败'}


def _deepseek_provider():
    key = config.provider_api_key('deepseek')
    if not key:
        return {'id': 'deepseek', 'name': 'DeepSeek', 'ok': False, 'message': '未配置 API Token'}
    try:
        d = _json_get('https://api.deepseek.com/user/balance', {'Authorization': 'Bearer ' + key, 'Accept': 'application/json'}, timeout=6)
        return {'id': 'deepseek', 'name': 'DeepSeek', 'ok': True, 'balance': d.get('balance_infos', []), 'available': d.get('is_available')}
    except Exception:
        return {'id': 'deepseek', 'name': 'DeepSeek', 'ok': False, 'message': '余额读取失败'}


# b.ai 余额单位是整数 Credits，官方口径 1 USD = 1,000,000 Credits（docs.b.ai/llmservice/pricing-and-usage）。
# b.ai 账单口径：本次实际支付 ¥75.10 购买 $10，平台按 1 USD 赠送 1.5M Credits。
# Credits 只用于反推剩余美元额度，再按本次真实人民币汇率折回人民币；不把 Credits 当人民币。
BAI_CREDITS_PER_USD = 1_500_000.0
BAI_PURCHASE_USD = 10.0
BAI_PURCHASE_RMB = 75.10
BAI_RMB_PER_USD = BAI_PURCHASE_RMB / BAI_PURCHASE_USD


def _num(value):
    """数值原样返回（0 算数值）；bool 不是额度，字符串不是额度。"""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _first_num(*values):
    for v in values:
        n = _num(v)
        if n is not None:
            return n
    return None


def _bai_provider():
    """b.ai：API Key 直读 GET /v1/balance，不需要网页账号密码。

    个人 Key 回 personal_balance；团队 Key 管理员看 team_balance，普通成员只有
    限额时才换算剩余额度（字段缺省不等于 0，按官方文档不猜）。
    """
    key = config.provider_api_key('bai')
    if not key:
        return {'id': 'bai', 'name': 'b.ai', 'ok': False, 'message': '未配置 API Token'}
    try:
        d = _json_get(config.BAI_API_BASE + '/v1/balance',
                      {'Authorization': 'Bearer ' + key, 'Accept': 'application/json'}, timeout=8)
    except Exception:
        return {'id': 'bai', 'name': 'b.ai', 'ok': False, 'message': '额度读取失败'}
    data = d.get('data') if isinstance(d.get('data'), dict) else None
    if not d.get('success') or data is None:
        return {'id': 'bai', 'name': 'b.ai', 'ok': False, 'message': str(d.get('message') or '额度读取失败')}
    kind = str(data.get('api_key_type') or '')
    team = data.get('team') if isinstance(data.get('team'), dict) else {}
    credits = _num(data.get('personal_balance'))
    if kind == 'team':
        if str(team.get('team_role')) == 'admin':
            credits = _num(team.get('team_balance'))
        elif str(team.get('quota_limit_type')) == 'limited':
            limit = _num(team.get('member_quota_limit'))
            used = _first_num(team.get('member_quota_used'), 0)
            credits = limit - used if limit is not None and used is not None else None
    if credits is None:
        return {'id': 'bai', 'name': 'b.ai', 'ok': False, 'apiKeyType': kind,
                'message': '接口未返回可读额度字段'}
    return {'id': 'bai', 'name': 'b.ai', 'ok': True, 'credits': int(credits),
            'usd': round(credits / BAI_CREDITS_PER_USD, 2),
            'apiKeyType': kind,
            'activeStatus': data.get('active_status'),
            'quotaResetAt': team.get('quota_reset_at'), 'message': ''}


# 元衡登录会话在内存复用（网页 session 有效期 30 天）；失败时重登一次，不落盘。
_META_SESSION = {'opener': None, 'uid': '', 'at': 0.0}


def _meta_self(opener, uid, base):
    user_req = urllib.request.Request(base + '/api/user/self', headers={'New-Api-User': uid, 'Accept': 'application/json'})
    user = json.loads(opener.open(user_req, timeout=6).read().decode('utf-8'))
    return bool(user.get('success')), (user.get('data') or {}), user.get('message', '')


def _meta_login(meta):
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    login = urllib.request.Request(meta['base'] + '/api/user/login', data=json.dumps({'username': meta['username'], 'password': meta['password']}).encode('utf-8'), headers={'Content-Type': 'application/json'})
    login_data = json.loads(opener.open(login, timeout=6).read().decode('utf-8'))
    uid = str((login_data.get('data') or {}).get('id', ''))
    return opener, uid


def _meta_call(opener, uid, base, path, method='GET'):
    """元衡控制台带会话调用：网页 cookie 会话 + New-Api-User 头。"""
    req = urllib.request.Request(base + path, method=method,
                                 data=b'{}' if method == 'POST' else None,
                                 headers={'New-Api-User': uid, 'Accept': 'application/json',
                                          'Content-Type': 'application/json'})
    with opener.open(req, timeout=8) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _meta_ensure(meta):
    """拿（复用或新登的）会话：返回 (opener, uid, 错误消息或 None)。额度与签到共用。"""
    session = _META_SESSION
    if session['opener'] is not None and time.time() - session['at'] < 86400:
        return session['opener'], session['uid'], None
    try:
        opener, uid = _meta_login(meta)
    except Exception:
        return None, '', '登录失败'
    if not uid:
        return None, '', '登录失败'
    session.update({'opener': opener, 'uid': uid, 'at': time.time()})
    return opener, uid, None


def meta_checkin_status(opener, uid, base):
    """GET /api/user/checkin 只读签到状态（enabled/stats.checked_in_today…）；拿不准回 None。

    站点管理员把签到关掉时（2026-09-16 实测 /api/status 的 checkin_enabled=false），
    接口回 success:false + "签到功能未启用"。这是**确定事实**，不是请求失败：
    认成"已关闭"回 enabled:false，页面才显示"签到已关闭"而不是整枚胶囊消失。
    真失败（异常、其它 success:false）仍回 None——未知不冒充关闭。"""
    try:
        d = _meta_call(opener, uid, base, '/api/user/checkin')
    except Exception:
        return None
    if d.get('success'):
        return d.get('data') or {}
    message = str(d.get('message') or '')
    if '未启用' in message:
        return {'enabled': False, 'disabled': True, 'message': message}
    return None


def meta_checkin():
    """元衡每日签到（手动按钮与自动循环同一入口）：POST /api/user/checkin。

    站点接口与 88FRP 面板同款脾气：重复签到回 success:false + "今日已签到"，
    按已签成功处理，不当错误（照 frp88.tunnel_checkin 口径）。"""
    meta = config.meta_console()
    if not meta['password']:
        return {'ok': False, 'configured': False, 'signed': False, 'message': '未配置网页登录密码'}
    opener, uid, err = _meta_ensure(meta)
    if err:
        return {'ok': False, 'configured': True, 'signed': False, 'message': err}
    try:
        d = _meta_call(opener, uid, meta['base'], '/api/user/checkin', 'POST')
    except Exception:
        # 会话可能已在远端失效：丢会话重登一次再试
        _META_SESSION.update({'opener': None, 'uid': '', 'at': 0.0})
        opener, uid, err = _meta_ensure(meta)
        if err:
            return {'ok': False, 'configured': True, 'signed': False, 'message': '登录失败'}
        try:
            d = _meta_call(opener, uid, meta['base'], '/api/user/checkin', 'POST')
        except Exception:
            return {'ok': False, 'configured': True, 'signed': False, 'message': '签到请求失败'}
    message = str(d.get('message') or '')
    signed = d.get('success') is True or '已签到' in message
    # 站点把签到关了（"签到功能未启用"）：不是失败，是关闭，回给页面同一个口径。
    disabled = '未启用' in message
    awarded = (d.get('data') or {}).get('quota_awarded')
    if d.get('success') is True:
        # 签到真的加了点：额度缓存作废并后台重取，页面刷新即见新余额
        _invalidate_quota()
    return {'ok': True, 'configured': True, 'signed': signed, 'disabled': disabled,
            'message': message or '签到完成', 'quotaAwarded': awarded}


def meta_checkin_loop():
    """元衡每日自动签到（与 88FRP 隧道同款纪律）：0 点后未签即补，守护重启当天也能补上。"""
    logger = log.get_logger()
    while not runtime.STOPPING:
        try:
            meta = config.meta_console()
            if not meta['password']:
                time.sleep(3600)
                continue
            opener, uid, err = _meta_ensure(meta)
            if err:
                time.sleep(600)
                continue
            st = meta_checkin_status(opener, uid, meta['base'])
            if st is None:
                time.sleep(600)
                continue
            stats = st.get('stats') or {}
            if st.get('enabled') is False:
                # 站点侧关了签到：留一行日志不静默（排查时看得出循环还活着），睡到明天再看。
                logger.info(f"元衡签到已关闭（站点侧）：{st.get('message') or '未启用'}，明天再看")
                time.sleep(util.seconds_until_midnight() + 90)
                continue
            if stats.get('checked_in_today'):
                time.sleep(util.seconds_until_midnight() + 90)
                continue
            result = meta_checkin()
            logger.info(f"元衡自动签到：{result.get('message')}")
            if not result.get('signed'):
                time.sleep(600)
        except Exception as exc:
            logger.error(f"元衡自动签到异常：{exc}")
            time.sleep(600)


def _meta_provider():
    # 元衡是网页登录体系：会话只在内存复用，读取账户自身接口，不保存密码。
    meta = config.meta_console()
    if not meta['password']:
        return {'id': 'meta', 'name': '元衡', 'ok': False, 'message': '未配置网页登录密码'}
    err, message = '', ''
    try:
        opener, uid, err = _meta_ensure(meta)
        if not err:
            try:
                ok, account, message = _meta_self(opener, uid, meta['base'])
            except Exception:
                ok, account = False, {}
            if not ok:
                # 服务端回 success:false 或会话请求炸了（远端已失效）：丢会话重登一次再取
                # （2026-09-14 审计：旧逻辑把失败直接透给页面且不重登）。
                _META_SESSION.update({'opener': None, 'uid': '', 'at': 0.0})
                opener, uid, err = _meta_ensure(meta)
                if not err:
                    ok, account, message = _meta_self(opener, uid, meta['base'])
            if ok:
                # 实际人民币额度 = 原始点数 / 2,500,000（按用户口径：控制台换算再除以 5）。
                quota = account.get('quota')
                usd = round(quota / 2500000.0, 2) if isinstance(quota, (int, float)) else None
                out = {'id': 'meta', 'name': '元衡', 'ok': True, 'quota': quota, 'cny': usd,
                       'requestCount': account.get('request_count'), 'email': account.get('email'),
                       'message': message or ''}
                # 签到状态顺带透出：余额卡右上角按钮的"未签到/已签到/签到已关闭"由此渲染。
                st = meta_checkin_status(opener, uid, meta['base'])
                if st is not None:
                    stats = st.get('stats') or {}
                    out['checkin'] = {'enabled': bool(st.get('enabled')),
                                      'disabled': bool(st.get('disabled')),
                                      'checkedInToday': bool(stats.get('checked_in_today')),
                                      'message': str(st.get('message') or '')}
                return out
        return {'id': 'meta', 'name': '元衡', 'ok': False, 'message': err or message or '登录或额度读取失败'}
    except Exception:
        return {'id': 'meta', 'name': '元衡', 'ok': False, 'message': '登录或额度读取失败'}


# 额度读取有缓存：四家并行最坏 ~9 秒，缓存 60 秒内刷新直接秒回；过期后用旧数据立即返回、后台补新。
_QUOTA_CACHE = {'data': None, 'at': 0.0, 'ttl': 60.0}
_QUOTA_LOCK = threading.Lock()
_QUOTA_TTL = 60.0
_QUOTA_FAIL_TTL = 15.0  # 全失败是外网抖动居多：只锁 15 秒，红"不可用"不许挂一分钟
_QUOTA_REFRESHING = threading.Event()


def _fetch_provider_quotas():
    out = {'ok': True, 'updatedAt': util.now_iso_utc(), 'providers': []}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(fn) for fn in (_tokenhub_provider, _deepseek_provider, _meta_provider, _bai_provider)]
        for future in futures:
            out['providers'].append(future.result())
    return out


def _store_quota_cache(data):
    ok_count = sum(1 for p in data.get('providers', []) if p.get('ok'))
    ttl = _QUOTA_TTL if ok_count else _QUOTA_FAIL_TTL
    with _QUOTA_LOCK:
        _QUOTA_CACHE['data'], _QUOTA_CACHE['at'], _QUOTA_CACHE['ttl'] = data, time.time(), ttl


def _invalidate_quota():
    # 签到加了点之后调用：作废缓存并后台立刻重取，页面下一帧就是新余额。
    with _QUOTA_LOCK:
        _QUOTA_CACHE['data'], _QUOTA_CACHE['at'] = None, 0.0
    threading.Thread(target=_refresh_quota_cache, daemon=True).start()


def _refresh_quota_cache():
    # 去重标志的读+写在同一把锁里做，否则两个后台线程能同时通过 is_set 检查、重复打四家外网接口。
    with _QUOTA_LOCK:
        if _QUOTA_REFRESHING.is_set():
            return
        _QUOTA_REFRESHING.set()
    try:
        data = _fetch_provider_quotas()
    except Exception:
        _QUOTA_REFRESHING.clear()
        return
    _QUOTA_REFRESHING.clear()
    _store_quota_cache(data)


def _quota_prefetch_loop():
    # 守护启动即预热，之后每 5 分钟后台刷新一次；页面刷新永远秒回。
    while True:
        _refresh_quota_cache()
        time.sleep(300)


def start_quota_prefetch():
    threading.Thread(target=_quota_prefetch_loop, daemon=True).start()


def provider_quotas():
    with _QUOTA_LOCK:
        cached, at, ttl = _QUOTA_CACHE['data'], _QUOTA_CACHE['at'], _QUOTA_CACHE['ttl']
        fresh_enough = cached is not None and time.time() - at < ttl
    if cached is not None and not fresh_enough:
        # 过期也立即返回旧数据，同时后台补新，绝不让页面等外网接口。
        threading.Thread(target=_refresh_quota_cache, daemon=True).start()
        return cached
    if cached is not None:
        return cached
    _store_quota_cache(_fetch_provider_quotas())
    with _QUOTA_LOCK:
        return _QUOTA_CACHE['data']


def mac_metrics():
    """Mac 首页监控指标：只读取公开系统数据，无法确认口径时返回空值。"""
    out = {'cpuPercent': None, 'temperatureC': None, 'memoryPercent': None, 'batteryPercent': None}
    try:
        p = util.run_cmd(['/usr/bin/top', '-l', '1', '-n', '0'], timeout=3)
        m = re.search(r'CPU usage:\s*([0-9.]+)% user,\s*([0-9.]+)% sys', p.stdout)
        if m: out['cpuPercent'] = round(float(m.group(1)) + float(m.group(2)), 1)
    except Exception: pass
    try:
        p = util.run_cmd(['/usr/bin/pmset', '-g', 'batt'], timeout=3)
        m = re.search(r'(\d+)%', p.stdout)
        if m: out['batteryPercent'] = int(m.group(1))
    except Exception: pass
    try:
        # AppleSmartBattery 的温度单位是 0.1°C；只接受合理范围，避免把原始值误当摄氏度。
        p = util.run_cmd(['/usr/sbin/ioreg', '-r', '-c', 'AppleSmartBattery'], timeout=3)
        m = re.search(r'"AverageTemperature"\s*=\s*([0-9]+)', p.stdout)
        if m:
            temp = float(m.group(1)) / 10.0
            if -20.0 <= temp <= 100.0:
                out['temperatureC'] = round(temp, 1)
    except Exception: pass
    try:
        # vm_stat 的页数 × page size / hw.memsize，得到当前内存占用率。
        vm = util.run_cmd(['/usr/bin/vm_stat'], timeout=3)
        total = util.run_cmd(['/usr/sbin/sysctl', '-n', 'hw.memsize'], timeout=3)
        page = re.search(r'page size of (\d+) bytes', vm.stdout)
        pages = dict(re.findall(r'^([^:]+):\s+(\d+)\.', vm.stdout, re.MULTILINE))
        total_bytes = int(total.stdout.strip())
        used_pages = sum(int(pages.get(name, 0)) for name in ('Pages active', 'Pages wired down', 'Pages occupied by compressor'))
        if page and total_bytes > 0:
            out['memoryPercent'] = round(used_pages * int(page.group(1)) / total_bytes * 100, 1)
    except Exception: pass
    return out


def devices(android_id=''):
    """守护 App 首页设备卡数据：两台已知设备与 Mac 的型号 / 身份令牌 / 繁忙态 / 本机标记。
    self 由请求头（X-Android-ID）与 config.DEVICE_TOKENS 比对得出——App 端不自行猜测本机；
    busy 实时读工具面繁忙清单（键=物理序列号），清单读不了时按全部空闲展示（展示面降级，
    不影响构建安装入口的 fail-closed 守卫）。"""
    try:
        from . import tools as toolplane  # 局部导入防环：tools 反向依赖本模块族
        busy = {str(e.get('deviceSerial', '')).strip().lower()
                for e in toolplane.busy_devices()['busy']}
        aliases = {k: str(v) for k, v in toolplane.DEVICE_ALIASES.items()}
    except Exception:
        busy, aliases = set(), {}
    token = (android_id or '').strip().lower()
    out = []
    for key in ('tablet', 'phone'):
        serial = aliases.get(key, '')
        discovered = False
        transport = ''
        try:
            transports = toolplane.connected_devices(key)
            if transports:
                transport = transports[0]
                serial = toolplane._physical_serial(transport)
                discovered = True
        except Exception:
            pass
        if discovered:
            connection = 'wireless' if transport.startswith('adb-') or '_adb-tls-connect' in transport else 'usb'
            status_text = '已连接·无线调试' if connection == 'wireless' else '已连接·USB'
            hint = ''
        else:
            connection = 'not-found'
            status_text = '未发现设备'
            hint = '请打开无线调试，或用 USB 连接并授权此电脑'
        out.append({
            'key': key, 'name': config.DEVICE_MODELS.get(key, key),
            'deviceId': config.DEVICE_TOKENS.get(key, ''),
            'serial': serial, 'discovered': discovered, 'connection': connection,
            'statusText': status_text, 'hint': hint,
            'busy': serial.strip().lower() in busy,
            'self': bool(token) and config.DEVICE_TOKENS.get(key, '').lower() == token,
        })
    out.append({'key': 'mac', 'name': '我的 Mac', 'deviceId': 'mac', 'serial': '',
                'busy': False, 'self': False, 'metrics': mac_metrics()})
    return out


def snapshot(android_id=''):
    discovered, _temporary = discover_listeners()
    discovered_by_port = {item.get('port'): item for item in discovered.values()}
    # 固定服务槽位的状态必须以真实监听端口/健康探针为准，而不是只看本守护进程是否持有 Popen。
    services = {}
    # 第一遍先算进程/监听这些本地零耗时状态，把需要发网络请求的健康探测收集起来，
    # 再一次性并发执行——串行时挂掉的端点每个要吃满 1.5s 超时，/status 会被拖到数秒。
    probes = []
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
            probes.append((service_id, None))  # 稍后复用 practice 结果
        elif meta.get('listener_only'):
            is_healthy = process_running  # 只看进程存活，不发网络请求
        else:
            is_healthy = False  # 占位：真实结论由下方并发探测写回
            if meta.get('health_reachable'):
                probes.append((service_id, lambda u=endpoint: health.reachable(u)))
            else:
                probes.append((service_id, lambda u=endpoint: health.healthy(u)))
        running = process_running or is_listening or is_healthy
        services[service_id] = {
            'id': service_id, 'name': meta['name'], 'port': port,
            'pid': proc.pid if proc and (proc.poll() is None) else (discovered_item.get('pid') if discovered_item else None), 'process': meta['process'],
            'healthy': is_healthy,
            'running': running, 'discovered': is_listening,
            'category': '项目服务', 'lifecycle': '常驻',
        }
    # 第二遍：并发跑所有网络探测，把结果写回（探测内部带 15s 缓存，热路径零开销）。
    probed = health.probe_all([(sid, fn) for sid, fn in probes if fn is not None])
    for service_id, value in probed.items():
        meta = config.FIXED_SERVICES[service_id]
        services[service_id]['healthy'] = value
        if not meta.get('listener_only'):
            services[service_id]['running'] = services[service_id]['running'] or value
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
        'autoRelaunch': runtime.AUTO_RELAUNCH,
        'devices': devices(android_id),
        'macProcesses': mac_processes(),
        'androidId': android_id or '',
        'temporary_services': _temporary,
    }
