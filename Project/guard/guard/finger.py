"""指尖跟踪算法的转发层。

算法本身跑在独立进程（守护自带的解释器没有 cv2），端口 FINGER_PORT，只监听回环。
管理面收到平板推来的帧后转给它，再把算出的标记原样回给平板——一次往返完成，
平板不需要反向拉流，也就不需要 adb 链路。
"""
import json
import urllib.error
import urllib.request

from . import config

TIMEOUT = 8.0


def _post(path, payload):
    url = f'http://127.0.0.1:{config.FINGER_PORT}{path}'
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
    url = f'http://127.0.0.1:{config.FINGER_PORT}{path}'
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except Exception as exc:
        return {'ok': False, 'error': 'algorithm-unreachable', 'message': str(exc)}


def frame(payload):
    """收一帧（JPEG base64）→ 算标记 → 回标记。"""
    return _post('/frame', payload)


def algorithm(payload):
    """启停算法。"""
    return _post('/algorithm', payload)


def status():
    """算法服务状态。"""
    return _get('/status')
