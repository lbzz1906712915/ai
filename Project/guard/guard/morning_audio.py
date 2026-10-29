"""时政早听：局域网（DLNA）推小爱音箱播放晨读音频。

链路：本机局域网 IP 起一次性 HTTP 服务 → SSDP 发现音箱 AVTransport 控制地址 →
SOAP SetAVTransportURI + Play → 轮询到播完关服务。音箱走 Wi-Fi 拉流，
无配对、无常驻连接，到点只是几条请求；推不动时如实回退 Mac 扬声器，
保证"到点有声音"这个底线，同时在结果里如实标出走的哪条路。
"""
import http.server
import os
import re
import socket
import subprocess
import threading
import time
import urllib.request
from xml.etree import ElementTree

from . import config, log

SSDP_MX = 3
DISCOVER_WAIT_S = 4.0
PLAY_START_WAIT_S = 45.0   # 点 Play 后多久内必须看到 PLAYING，否则算推流失败
PLAY_MAX_WAIT_S = 900.0    # 整段音频播放上限，防止状态轮询卡死


def stop_playback():
    """停止播放：给音箱发 DLNA Stop（局域网能发现它的话），并杀本机 afplay 回退进程。
    幂等：没在播也回 ok，结果里如实说动了哪几处。"""
    logger = log.get_logger()
    parts = []
    killed, _ = _run(['/usr/bin/pkill', '-f', '/usr/bin/afplay'], 5)
    if killed:
        parts.append('已终止本机播放进程')
    control = ''
    if _lan_ip():
        control = discover_speaker(logger)
    if control:
        ok, note = soap_call(
            control, 'Stop',
            '<u:Stop xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
            '<InstanceID>0</InstanceID></u:Stop>')
        if ok:
            parts.append('已通知音箱停止')
        else:
            parts.append(f'音箱停止失败：{note[:80]}')
    else:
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


def transport_state(control_url):
    """查询 CurrentTransportState；查不到返回 ''。"""
    ok, xml = soap_call(
        control_url, 'GetTransportInfo',
        '<u:GetTransportInfo xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
        '<InstanceID>0</InstanceID></u:GetTransportInfo>')
    if not ok:
        return ''
    m = re.search(r'<CurrentTransportState>([^<]*)</CurrentTransportState>', xml)
    return m.group(1) if m else ''


class _SingleFileHandler(http.server.BaseHTTPRequestHandler):
    """只回一个固定文件，GET 任何路径都给它；音箱拉流就够用了。"""
    file_path = ''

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
        except Exception:
            pass

    def log_message(self, *args):
        pass


def _push_to_speaker(audio, ip, logger, start_ts):
    """起临时服务并推给音箱播放；成功返回 True。全程只读音箱、不留常驻连接。"""
    _SingleFileHandler.file_path = audio
    try:
        srv = http.server.ThreadingHTTPServer(('0.0.0.0', 0), _SingleFileHandler)
    except OSError as exc:
        logger.warning(f'早听：本地起 HTTP 服务失败：{exc}')
        return False
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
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
        started = False
        deadline = time.time() + PLAY_MAX_WAIT_S
        while time.time() < deadline:
            state = transport_state(control)
            if state == 'PLAYING':
                started = True
            elif started and state in ('STOPPED', 'NO_MEDIA'):
                break
            if not started and time.time() - start_ts > PLAY_START_WAIT_S:
                break
            time.sleep(3)
        if not started:
            logger.warning('早听：点了播放但音箱一直没进入 PLAYING')
            return False
        return True
    finally:
        srv.shutdown()


def play_once(logger=None):
    logger = logger or log.get_logger()
    audio = config.MORNING_AUDIO_FILE
    if not os.path.exists(audio):
        return {'ok': False, 'result': f'音频文件不存在：{audio}'}

    ip = _lan_ip()
    if ip:
        try:
            if _push_to_speaker(audio, ip, logger, time.time()):
                return {'ok': True, 'result': '已通过局域网推送到小爱音箱播放'}
        except Exception as exc:
            logger.warning(f'早听：局域网链路异常：{exc}')
    else:
        logger.warning('早听：本机没有局域网 IP，跳过音箱')

    played, why = _run(['/usr/bin/afplay', audio], 600)
    if not played:
        return {'ok': False, 'result': f'音箱与本机播放均失败：{why[:150]}'}
    return {'ok': True, 'result': '局域网不可用，已用 Mac 扬声器播放'}
