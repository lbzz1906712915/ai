"""状态快照与服务发现。"""
import os
import pathlib
import time
import re
import json
import threading
import urllib.request
import urllib.error
import http.cookiejar
import socket

from . import config, health, log, quota_relay, runtime, util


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


# 元衡登录会话在内存复用（网页 session 有效期 30 天）；失败时重登一次，不落盘。
_META_SESSION = {'opener': None, 'uid': '', 'at': 0.0}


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
    # 签到成功不需要在这里作废什么：额度由 App 直连供应商读取，按钮点完它自己会再取一次。
    return {'ok': True, 'configured': True, 'signed': signed, 'disabled': disabled,
            'message': message or '签到完成', 'quotaAwarded': awarded}


def meta_checked_in_today():
    """今天是否已经没有可签的班（已签或站点侧关闭签到）；查不清按"没签"处理。

    元衡没有本地签到状态文件，只能问站点，所以这个判定要联网——只给调度线程用，
    定时任务列表接口不碰它（App 列表必须秒开）。站点关签到按"已交差"处理：
    那是确定事实，不该让排班反复重试。
    """
    meta = config.meta_console()
    if not meta['password']:
        return False
    opener, uid, err = _meta_ensure(meta)
    if err:
        return False
    st = meta_checkin_status(opener, uid, meta['base'])
    if not st:
        return False
    if st.get('enabled') is False:
        return True
    return bool((st.get('stats') or {}).get('checked_in_today'))

# 每日自动签到的排班（未签即补、失败 10 分钟重试）统一在 schedule.py；
# 本模块只提供 meta_checkin / meta_checked_in_today 两个动作与判定。


# 额度不再由守护代跑：守护只做密钥仓库，App 首次进额度页取一次凭证，
# 之后四家供应商接口由手机自己直连，既无 5 分钟预取也无缓存（见 DSHServiceManager QuotaDirect.kt）。
def _tcp_open(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except OSError:
        return False


def quota_proxy():
    """额度页要借道代理的那几家用的出口，按局域网地址下发给 App。

    优先给守护自己的定向转发口（quota_relay：只放行 api.b.ai:443），它随守护常驻，
    不赌 Clash Verge 那个会被它自己写回 false 的局域网开关；转发口探不到才退回 Clash 的局域网端口。
    守护从前能读 b.ai 是靠 Python 继承 macOS 系统代理，手机没这层代理，只能被显式指过来。
    open=false 就是两条路都没通。App 拿到 false 仍会先试一次直连——手机上自己挂着代理就能通——
    两条路都不通才标「未代理」，所以这里只报可达性，不替它判成败。
    """
    host = lan_address()
    if not host:
        return {'host': '', 'port': config.QUOTA_PROXY_PORT, 'open': False, 'via': ''}
    if _tcp_open(host, config.QUOTA_RELAY_PORT):
        return {'host': host, 'port': config.QUOTA_RELAY_PORT, 'open': True, 'via': 'relay'}
    return {'host': host, 'port': config.QUOTA_PROXY_PORT,
            'open': _tcp_open(host, config.QUOTA_PROXY_PORT), 'via': 'clash'}


def provider_credentials():
    """额度页所需的四家凭证与口径常量，一次下发给允许清单内的设备。

    元衡是网页登录体系（cookie 会话），签到仍由守护每天代跑；这里连账号一起给出，
    App 才能自己登进去读余额。回包与 /api/v1/* 同源：回环免校验，局域网与公网必须带清单内 X-Android-ID。

    个别家（b.ai）手机直连不到，另挂 proxy{host,port,open}：open=false 表示这台 Mac 的代理没对局域网开放，
    App 那一行会显示「未代理」而不是「不可用」——代理没开不是供应商坏了，不许混为一谈。
    """
    meta = config.meta_console()
    proxy = quota_proxy()
    providers = {}
    for pid, base in (('tokenhub', config.TOKENHUB_API_BASE), ('deepseek', 'https://api.deepseek.com'),
                      ('bai', config.BAI_API_BASE)):
        key = config.provider_api_key(pid)
        providers[pid] = {'base': base, 'apiKey': key or '', 'configured': bool(key)}
        if pid in config.QUOTA_PROXY_PROVIDERS:
            # 只有实测手机直连不到的家才挂代理；其余家不给，避免 App 把内网可达的也绕一圈
            providers[pid]['proxy'] = proxy
    providers['meta'] = {'base': meta['base'], 'username': meta['username'],
                         'password': meta['password'], 'configured': bool(meta['password'])}
    return {'ok': True, 'updatedAt': util.now_iso_utc(), 'providers': providers,
            'units': {'baiCreditsPerUsd': 1500000.0, 'baiRmbPerUsd': 75.10 / 10.0,
                      'metaQuotaPerCny': 2500000.0}}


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


def devices(android_id='', android=None):
    """守护 App 首页设备卡数据：两台已知设备与 Mac 的型号 / 身份令牌 / 繁忙态 / 本机标记。
    self 由请求头（X-Android-ID）与 config.DEVICE_TOKENS 比对得出——App 端不自行猜测本机；
    busy / discovered / debuggable 一律复用 tools.debug_targets（设备卡开关 + 实时发现）这一套判定，
    展示面与"设备侧调试该用哪台"不再各算一遍；清单读不了时只降级展示，不放行调试。
    android 传入已算好的设备卡时直接复用，避免 /status 对同一批设备探测两遍。"""
    try:
        from . import tools as toolplane  # 局部导入防环：tools 反向依赖本模块族
        cards = toolplane.debug_targets()['devices'] if android is None else android
    except Exception:
        cards = []
    if not cards:  # 判定整体不可用时的展示兜底：卡片照出，一律标未发现、不繁忙
        cards = [{'key': k, 'serial': '', 'transport': '', 'discovered': False,
                  'busy': False, 'debuggable': False} for k in ('tablet', 'phone')]
    token = (android_id or '').strip().lower()
    out = []
    for card in cards:
        key = card['key']
        transport = card.get('transport', '')
        discovered = bool(card.get('discovered'))
        if discovered:
            # ADB 直接 IP:port（无线调试）与 mDNS adb-* 都是无线；仅 USB 传输名才显示 USB。
            connection = 'wireless' if (transport.startswith('adb-') or '_adb-tls-connect' in transport
                                        or re.fullmatch(r'(?:[0-9]{1,3}\.){3}[0-9]{1,3}:\d+', transport)) else 'usb'
            status_text = '已连接·无线调试' if connection == 'wireless' else '已连接·USB'
            hint = ''
        else:
            connection = 'not-found'
            status_text = '未发现设备'
            hint = '请打开无线调试，或用 USB 连接并授权此电脑'
        out.append({
            'key': key, 'name': config.DEVICE_MODELS.get(key, key),
            'deviceId': config.DEVICE_TOKENS.get(key, ''),
            'serial': card.get('serial', ''), 'discovered': discovered, 'connection': connection,
            'statusText': status_text, 'hint': hint,
            'busy': bool(card.get('busy')),
            'debuggable': bool(card.get('debuggable')),
            'self': bool(token) and config.DEVICE_TOKENS.get(key, '').lower() == token,
        })
    out.append({'key': 'mac', 'name': '我的 Mac', 'deviceId': 'mac', 'serial': '',
                'busy': False, 'self': False, 'metrics': mac_metrics()})
    return out


def snapshot(android_id=''):
    # 设备判定只算一次：devices[] 与顶层 debugTarget 共用（同一批 getprop 缓存，不额外付探测代价）。
    try:
        from . import tools as toolplane
        device_judgment = toolplane.debug_targets()
    except Exception:
        device_judgment = {'devices': [], 'debugTarget': {
            'usable': False, 'key': '', 'name': '', 'serial': '', 'transport': '',
            'reason': '设备判定不可用（工具面异常），先看守护日志'}}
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
        'devices': devices(android_id, device_judgment['devices']),
        'debugTarget': device_judgment['debugTarget'],
        'macProcesses': mac_processes(),
        'androidId': android_id or '',
        'temporary_services': _temporary,
    }
