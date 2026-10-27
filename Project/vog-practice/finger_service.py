#!/usr/bin/env python3
"""指尖跟踪算法服务（独立进程）。

守护进程自带的 Python 只有 numpy 没有 cv2，所以算法必须跑在带 OpenCV 的
.venv-mp 里，由守护进程管理面转发调用。

检测用 MediaPipe 手部关键点模型（hand_tracker.HandTracker，食指尖）：
几何肤色法在真实桌面背景上会把背景整块当手，已弃用，fingertip_tracker.py
仅保留作离线对照。

算力按帧率分档：模型只按 ~30fps 真跑（DETECT_INTERVAL_MS 节流），其余帧
用 alpha-beta 匀速滤波外推一个点——标记照样每帧更新，点与点之间平滑过渡，
服务端 CPU 减半、偶发的模型耗时尖峰也不再让标记一跳一顿。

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

DETECT_INTERVAL_MS = 33   # 模型真跑的节流间隔（约30fps）；其余帧用滤波外推，标记照样每帧更新
AB_ALPHA = 0.55           # alpha-beta 滤波：位置残差校正系数
AB_BETA = 0.25            # 速度残差校正系数
V_DECAY_TAU = 0.15        # 秒；外推时速度衰减，防止手停了还往前甩
STALE_MS = 500            # 检测间隔超过这个值视为目标丢失重来

_lock = threading.Lock()
_tracker = HandTracker(find_model(), finger='index', num_hands=1)  # 只跟一根手指，单手检测耗时减半
_last_ts_ms = 0          # MediaPipe VIDEO 模式要求时间戳严格递增
_last_detect_ms = 0
_filter = None           # 滤波状态 {x, y, vx, vy, t}
_state = {
    'enabled': True,
    'running': False,
    'frames': 0,
    'detections': 0,
    'last': None,
}


def _update_filter(rec, now_ms):
    """模型出了新观测：先按速度外推预测，再用残差修正位置和速度。"""
    global _filter
    if rec is None:
        _filter = None
        return
    f = _filter
    dt = (now_ms - f['t']) / 1000.0 if f else 0.0
    if f is None or dt <= 0 or now_ms - f['t'] > STALE_MS:
        _filter = {'x': rec['x'], 'y': rec['y'], 'vx': 0.0, 'vy': 0.0, 't': now_ms}
        return
    px = f['x'] + f['vx'] * dt
    py = f['y'] + f['vy'] * dt
    _filter = {
        'x': px + AB_ALPHA * (rec['x'] - px),
        'y': py + AB_ALPHA * (rec['y'] - py),
        'vx': f['vx'] + (AB_BETA / dt) * (rec['x'] - px),
        'vy': f['vy'] + (AB_BETA / dt) * (rec['y'] - py),
        't': now_ms,
    }


def _advance_filter(now_ms):
    """没跑模型的帧：沿当前速度匀速外推一个点，让标记连续移动。"""
    global _filter
    f = _filter
    if f is None:
        return
    dt = (now_ms - f['t']) / 1000.0
    if dt <= 0:
        return
    decay = math.exp(-dt / V_DECAY_TAU)
    if dt > DETECT_INTERVAL_MS * 3 / 1000.0:
        # 隔太久（网络抖动等），只衰减速度、不盲目外推位置
        _filter = {'x': f['x'], 'y': f['y'], 'vx': f['vx'] * decay, 'vy': f['vy'] * decay, 't': now_ms}
        return
    _filter = {'x': f['x'] + f['vx'] * dt, 'y': f['y'] + f['vy'] * dt,
               'vx': f['vx'] * decay, 'vy': f['vy'] * decay, 't': now_ms}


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
        global _last_ts_ms, _last_detect_ms
        frame_id = body.get('frameId')
        capture_ns = body.get('captureNs')
        with _lock:
            if not _state['enabled']:
                self._json({'ok': False, 'error': 'algorithm-disabled'})
                return
            _state['running'] = True
            _state['frames'] += 1
            now_ms = int(time.time() * 1000)
            detected = False
            if now_ms - _last_detect_ms >= DETECT_INTERVAL_MS:
                raw = body.get('jpeg') or ''
                try:
                    data = base64.b64decode(raw, validate=False)
                    bgr = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                except Exception:
                    bgr = None
                if bgr is None:
                    self._json({'ok': False, 'error': 'decode-failed', 'frameId': frame_id,
                                'captureNs': capture_ns, 'serverT': time.time()})
                    return
                _last_detect_ms = now_ms
                ts_ms = max(_last_ts_ms + 1, now_ms)  # 严格递增，防多帧同毫秒/乱序
                _last_ts_ms = ts_ms
                rec = _tracker.detect(bgr, ts_ms, smooth=False)
                detected = rec is not None
                _update_filter(rec, now_ms)
            else:
                # 中间帧不解码图片、不跑模型，只沿滤波状态外推一个点，标记照样每帧更新
                _advance_filter(now_ms)
            if detected:
                _state['detections'] += 1
            f = _filter
            out = {
                'ok': f is not None,
                'x': f['x'] if f else None,
                'y': f['y'] if f else None,
                'conf': 1.0 if f else 0.0,
                'speed': math.hypot(f['vx'], f['vy']) if f else 0.0,
                'vx': f['vx'] if f else 0.0,
                'vy': f['vy'] if f else 0.0,
                'v_valid': f is not None,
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
