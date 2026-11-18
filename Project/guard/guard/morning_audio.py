"""时政早听：局域网（DLNA）推小爱音箱播放晨读音频。

链路：本机局域网 IP 起一次性 HTTP 服务 → SSDP 发现音箱 AVTransport 控制地址 →
SOAP SetAVTransportURI + Play → 推送完即结束任务。音箱走 Wi-Fi 自己拉流、不靠轮询判播完；
播完约两个分钟后（时长来自 afinfo，后台线程不占任务）补发一次"退出投播"
（Stop 只是暂停，还得用空 URI 把挂着的当前项顶掉），不然音箱停在暂停态闪灯、
文件一直挂在"正在播放"上。
补 Stop 的时刻会持久化到 state/morning-stop.json：守护进程被重启（开发、崩溃、launchd
拉起）会带走后台线程，音箱就挂在暂停态一整天——启动时按这份记录把没发出去的 Stop 补上。
本地服务在文件被拉完后由后台线程关掉。
推不动时如实回退 Mac 扬声器，保证"到点有声音"这个底线，同时在结果里标出走的是哪条路。
"""
import http.server
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.request
from xml.etree import ElementTree

from . import config, log, runtime

SSDP_MX = 3
DISCOVER_WAIT_S = 4.0
SERVE_TIMEOUT_S = 1800.0   # 后台等音箱拉完音频流的上限，拉完就关本地服务
STOP_LAG_S = 120.0         # 播完后补发 Stop 的额外余量：盖过音箱开拉流和缓冲的延迟
STOP_RETRY_S = 60.0        # 补 Stop 时音箱不在网上，隔这么久再试一次
STOP_MAX_LATE_S = 3600.0   # 补 Stop 只认过期一小时内的记录：再晚音箱可能已被用户拿来放别的
STOP_PENDING_FILE = config.STATE_DIR / 'morning-stop.json'


def _write_pending(due_at, audio):
    """落盘"到点要给音箱补 Stop"：守护重启后靠它把没发出去的 Stop 补上。"""
    try:
        STOP_PENDING_FILE.write_text(
            json.dumps({'dueAt': due_at, 'audio': audio}, ensure_ascii=False),
            encoding='utf-8')
    except OSError as exc:
        log.get_logger().warning(f'早听：补 Stop 记录写不进 {STOP_PENDING_FILE.name}：{exc}')


def _read_pending():
    """读回补 Stop 记录，返回 (到点时间戳, 音频路径)；没有或读坏返回 (0.0, '')。"""
    try:
        doc = json.loads(STOP_PENDING_FILE.read_text(encoding='utf-8'))
        return float(doc.get('dueAt') or 0), str(doc.get('audio') or '')
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0, ''


def _clear_pending():
    try:
        STOP_PENDING_FILE.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.get_logger().warning(f'早听：补 Stop 记录删不掉：{exc}')


def stop_playback():
    """停止播放：让音箱退出投播（局域网能发现它的话，Stop + 空 URI 顶掉当前项 + 再 Stop），
    并杀本机 afplay 回退进程。幂等：没在播也回 ok，结果里如实说动了哪几处。"""
    logger = log.get_logger()
    parts = []
    killed, _ = _run(['/usr/bin/pkill', '-f', '/usr/bin/afplay'], 5)
    if killed:
        parts.append('已终止本机播放进程')
    control = ''
    probe_failed = False
    if _lan_ip():
        try:
            control = discover_speaker(logger)
        except OSError as exc:
            # launchd 会话里偶发 EHOSTUNREACH/ENETDOWN（局域网权限或 Wi-Fi 刚切）：
            # 停止是幂等接口，探测失败也照旧回 ok，把原因写进 result
            logger.warning(f'早听：局域网探测失败：{exc}')
            parts.append(f'局域网探测失败：{exc}')
            probe_failed = True
    if control:
        try:
            evicted = evict_session(control, logger)
        except OSError as exc:
            logger.warning(f'早听：退出投播失败：{exc}')
            evicted = False
        if evicted:
            parts.append('已通知音箱退出投播')
            # 送达才销掉后台补 Stop 的记录；没送达就留着，
            # 守护下次启动或到点线程仍会补，人按了停止不该让它更糟
            _clear_pending()
        else:
            parts.append('音箱退出投播失败（细节见守护日志）')
    elif not probe_failed:
        parts.append('局域网未发现音箱')
    return {'ok': True, 'result': '；'.join(parts)}


def _run(cmd, timeout_s):
    """跑一条命令，超时杀进程；返回 (ok, 摘要)。"""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors='replace',
                           timeout=timeout_s, stdin=subprocess.DEVNULL)
        return p.returncode == 0, (p.stdout or p.stderr).strip()
    except subprocess.TimeoutExpired:
        return False, f'超时（{timeout_s}s）：{cmd[0]} 无响应'
    except OSError as exc:
        return False, str(exc)


def _lan_ip():
    """取本机局域网 IPv4；en0（Wi-Fi）优先，en1 兜底。"""
    for iface in ('en0', 'en1'):
        ok, ip = _run(['/usr/sbin/ipconfig', 'getifaddr', iface], 3)
        if ok and ip:
            return ip.strip()
    return ''


def parse_search_response(data):
    """从 SSDP 响应里取 LOCATION；没有返回 ''。"""
    for line in data.decode('utf-8', 'replace').splitlines():
        if line.lower().startswith('location:'):
            return line.split(':', 1)[1].strip()
    return ''


def discover_speaker(logger):
    """SSDP 搜 MediaRenderer，返回音箱的 AVTransport 控制 URL；找不到返回 ''。

    优先认配置的 UDN（我们那台小爱）；它不在线时接受任意一台名字含"小爱"的
    渲染设备，避免换网/重配后静默失效。
    """
    want_udn = getattr(config, 'MORNING_AUDIO_DLNA_UDN', '')
    msg = (
        'M-SEARCH * HTTP/1.1\r\n'
        'HOST: 239.255.255.250:1900\r\n'
        'MAN: "ssdp:discover"\r\n'
        f'MX: {SSDP_MX}\r\n'
        'ST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n'
    ).encode()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(1.0)
    locations = set()
    try:
        sock.sendto(msg, ('239.255.255.250', 1900))
        deadline = time.time() + DISCOVER_WAIT_S
        while time.time() < deadline:
            try:
                data, _ = sock.recvfrom(4096)
            except socket.timeout:
                continue
            loc = parse_search_response(data)
            if loc:
                locations.add(loc)
    finally:
        sock.close()
    if not locations:
        logger.warning('早听：SSDP 没有发现任何 MediaRenderer')
        return ''
    for loc in locations:
        control = _control_url_from_descriptor(loc, want_udn, logger)
        if control:
            return control
    return ''


def _control_url_from_descriptor(location, want_udn, logger):
    """抓设备描述 XML：UDN 匹配或名字含"小爱"即返回其 AVTransport controlURL。"""
    try:
        with urllib.request.urlopen(location, timeout=5) as resp:
            root = ElementTree.fromstring(resp.read())
    except Exception as exc:
        logger.warning(f'早听：设备描述抓取失败 {location[:60]}：{exc}')
        return ''
    ns = {'d': 'urn:schemas-upnp-org:device-1-0'}
    udn = (root.findtext('.//d:UDN', default='', namespaces=ns) or '').strip()
    name = (root.findtext('.//d:friendlyName', default='', namespaces=ns) or '').strip()
    matched = bool(want_udn and want_udn in udn) or ('小爱' in name)
    if not matched:
        return ''
    for svc in root.findall('.//d:service', ns):
        if 'AVTransport' in (svc.findtext('d:serviceType', default='', namespaces=ns) or ''):
            control_path = svc.findtext('d:controlURL', default='', namespaces=ns) or ''
            base = location.split('//', 1)[1].split('/', 1)[0]  # host:port
            path = control_path if control_path.startswith('/') else '/' + control_path
            return f'http://{base}{path}'
    return ''


def soap_call(control_url, action, inner_xml):
    """向 AVTransport 发一条 SOAP 动作；返回 (ok, 说明)。"""
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"'
        ' s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        f'<s:Body>{inner_xml}</s:Body></s:Envelope>'
    ).encode('utf-8')
    req = urllib.request.Request(control_url, data=body, method='POST', headers={
        'Content-Type': 'text/xml; charset="utf-8"',
        'SOAPAction': f'"urn:schemas-upnp-org:service:AVTransport:1#{action}"',
    })
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return True, resp.read().decode('utf-8', 'replace')
    except Exception as exc:
        return False, str(exc)


def _audio_duration(path):
    """用 macOS 自带 afinfo 读音频时长（秒）；拿不到返回 0.0（不猜、不编）。"""
    ok, out = _run(['/usr/bin/afinfo', str(path)], 10)
    if not ok:
        return 0.0
    m = re.search(r'estimated duration\D*([0-9.]+)\s*sec', out, re.IGNORECASE)
    return float(m.group(1)) if m else 0.0


_STOP_XML = ('<u:Stop xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
             '<InstanceID>0</InstanceID></u:Stop>')
# 空 URI 顶掉当前项：小米 S12 的 Stop 只把传输停在暂停态，推过去的那个地址会一直挂在
# "正在播放"上、灯也一直闪（2026-11-08 用户反馈），所以要补一发把当前项换掉再收尾停一次。
_CLEAR_URI_XML = ('<u:SetAVTransportURI xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
                  '<InstanceID>0</InstanceID><CurrentURI></CurrentURI>'
                  '<CurrentURIMetaData></CurrentURIMetaData></u:SetAVTransportURI>')


def evict_session(control, logger):
    """真正退出投播：Stop → 空 URI 顶掉当前项 → 再 Stop 收尾。
    只发 Stop 等于暂停，音频还挂在音箱上。口径说明：实测这台音箱对每个动作都回 200
    （连它并不实现的查询动作也算送达），所以"成功"只能记成"三发都送达"，
    到底有没有真退出得以音箱为准。"""
    ok_all = True
    for action, xml in (('Stop', _STOP_XML), ('SetAVTransportURI', _CLEAR_URI_XML),
                        ('Stop', _STOP_XML)):
        ok, note = soap_call(control, action, xml)
        if not ok:
            ok_all = False
            logger.warning(f'早听：退出投播的 {action} 没送达：{note[:120]}')
    return ok_all


def _send_stop(logger):
    """发现音箱并让它退出投播；True=已送达（可销记录），False=这次没送到，可再试。"""
    control = discover_speaker(logger)
    if not control:
        logger.warning('早听：补 Stop 前局域网没发现音箱')
        return False
    if evict_session(control, logger):
        logger.info('早听：已通知音箱退出投播（停传输 + 顶掉挂着的当前项）')
        return True
    return False


_latest_stop_due = [0.0]   # 最近一次安排好的补 Stop 时刻：更早的那条线程到点要让位，别掐掉后一次播放


def _stop_later(delay_s, logger, retry_wait_s=None, window_s=None):
    """延时补发 DLNA Stop（后台 daemon 线程，不占任务锁）：音箱播完不报终态是老毛病，
    靠轮询会挂到超时（实测 908 秒）；现在按时长+固定余量在播完后清掉残留的暂停态。
    到点这一发不能假定一定成功：音箱可能刚好掉线、SSDP 也可能抛异常，所以在
    window_s 时间窗内每 retry_wait_s 秒重试；线程任何异常都不能把守护日志搅乱。"""
    due = time.time() + max(0.0, delay_s)
    time.sleep(max(0.0, delay_s))
    if due < _latest_stop_due[0] - 0.5:
        logger.info('早听：后面又排了一次播放，这次补 Stop 让位')
        return
    wait = STOP_RETRY_S if retry_wait_s is None else retry_wait_s
    window = STOP_MAX_LATE_S if window_s is None else window_s
    deadline = time.time() + window
    while not runtime.STOPPING:
        try:
            if _send_stop(logger):
                _clear_pending()
                return
        except Exception as exc:  # noqa: BLE001 — 补 Stop 失败不该带走线程，留着记录下次启动再补
            logger.warning(f'早听：补 Stop 异常：{str(exc)[:120]}')
        if time.time() >= deadline:
            break
        time.sleep(min(wait, max(1.0, deadline - time.time())))
    logger.warning('早听：补 Stop 时间窗内没送达，音箱可能仍停在暂停态')


def resume_pending_stop(logger=None):
    """守护启动时补齐上一次没发出去的补 Stop（见模块注释）。返回是否有活要干。"""
    logger = logger or log.get_logger()
    due_at, _audio = _read_pending()
    if not due_at:
        return False
    late = time.time() - due_at
    if late > STOP_MAX_LATE_S:
        logger.info('早听：上次的补 Stop 记录已过期一小时以上，不再补发（音箱可能已在放别的）')
        _clear_pending()
        return False
    note = '还剩 %.0f 秒' % -late if late < 0 else '已过期 %.0f 秒' % late
    logger.info(f'早听：发现未完成的补 Stop（{note}），继续跟进')
    _latest_stop_due[0] = max(due_at, time.time())
    threading.Thread(
        target=_stop_later,
        args=(max(0.0, late * -1.0), logger),
        kwargs={'window_s': max(30.0, STOP_MAX_LATE_S - max(0.0, late))},
        daemon=True, name='guard-morning-stop').start()
    return True


class _SingleFileHandler(http.server.BaseHTTPRequestHandler):
    """只回一个固定文件，GET 任何路径都给它；音箱拉流就够用了。
    served 事件在整份文件写给音箱之后置位，用来判断料已经送到、可以关服务。"""
    file_path = ''
    served = threading.Event()

    def do_GET(self):
        try:
            with open(self.file_path, 'rb') as f:
                data = f.read()
        except OSError:
            self.send_error(404)
            return
        ctype = 'audio/mpeg' if self.file_path.endswith(('.mp3', '.m4a')) else 'audio/wav'
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Accept-Ranges', 'bytes')
        self.end_headers()
        try:
            self.wfile.write(data)
            self.served.set()
        except Exception:
            pass

    def log_message(self, *args):
        pass


def _push_to_speaker(audio, ip, logger):
    """起一次性 HTTP 服务把整轨推给音箱：SetAVTransportURI + Play 成功就返回，
    之后音箱自己拉流、自己播完；本地服务等文件被拉完由后台线程关闭。
    返回 True/False，失败原因写日志。"""
    _SingleFileHandler.file_path = audio
    _SingleFileHandler.served = threading.Event()
    try:
        srv = http.server.ThreadingHTTPServer(('0.0.0.0', 0), _SingleFileHandler)
    except OSError as exc:
        logger.warning(f'早听：本地起 HTTP 服务失败：{exc}')
        return False
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    pushed = False
    try:
        url = f'http://{ip}:{port}/morning{os.path.splitext(audio)[1]}'
        control = discover_speaker(logger)
        if not control:
            return False
        ok, note = soap_call(
            control, 'SetAVTransportURI',
            '<u:SetAVTransportURI xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
            f'<InstanceID>0</InstanceID><CurrentURI>{url}</CurrentURI>'
            '<CurrentURIMetaData></CurrentURIMetaData></u:SetAVTransportURI>')
        if not ok:
            logger.warning(f'早听：SetAVTransportURI 失败：{note[:120]}')
            return False
        ok, note = soap_call(
            control, 'Play',
            '<u:Play xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
            '<InstanceID>0</InstanceID><Speed>1</Speed></u:Play>')
        if not ok:
            logger.warning(f'早听：Play 失败：{note[:120]}')
            return False
        pushed = True
        return True
    finally:
        if pushed:
            # 料送到、音箱自己播：等它把文件拉完再关服务，任务本身不等；
            # 同时按"时长+余量"安排一次播完后的 Stop，清掉音箱残留的暂停态。
            # 到点先写进 state（守护重启会带走线程，早上那次就是这么挂了一天的），再起线程。
            dur = _audio_duration(audio)
            if dur > 0:
                due_at = time.time() + dur + STOP_LAG_S
                _latest_stop_due[0] = due_at
                _write_pending(due_at, audio)
                threading.Thread(target=_stop_later, args=(dur + STOP_LAG_S, logger),
                                 daemon=True, name='guard-morning-stop').start()
            else:
                logger.warning('早听：拿不到音频时长，跳过播完后的自动 Stop')

            def _close_after_served():
                if not _SingleFileHandler.served.wait(SERVE_TIMEOUT_S):
                    logger.warning('早听：音箱一直没来拉完音频流，本地服务超时关闭')
                srv.shutdown()
            threading.Thread(target=_close_after_served, daemon=True).start()
        else:
            srv.shutdown()


def play_once(logger=None):
    logger = logger or log.get_logger()
    audio = config.MORNING_AUDIO_FILE
    if not os.path.exists(audio):
        return {'ok': False, 'result': f'音频文件不存在：{audio}'}

    ip = _lan_ip()
    if ip:
        try:
            if _push_to_speaker(audio, ip, logger):
                return {'ok': True, 'result': '已通过局域网推送到小爱音箱，播完自动退出投播（连挂着的当前项一起顶掉）'}
        except Exception as exc:
            logger.warning(f'早听：局域网链路异常：{exc}')
    else:
        logger.warning('早听：本机没有局域网 IP，跳过音箱')

    # 回退 Mac 扬声器：后台放，放完自己结束，不占任务
    try:
        subprocess.Popen(['/usr/bin/afplay', audio], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as exc:
        return {'ok': False, 'result': f'音箱推不动，Mac 扬声器也没起来：{exc}'}
    return {'ok': True, 'result': '局域网不可用，已用 Mac 扬声器播放（放完自动结束）'}
