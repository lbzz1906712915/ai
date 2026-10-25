#!/usr/bin/env python3
"""指尖跟踪算法服务（独立进程）。

守护进程自带的 Python 只有 numpy 没有 cv2，所以算法必须跑在带 OpenCV 的
.venv-mp 里，由守护进程管理面转发调用。

对外只有一个回环端口：
  POST /frame      {"jpeg": "<base64>", "frameId": int, "captureNs": int}
                   -> {"ok": true, "x", "y", "conf", "speed", "frameId", ...}
  POST /algorithm  {"enabled": bool}
                   -> {"ok": true, "enabled": bool, "running": bool}
  GET  /status     -> {"ok": true, "running", "enabled", "frames", "detections", "last"}
"""
from __future__ import annotations

import base64
import json
import math
import pathlib
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from fingertip_tracker import Tracker, process_frame  # noqa: E402

HOST = '127.0.0.1'
PORT = 18891

_lock = threading.Lock()
_tracker = Tracker()
_state = {
    'enabled': True,
    'running': False,
    'frames': 0,
    'detections': 0,
    'last': None,
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):  # 静音默认 stderr 日志
        pass

    def _json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return None
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode('utf-8'))
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def do_GET(self):
        if self.path.rstrip('/') == '/status':
            with _lock:
                self._json({'ok': True, **dict(_state)})
        else:
            self._json({'ok': False, 'error': 'not-found'}, 404)

    def do_POST(self):
        path = self.path.rstrip('/')
        body = self._read_json()
        if body is None:
            self._json({'ok': False, 'error': 'bad-request'}, 400)
            return
        if path == '/algorithm':
            enabled = bool(body.get('enabled'))
            with _lock:
                _state['enabled'] = enabled
                if not enabled:
                    _state['running'] = False
            self._json({'ok': True, 'enabled': enabled, 'running': _state['running']})
            return
        if path == '/frame':
            self._handle_frame(body)
            return
        self._json({'ok': False, 'error': 'not-found'}, 404)

    def _handle_frame(self, body):
        with _lock:
            if not _state['enabled']:
                self._json({'ok': False, 'error': 'algorithm-disabled'})
                return
            _state['running'] = True

        raw = body.get('jpeg') or ''
        frame_id = body.get('frameId')
        capture_ns = body.get('captureNs')
        try:
            data = base64.b64decode(raw, validate=False)
            buf = np.frombuffer(data, dtype=np.uint8)
            bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        except Exception as exc:
            self._json({'ok': False, 'error': f'decode-failed: {exc}'})
            return
        if bgr is None:
            self._json({'ok': False, 'error': 'decode-failed'})
            return

        with _lock:
            rec, _overlay = process_frame(bgr, _tracker)
            _state['frames'] += 1
            if rec.get('ok'):
                _state['detections'] += 1
            speed = 0.0
            if rec.get('ok'):
                speed = math.hypot(rec.get('vx', 0.0), rec.get('vy', 0.0))
            out = {
                'ok': bool(rec.get('ok')),
                'x': rec.get('x'),
                'y': rec.get('y'),
                'conf': rec.get('conf', 0.0),
                'speed': speed,
                'vx': rec.get('vx', 0.0),
                'vy': rec.get('vy', 0.0),
                'v_valid': bool(rec.get('v_valid')),
                'frameId': frame_id,
                'captureNs': capture_ns,
                'serverT': time.time(),
            }
            _state['last'] = {'t': time.time(), 'frameId': frame_id,
                              'ok': out['ok'], 'x': out['x'], 'y': out['y']}
        self._json(out)


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == '__main__':
    main()
