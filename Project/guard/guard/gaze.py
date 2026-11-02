"""视线焦点算法的转发层。

算法本身跑在独立进程（守护自带的解释器没有 cv2/mediapipe），端口 GAZE_PORT，只监听回环。
管理面收到手机推来的帧后转给它，再把算出的焦点坐标原样回给手机——与指尖跟踪同一套路。
"""
import json
import urllib.error
import urllib.request

from . import config

TIMEOUT = 8.0


def _post(path, payload):
    url = f'http://127.0.0.1:{config.GAZE_PORT}{path}'
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json; charset=utf-8'})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode('utf-8'))
        except Exception:
            return {'ok': False, 'error': 'algorithm-http-error', 'status': exc.code}
    except Exception as exc:
        return {'ok': False, 'error': 'algorithm-unreachable', 'message': str(exc)}


def _get(path):
    url = f'http://127.0.0.1:{config.GAZE_PORT}{path}'
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except Exception as exc:
        return {'ok': False, 'error': 'algorithm-unreachable', 'message': str(exc)}


def frame(payload):
    """收一帧（JPEG base64）→ 算焦点 → 回焦点。"""
    return _post('/frame', payload)


def algorithm(payload):
    """启停算法（关闭即清空校准与基线，重新打开从头再来）。"""
    return _post('/algorithm', payload)


def calibrate(payload):
    """用户正注视某屏幕点时提交 {x, y}(0..1)，攒满 5 点自动训练映射。"""
    return _post('/calibrate', payload)


def status():
    """算法服务状态。"""
    return _get('/status')


def latest():
    """最近一次计算结果（守护 SSE 流高频轮询用，报文极小）。"""
    return _get('/latest')
