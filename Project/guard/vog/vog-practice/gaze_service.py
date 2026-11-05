#!/usr/bin/env python3
"""视线焦点算法服务（独立进程）。

与指尖跟踪同一套路：守护自带的 Python 没有 cv2/mediapipe，算法跑在
.venv-mp 独立进程里，由守护管理面转发调用。

检测用 MediaPipe FaceLandmarker（478 点含虹膜）：
- 二次精检：整帧里脸只占一小块、虹膜仅约 10px，定位误差跟视线位移同量级；
  先粗检拿到脸部包围盒，裁出上半脸放大再跑一遍模型，虹膜定位精度随像素
  占比提升，光标才能既跟得上小幅眼球转动、又敢上高增益；
- 每只眼算虹膜相对眼角/眼睑的归一化偏移，平均成 gx、gy（单位≈半眼宽）；
- 眼球位移为主、头部转动轻微抵消：转头也会挪虹膜，用鼻尖相对双眼中心
  估计 yaw/pitch，从视线里扣掉一小部分，减少"头动了光标乱飘"；
- 五点校准回归（WebGazer 同款思路）：用户依次注视屏幕中心+四角并点击，每点
  取最近若干帧特征均值作样本，最小二乘拟合 [x;y]=W·[gx,gy,yaw,pitch,1]——
  光标幅度由用户实际视线学出来，不再靠猜增益。没校准时退回"注视中心自动
  标定 + 固定增益"兜底。/algorithm 关掉再打开即清空校准重新来。

画面朝向自适应：App 侧转帧方向不保证对（前置传感器方向因机型而异），算法端
自动试 8 种朝向（4 旋转 × 2 镜像），哪种能检出人脸就锁定哪种——App 无需为此更新。
锁定后按"正立不镜像"的帧计算，输出 fx/fy 已按"用户视角"翻转（用户往自己左边看
→ fx 变小），页面直接当光标位置用，不再关心镜像。

对外只有一个回环端口：
  POST /frame      {"jpeg": "<base64>", "frameId": int, "captureNs": int}
                   -> {"ok": true, "fx", "fy", "gx", "gy", "conf", "calibrating", ...}
  POST /algorithm  {"enabled": bool}   关闭时清空校准与基线，重新打开即重新来
  POST /calibrate  {"x": 0..1, "y": 0..1}  用户正注视该屏幕点时提交：取最近特征
                       均值作样本；满 5 点自动最小二乘训练映射 W
  GET  /status     -> {"ok": true, "running", "enabled", "frames", "detections",
                       "calibrating", "baseline", "orient", "last"}
  GET  /latest     -> 最近一次结果 {t, ok, fx, fy, conf, calibrating}（守护 SSE 轮询用，不加锁）
"""
from __future__ import annotations

import base64
import json
import pathlib
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision
except ImportError:
    raise SystemExit("缺少 mediapipe。请用 .venv-mp/bin/python 运行。")

HOST = '127.0.0.1'
PORT = 18892

MODEL_PATH = pathlib.Path(__file__).resolve().parent / 'models' / 'face_landmarker.task'

# FaceMesh 关键点编号（含虹膜的 478 点版本）
IRIS_R, IRIS_L = 468, 473            # 右/左眼虹膜中心
EYE_R_OUTER, EYE_R_INNER = 33, 133   # 人右眼（非镜像图里在画面左侧）外/内眼角
EYE_L_INNER, EYE_L_OUTER = 362, 263  # 人左眼 内/外眼角
EYE_R_TOP, EYE_R_BOT = 159, 145
EYE_L_TOP, EYE_L_BOT = 386, 374
NOSE_TIP = 1

CALIB_SAMPLES = 25      # 标定窗口帧数（约 8fps 下 ~3 秒）
K_POSE = 0.25           # 头部姿态抵消系数：转头带来的虹膜位移扣掉 1/4，别飘太狠
GAIN_X = 3.0            # 虹膜位移(半眼宽单位) → 屏幕坐标增益；精检提精度后才敢放大
GAIN_Y = 3.0
EMA_ALPHA = 0.35        # 输出平滑：增益大了，平滑要强一点压抖动
REFINE_H = 480          # 二次精检：上半脸裁出后放大到的目标高度（px）
CALIB_POINTS_N = 5      # 校准点数（中心+四角）
CALIB_BUF_FRAMES = 12   # 每个校准点取最近多少帧特征求均值
DETECT_INTERVAL_MS = 33

_lock = threading.Lock()
_landmarker = None
_last_ts_ms = 0
_last_detect_ms = 0
_calib = []             # 标定样本 (gx, gy, yaw, pitch)
_baseline = None        # (gx0, gy0, yaw0, pitch0)
_smooth = None          # (fx, fy)
_state = {
    'enabled': True,
    'running': False,
    'frames': 0,
    'detections': 0,
    'last': None,
}

# 朝向自适应候选：(cv2.rotate 码或 None, cv2.flip 码或 None)，先翻转后旋转。
_ORIENTS = [
    (None, None), (cv2.ROTATE_90_CLOCKWISE, None), (cv2.ROTATE_180, None),
    (cv2.ROTATE_90_COUNTERCLOCKWISE, None),
    (None, 1), (cv2.ROTATE_90_CLOCKWISE, 1), (cv2.ROTATE_180, 1),
    (cv2.ROTATE_90_COUNTERCLOCKWISE, 1),
]
ORIENT_FAIL_LIMIT = 4   # 当前朝向连续这么多帧检不出人脸就试下一个（排除偶发漏检）
_orient_idx = 0         # 当前试的朝向
_orient_locked = False  # 检出过人脸即锁定，不再乱切（脸暂时移出画面不该重找）
_orient_fails = 0
_latest = {}            # 最近一次结果，供守护 SSE 高频轮询（只读，不加锁）
_feat_buf = deque(maxlen=30)   # 最近特征帧 (gx, gy, yaw, pitch)，校准取样用
_calib_pts = []         # 校准样本 [(feat(4,), screen_x, screen_y)]
_W = None               # 训练好的映射 (2,5)：[fx;fy] = W @ [gx,gy,yaw,pitch,1]


def _make_landmarker():
    options = vision.FaceLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(MODEL_PATH)),
        running_mode=vision.RunningMode.VIDEO,
        num_faces=1,
        min_face_detection_confidence=0.4,
        min_face_presence_confidence=0.4,
        min_tracking_confidence=0.4,
    )
    return vision.FaceLandmarker.create_from_options(options)


def _measure(lm):
    """从 478 点里算 (gx, gy, yaw, pitch)，全部归一化到眼距单位。"""
    def pt(i):
        return lm[i].x, lm[i].y
    out = []
    for iris, inner, outer, top, bot in ((IRIS_R, EYE_R_INNER, EYE_R_OUTER, EYE_R_TOP, EYE_R_BOT),
                                         (IRIS_L, EYE_L_INNER, EYE_L_OUTER, EYE_L_TOP, EYE_L_BOT)):
        ix, iy = pt(iris)
        c1x, c1y = pt(inner)
        c2x, c2y = pt(outer)
        t_y = pt(top)[1]
        b_y = pt(bot)[1]
        half_w = abs(c2x - c1x) / 2.0
        half_h = abs(b_y - t_y) / 2.0
        if half_w < 1e-4 or half_h < 1e-4:
            return None
        cx = (c1x + c2x) / 2.0
        cy = (t_y + b_y) / 2.0
        out.append(((ix - cx) / half_w, (iy - cy) / half_h, cx, cy))
    gx = float(np.mean([o[0] for o in out]))
    gy = float(np.mean([o[1] for o in out]))
    eye_mid = ((out[0][2] + out[1][2]) / 2.0, (out[0][3] + out[1][3]) / 2.0)
    eye_span = max(1e-4, abs(out[1][2] - out[0][2]))
    nx, ny = pt(NOSE_TIP)
    yaw = (nx - eye_mid[0]) / eye_span
    pitch = (ny - eye_mid[1]) / eye_span
    return gx, gy, yaw, pitch


def _reset_calibration():
    # 保留 _orient_idx：重新标定时从已锁定的朝向继续，不重头再找。
    global _baseline, _smooth, _orient_locked, _orient_fails, _W
    _calib.clear()
    _baseline = None
    _smooth = None
    _orient_locked = False
    _orient_fails = 0
    _feat_buf.clear()
    _calib_pts.clear()
    _W = None


def _train():
    """五点校准样本 → 最小二乘拟合屏幕映射 [fx;fy] = W·[gx,gy,yaw,pitch,1]。"""
    global _W
    A = np.array([np.append(f, 1.0) for f, _, _ in _calib_pts], dtype=np.float64)
    X = np.array([p[1] for p in _calib_pts], dtype=np.float64)
    Y = np.array([p[2] for p in _calib_pts], dtype=np.float64)
    Wx = np.linalg.lstsq(A, X, rcond=None)[0]
    Wy = np.linalg.lstsq(A, Y, rcond=None)[0]
    _W = np.vstack([Wx, Wy])


def _refine(pts, rgb):
    """粗检给脸部包围盒 → 裁出上半脸放大 → 再精检一次，提高虹膜定位精度。

    _measure 只用同一张图内的相对比例（虹膜 vs 眼角/眼睑/鼻尖），裁放不影响结果。
    精检失败（半张脸检不出）就退回粗检点，不亏。
    """
    global _last_ts_ms
    h, w = rgb.shape[:2]
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    fw, fh = x1 - x0, y1 - y0
    if fh < 1e-3 or fw < 1e-3:
        return pts
    # 上半脸（眉到鼻背）：眼睛在脸部包围盒顶部往下约 30~45% 处
    cy0 = max(0, int((y0 + 0.10 * fh) * h))
    cy1 = min(h, int((y0 + 0.55 * fh) * h))
    cx0 = max(0, int((x0 - 0.10 * fw) * w))
    cx1 = min(w, int((x1 + 0.10 * fw) * w))
    crop = rgb[cy0:cy1, cx0:cx1]
    if crop.shape[0] < 20 or crop.shape[1] < 20:
        return pts
    scale = REFINE_H / crop.shape[0]
    if scale <= 1.2:
        return pts   # 脸已经够大，二次精检不带来精度提升
    big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    ts_ms = _last_ts_ms + 1
    _last_ts_ms = ts_ms
    try:
        r2 = _landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=big), ts_ms)
    except Exception:
        return pts
    return r2.face_landmarks[0] if r2.face_landmarks else pts


def _apply_orient(bgr):
    rot, flip = _ORIENTS[_orient_idx]
    img = cv2.flip(bgr, flip) if flip is not None else bgr
    if rot is not None:
        img = cv2.rotate(img, rot)
    return img


def _process(bgr):
    """跑一次模型：返回 (fx, fy, gx, gy, conf, calibrating)。"""
    global _last_ts_ms, _baseline, _smooth, _orient_idx, _orient_locked, _orient_fails
    rgb = cv2.cvtColor(_apply_orient(bgr), cv2.COLOR_BGR2RGB)
    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    ts_ms = max(_last_ts_ms + 1, int(time.time() * 1000))
    _last_ts_ms = ts_ms
    result = _landmarker.detect_for_video(image, ts_ms)
    if not result.face_landmarks:
        if not _orient_locked:
            # 朝向还没锁定：连续漏检就换下一种朝向试
            _orient_fails += 1
            if _orient_fails >= ORIENT_FAIL_LIMIT:
                _orient_fails = 0
                _orient_idx = (_orient_idx + 1) % len(_ORIENTS)
                _reset_calibration()
        return None, None, None, None, 0.0, _baseline is None
    _orient_locked = True
    _orient_fails = 0
    m = _measure(_refine(result.face_landmarks[0], rgb))
    if m is None:
        return None, None, None, None, 0.0, _baseline is None
    gx, gy, yaw, pitch = m
    _feat_buf.append(m)
    if _W is not None:
        # 已五点校准：屏幕坐标直接由回归映射算出（符号/幅度都是用户自己的视线学来的）
        v = np.array([gx, gy, yaw, pitch, 1.0], dtype=np.float64)
        fx = float(np.clip(_W[0] @ v, 0.0, 1.0))
        fy = float(np.clip(_W[1] @ v, 0.0, 1.0))
        sx, sy = _smooth_xy(fx, fy)
        return sx, sy, gx, gy, 1.0, False
    # 未校准兜底：注视中心自动标定 + 固定增益
    if _baseline is None:
        _calib.append(m)
        if len(_calib) >= CALIB_SAMPLES:
            arr = np.array(_calib, dtype=np.float64)
            med = np.median(arr, axis=0)
            _baseline = tuple(float(v) for v in med)
            _calib.clear()
        else:
            return None, None, gx, gy, 0.5, True
    # 眼球位移为主：往自己左看 → 虹膜往图像右挪(gx>0) → 光标往左(fx 小)；
    # 转头同样挪虹膜，扣掉一小部分姿态分量防乱飘
    gx_c = (gx - _baseline[0]) - K_POSE * (yaw - _baseline[2])
    gy_c = (gy - _baseline[1]) - K_POSE * (pitch - _baseline[3])
    fx = float(np.clip(0.5 - gx_c * GAIN_X, 0.0, 1.0))
    fy = float(np.clip(0.5 + gy_c * GAIN_Y, 0.0, 1.0))
    sx, sy = _smooth_xy(fx, fy)
    return sx, sy, gx_c, gy_c, 1.0, False


def _smooth_xy(fx, fy):
    global _smooth
    if _smooth is None:
        _smooth = (fx, fy)
    else:
        _smooth = (EMA_ALPHA * fx + (1 - EMA_ALPHA) * _smooth[0],
                   EMA_ALPHA * fy + (1 - EMA_ALPHA) * _smooth[1])
    return _smooth


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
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
        path = self.path.rstrip('/')
        if path == '/status':
            with _lock:
                self._json({'ok': True, **dict(_state),
                            'calibrating': _baseline is None,
                            'calibrated': _W is not None,
                            'calib_points': min(len(_calib_pts), CALIB_POINTS_N),
                            'orient': {'index': _orient_idx, 'locked': _orient_locked},
                            'baseline': list(_baseline) if _baseline else None})
        elif path == '/latest':
            self._json({'ok': True, **_latest})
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
                    _reset_calibration()
            self._json({'ok': True, 'enabled': enabled, 'running': _state['running'],
                        'calibrating': _baseline is None})
            return
        if path == '/calibrate':
            try:
                x = float(body.get('x'))
                y = float(body.get('y'))
            except (TypeError, ValueError):
                self._json({'ok': False, 'error': 'bad-request'}, 400)
                return
            with _lock:
                if len(_feat_buf) < 6:
                    self._json({'ok': False, 'error': 'no-face',
                                'message': '最近没检出人脸：先让脸进入画面再点'})
                    return
                feat = tuple(float(v) for v in
                             np.mean(list(_feat_buf)[-CALIB_BUF_FRAMES:], axis=0))
                _calib_pts.append((feat, x, y))
                if len(_calib_pts) >= CALIB_POINTS_N:
                    _train()
                points = min(len(_calib_pts), CALIB_POINTS_N)
            self._json({'ok': True, 'points': points, 'calibrated': _W is not None})
            return
        if path == '/frame':
            self._handle_frame(body)
            return
        self._json({'ok': False, 'error': 'not-found'}, 404)

    def _handle_frame(self, body):
        global _last_detect_ms
        frame_id = body.get('frameId')
        capture_ns = body.get('captureNs')
        with _lock:
            if not _state['enabled']:
                self._json({'ok': False, 'error': 'algorithm-disabled'})
                return
            _state['running'] = True
            _state['frames'] += 1
            now_ms = int(time.time() * 1000)
            fx = fy = gx = gy = None
            conf = 0.0
            calibrating = _baseline is None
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
                fx, fy, gx, gy, conf, calibrating = _process(bgr)
            elif _smooth is not None and _baseline is not None:
                # 节流跳过的中间帧：沿用上一平滑值，光标不闪断
                fx, fy = _smooth
                conf, calibrating = 0.8, False
            if fx is not None:
                _state['detections'] += 1
            out = {
                'ok': fx is not None,
                'fx': fx, 'fy': fy, 'gx': gx, 'gy': gy,
                'conf': conf, 'calibrating': calibrating,
                'frameId': frame_id, 'captureNs': capture_ns,
                'serverT': time.time(),
            }
            _state['last'] = {'t': time.time(), 'frameId': frame_id, 'ok': out['ok'],
                              'fx': fx, 'fy': fy}
            # 供守护 SSE 流轮询：只带坐标与状态，够轻，且换朝向重标定时也如实反映
            _latest.clear()
            _latest.update({'t': _state['last']['t'], 'ok': out['ok'], 'fx': fx, 'fy': fy,
                            'conf': conf, 'calibrating': calibrating,
                            'calibrated': _W is not None,
                            'orient': _orient_idx, 'locked': _orient_locked})
        self._json(out)


def main():
    global _landmarker
    if not MODEL_PATH.exists():
        raise SystemExit(f'缺少模型文件：{MODEL_PATH}')
    _landmarker = _make_landmarker()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == '__main__':
    main()
