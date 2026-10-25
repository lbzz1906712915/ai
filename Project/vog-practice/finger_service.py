#!/usr/bin/env python3
"""指尖跟踪算法服务（独立进程）。

守护进程自带的 Python 只有 numpy 没有 cv2，所以算法必须跑在带 OpenCV 的
.venv-mp 里，由守护进程管理面转发调用。

检测用 MediaPipe 手部关键点模型（hand_tracker.HandTracker，食指尖）：
几何肤色法在真实桌面背景上会把背景整块当手，已弃用，fingertip_tracker.py
仅保留作离线对照。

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

from hand_tracker import HandTracker, find_model  # noqa: E402

HOST = '127.0.0.1'
PORT = 18891

MAX_DT_S = 2.0  # 超过这个间隔不再算速度（手断续出现，旧点已无意义）

_lock = threading.Lock()
_tracker = HandTracker(find_model(), finger='index', num_hands=2)
_last_ts_ms = 0          # MediaPipe VIDEO 模式要求时间戳严格递增
_prev = None             # 上一个检出点 (x, y, ts_ms)，用于速度差分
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

        global _last_ts_ms, _prev
        with _lock:
            _state['frames'] += 1
            now_ms = int(time.time() * 1000)
            ts_ms = max(_last_ts_ms + 1, now_ms)  # 严格递增，防多帧同毫秒/乱序
            _last_ts_ms = ts_ms
            rec = _tracker.detect(bgr, ts_ms)
            vx = vy = 0.0
            v_valid = False
            if rec is not None:
                _state['detections'] += 1
                if _prev is not None:
                    dt = (ts_ms - _prev[2]) / 1000.0
                    if 0.0 < dt <= MAX_DT_S:
                        vx = (rec['x'] - _prev[0]) / dt
                        vy = (rec['y'] - _prev[1]) / dt
                        v_valid = True
                _prev = (rec['x'], rec['y'], ts_ms)
            else:
                _prev = None
            speed = math.hypot(vx, vy) if v_valid else 0.0
            out = {
                'ok': rec is not None,
                'x': rec['x'] if rec else None,
                'y': rec['y'] if rec else None,
                'conf': rec['conf'] if rec else 0.0,
                'speed': speed,
                'vx': vx,
                'vy': vy,
                'v_valid': v_valid,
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
