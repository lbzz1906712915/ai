"""Pi RPC 桥独立服务：常驻持有 `pi --mode rpc`，把 JSONL RPC 暴露为本机 HTTP 接口。

与守护解耦（2026-10-29）：桥曾是守护的子进程、用管道直连，守护重启就连带杀掉 pi、
打断进行中的轮次（「打开TRAE」会话中断事故）。现在桥是独立常驻进程
（start_new_session 拉起、守护停机不杀），守护只经监督线程监测与拉起。

接口（2026-10-30 起监听全网卡：局域网与隧道都能直连，本机回环免检）：
- GET  /health  -> {ok:true, alive:<pi 进程是否活着>, pid:<桥进程>}
- POST /cmd     -> body {cmd:<RPC 对象>, timeout:<秒>}；ensure 后发送并按 id 等响应，
                   回 {ok:true, data} 或 {ok:false, error}
- GET  /events  -> SSE：广播 pi stdout 的非 response 消息；pi 退出/桥丢弃时发 data: null 哨兵

reader 线程逐行解析 stdout：response 按 id 路由给等待者，其余事件广播到订阅队列。

设备白名单（与管理面同一把锁）：回环来源免检；局域网/公网来源必须带清单内
X-Android-ID（或 android_id 参数），否则一律 401。桥的 /cmd 能直接驱动 Pi
（等于在本机执行命令），一旦挂到局域网或公网就没有第二道防线，锁是底线。
"""
import json
import os
import pathlib
import queue
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config
from . import files


class PiBridgeError(Exception):
    """桥层错误：pi 启动失败、命令失败、进程退出等。"""


def launch_env():
    """拉起 pi 子进程的环境：数据目录指向 AI 资产；launchd 的 PATH 只有系统四目录，
    找不到 homebrew 的 node（pi 是 node 包装脚本），补上再说。

    供应商密钥从配置库（vault）取，直接注入子进程环境：Pi 的 models.json 用 $NAME 引用，
    密钥不写在 agent 目录里，配置库是唯一真相源（launchd 那份 com.pi.env 只覆盖老的两家）。
    """
    env = os.environ.copy()
    env['PI_CODING_AGENT_DIR'] = str(config.PI_AGENT_DIR)
    for extra in ('/opt/homebrew/bin', '/usr/local/bin'):
        if os.path.exists(os.path.join(extra, 'node')) and extra not in env.get('PATH', '').split(os.pathsep):
            env['PATH'] = extra + os.pathsep + env.get('PATH', '')
            break
    for env_name, key in config.provider_api_keys_by_env().items():
        if key and not env.get(env_name):
            env[env_name] = key
    return env


class Bridge:
    """持有 pi --mode rpc 子进程：懒启动 + 死了重拉；命令按 id 路由，事件广播订阅者。"""

    def __init__(self):
        self._start_lock = threading.Lock()   # 串行化 ensure/重拉
        self._write_lock = threading.Lock()   # 串行化 stdin 写入
        self._meta_lock = threading.Lock()    # 保护 _pending/_subs
        self._ids = _count()
        self._pending = {}                    # 命令 id -> (Event, holder dict)
        self._subs = set()                    # 事件广播：set(Queue)
        self._proc = None
        self._dead = False
        self._busy = False              # 有一轮 prompt 在跑：守护重启后靠它认领进行中的轮次

    def alive(self):
        p = self._proc
        return p is not None and p.poll() is None and not self._dead

    def busy(self):
        return self._busy

    def ensure(self):
        """懒启动 + 死了重拉：保证返回时进程活着。Pi RPC 无握手，起来即用。"""
        with self._start_lock:
            if self.alive():
                return
            self._restart_locked()

    def _restart_locked(self):
        old = self._proc
        self._proc = None
        self._dead = False
        if old is not None and old.poll() is None:
            try:
                old.kill()
                old.wait(timeout=5)  # 收尸，不留僵尸
            except OSError:
                pass
            # 只有"活着的旧 pi 被替换"才通知订阅者；首次懒启动无源可断，
            # 广播 None 会让刚接上的事件流误报"进程退出"、打断进行中的轮次。
            self._wake_all('pi rpc 进程已重启')
        cmd = [config.PI_BIN, '--mode', 'rpc', '--thinking', 'low']
        env = launch_env()
        try:
            err_fh = open(config.LOGS / 'pi-rpc.log', 'ab')
        except OSError:
            err_fh = subprocess.DEVNULL
        try:
            self._proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err_fh,
                cwd=str(config.PI_AGENT_DIR), env=env, text=True, bufsize=1)
        except OSError as exc:
            raise PiBridgeError(f'pi 启动失败: {exc}')
        finally:
            if err_fh is not subprocess.DEVNULL:
                try:
                    err_fh.close()
                except OSError:
                    pass
        threading.Thread(target=self._read_loop, args=(self._proc,),
                         daemon=True, name='pi-rpc-reader').start()
        _log(f'pi rpc 进程已拉起 pid={self._proc.pid}')

    def send_command(self, obj, timeout):
        """发一条 RPC 命令，等它 id 匹配的 response；成功返回 data，失败抛 PiBridgeError。"""
        if self._dead or self._proc is None:
            raise PiBridgeError('pi 进程未就绪，请重试')
        cid = f'cmd-{next(self._ids)}'
        record = dict(obj)
        record['id'] = cid
        ev = threading.Event()
        holder = {}
        with self._meta_lock:
            self._pending[cid] = (ev, holder)
        line = json.dumps(record, ensure_ascii=False)
        try:
            with self._write_lock:
                self._proc.stdin.write(line + '\n')
                self._proc.stdin.flush()
            if obj.get('type') == 'prompt':
                self._busy = True
        except (OSError, ValueError) as exc:
            with self._meta_lock:
                self._pending.pop(cid, None)
            raise PiBridgeError(f'写入 pi 失败: {exc}')
        if not ev.wait(timeout):
            with self._meta_lock:
                self._pending.pop(cid, None)
            # 超时且进程还活着 = pi 卡死（代理故障把上游调用挂住时最常见，2026-11-03
            # 实测：pi 卡死后每条命令都超时，App 一直显示"AI 引擎没响应"）。
            # 不拔线重拉就永远不会自愈；ensure() 只认进程退出，救不了这种僵死。
            p = self._proc
            if p is not None and p.poll() is None:
                _log(f'{obj.get("type")} 等待 {timeout}s 超时，判 pi 卡死，拔线重拉')
                with self._start_lock:
                    if self._proc is p:
                        self._restart_locked()
            raise PiBridgeError(f'{obj.get("type")} 等待 pi 响应超时（{timeout}s）')
        resp = holder.get('resp') or {}
        if not resp.get('success', True):
            raise PiBridgeError(f'{obj.get("type")} 失败: {resp.get("error") or "未知错误"}')
        return resp.get('data') or {}

    def _read_loop(self, p):
        try:
            for line in p.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                self._dispatch(msg)
        except (OSError, ValueError):
            pass
        self._mark_dead(p)

    def _dispatch(self, msg):
        if msg.get('type') == 'agent_settled':
            self._busy = False      # 本轮收尾：桥的忙标记是守护重启找回轮次的依据
        if msg.get('type') == 'response':
            cid = msg.get('id')
            if cid:
                with self._meta_lock:
                    item = self._pending.pop(cid, None)
                if item:
                    ev, holder = item
                    holder['resp'] = msg
                    ev.set()
            return
        with self._meta_lock:
            qs = list(self._subs)
        for q in qs:
            q.put(msg)

    def _wake_all(self, why):
        self._busy = False          # pi 退出/被换：不会有 settle 再来了
        with self._meta_lock:
            for ev, holder in self._pending.values():
                holder['resp'] = {'success': False, 'error': why, 'type': 'response'}
                ev.set()
            self._pending.clear()
            qs = list(self._subs)
        for q in qs:
            q.put(None)

    def _mark_dead(self, p):
        with self._meta_lock:
            if self._proc is not p:
                return  # 旧 reader：进程已被 ensure 重拉
            self._dead = True
        self._wake_all('pi 进程已退出')

    def subscribe(self):
        q = queue.Queue()
        with self._meta_lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q):
        with self._meta_lock:
            self._subs.discard(q)


def _count():
    n = 0
    while True:
        n += 1
        yield n


def _log(msg):
    """桥自己的日志走 stdout/stderr——由守护统一重定向到 unified-pi-bridge.log。"""
    print(f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}', flush=True)


_BRIDGE = Bridge()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # 关掉默认 stderr 访问日志
        pass

    def _json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _device_denied(self):
        """设备白名单校验：本机回环免校验；局域网/公网来源必须带清单内 X-Android-ID。
        与管理面同一把锁（files.allowed_device）：桥一旦挂到局域网或隧道，
        /cmd 就能直接驱动 Pi，没有这把锁等于把机器敞开。"""
        peer = self.client_address[0] if self.client_address else ''
        if peer.startswith('127.') or peer in ('::1', '[::1]'):
            return False
        query = ''
        if '?' in self.path:
            query = urllib.parse.parse_qs(self.path.split('?', 1)[1]).get('android_id', [''])[0]
        device = self.headers.get('X-Android-ID', '') or query
        if files.allowed_device(device):
            return False
        self._json(401, {'ok': False, 'error': 'device-not-allowed',
                         'message': '这台设备不在允许清单内，请求已拒绝。本机标识 %s' % (device or '未发送')})
        return True

    def do_GET(self):
        if self._device_denied():
            return
        if self.path == '/health':
            self._json(200, {'ok': True, 'alive': _BRIDGE.alive(), 'pid': os.getpid(),
                             'busy': _BRIDGE.busy()})
            return
        if self.path == '/events':
            self._sse()
            return
        self._json(404, {'ok': False, 'error': 'not found'})

    def do_POST(self):
        if self._device_denied():
            return
        if self.path != '/cmd':
            self._json(404, {'ok': False, 'error': 'not found'})
            return
        try:
            length = int(self.headers.get('Content-Length') or 0)
            payload = json.loads(self.rfile.read(length) or b'{}')
            cmd = payload.get('cmd')
            if not isinstance(cmd, dict):
                raise ValueError('cmd 必须是对象')
            timeout = min(max(float(payload.get('timeout') or 30), 1), 700)
            _BRIDGE.ensure()
            data = _BRIDGE.send_command(cmd, timeout)
            self._json(200, {'ok': True, 'data': data})
        except (PiBridgeError, ValueError) as exc:
            self._json(200, {'ok': False, 'error': str(exc)})
        except Exception as exc:  # noqa: BLE001 — 单请求异常不外溢
            self._json(500, {'ok': False, 'error': f'桥内部错误: {exc}'})

    def _sse(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        q = _BRIDGE.subscribe()
        try:
            while True:
                try:
                    item = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b': ping\n\n')  # 心跳保活
                else:
                    payload = 'null' if item is None else json.dumps(item, ensure_ascii=False)
                    self.wfile.write(f'data: {payload}\n\n'.encode('utf-8'))
                self.wfile.flush()
        except (OSError, ValueError):
            pass  # 客户端断开
        finally:
            _BRIDGE.unsubscribe(q)


def serve():
    server = ThreadingHTTPServer((config.PI_BRIDGE_HOST, config.PI_BRIDGE_PORT), Handler)
    server.daemon_threads = True
    _log(f'pi 桥已监听 {config.PI_BRIDGE_HOST}:{config.PI_BRIDGE_PORT} pid={os.getpid()}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    serve()
