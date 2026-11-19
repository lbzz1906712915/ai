"""b.ai 每日余额基线：上游不给"今日用量"，今天的消耗只能自己做差值。

为什么只能这样：api.b.ai 这个 HTTP 节点只放行推理路径与 /v1/balance，其余 /v1/* 一律 403
（2026-09-22 实测 /v1/usage、/v1/dashboard/billing/usage、/v1/log/token、/v1/user/self 等
十几个候选全是这个回包）；/v1/balance 的 data 只有 user_id / api_key_type / timestamp /
personal_balance / active_status，没有任何用量字段。所以"今天花了多少"只能是
当天最早一次余额 − 当前余额。

口径：基线把上游 data 原封不动落盘，怎么折算 credits 由 App 决定——App 读实时余额用的就是
同一套派生（QuotaDirect 里那一处），两边不许各写一份，否则个人 Key 与团队 Key 会算出两个数。
0 点那一班没跑成（Mac 睡了、代理不通、任务被停用）时，App 第一次读额度会 POST 当前余额补锚，
那时起算，回包 source=first-read 说明来源。

纪律：这里只做"每天一次余额快照 + 取当天基线"，不缓存额度页数据、不代跑额度页
（额度页仍是 App 直连，见 snapshot.provider_credentials）。

代理纪律（2026-11-03 定）：守护进程已全局 no_proxy='*' 直连（见 guard.py 入口），
本机 Clash 代理只留给 BAI 额度查询——所以这里显式建 CONNECT 隧道走 Clash，
不依赖系统代理继承，也不许别处借道。
"""
import http.client
import json
import ssl
import time
import urllib.parse

from . import config, log, util


def read_balance(timeout=25):
    """读一次 b.ai 余额回包，原样返回 data。

    出口是本机 Clash（QUOTA_PROXY_PORT）：api.b.ai 的 DNS 被污染，直连必挂，
    这里用 http.client 显式建隧道（同 bai_proxy 的走法），绕开 urllib 的
    no_proxy 豁免——守护其余出网一律直连，代理只服务这一件事。
    手机没这层代理，App 那一侧要借 quota_relay 的定向转发口——两条路互不相干。
    """
    key = config.provider_api_key('bai')
    if not key:
        return {'ok': False, 'error': '未配置 b.ai API Token'}
    host = urllib.parse.urlsplit(config.BAI_API_BASE).hostname or 'api.b.ai'
    conn = None
    try:
        conn = http.client.HTTPSConnection(
            '127.0.0.1', config.proxy_egress_port(),
            context=ssl.create_default_context(), timeout=timeout)
        conn.set_tunnel(host, 443)
        conn.connect()
        conn.request('GET', '/v1/balance', headers={'Authorization': f'Bearer {key}'})
        resp = conn.getresponse()
        payload = json.loads(resp.read().decode('utf-8'))
    except (OSError, ValueError) as exc:
        return {'ok': False, 'error': f'{type(exc).__name__}: {str(exc)[:160]}'}
    finally:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
    if not isinstance(payload, dict) or payload.get('success') is not True:
        return {'ok': False,
                'error': str((payload or {}).get('message') or '余额回包不是成功态')[:160]}
    data = payload.get('data')
    if not isinstance(data, dict):
        return {'ok': False, 'error': '余额回包里没有 data'}
    return {'ok': True, 'data': data}


def _state():
    state = util.read_json_file(config.BAI_BASELINE_FILE)
    return state if isinstance(state, dict) else {}


def _clock(at):
    try:
        return time.strftime('%H:%M', time.localtime(float(at)))
    except (TypeError, ValueError):
        return '?'


def anchored_today():
    """今天是否已经有基线（只读本地文件，定时任务列表用它回显"今日已交差"）。"""
    return _state().get('date') == util.today_local()


def baseline():
    """取当天基线：今天还没有基线时 date/credits 都是 null（App 那边就不显示今日消耗）。"""
    state = _state()
    if state.get('date') != util.today_local():
        return {'ok': True, 'date': None, 'at': None, 'source': None,
                'credits': None, 'data': None}
    return {'ok': True, 'date': state['date'], 'at': state.get('at'),
            'source': state.get('source'), 'credits': state.get('credits'),
            'data': state.get('data')}


def anchor_from_app(credits):
    """0 点那班没跑成时，App 读到余额顺手补锚。

    当天已经有基线就原样回它：基线的定义是"当天最早一次余额"，晚到的值不能覆盖更早的，
    否则今日消耗会被算少。credits 非法或没给时也回现有基线，不编数。
    """
    cur = baseline()
    if cur['date'] is not None or not isinstance(credits, (int, float)) or isinstance(credits, bool):
        return cur
    util.write_json_file(config.BAI_BASELINE_FILE,
                         {'date': util.today_local(), 'at': time.time(),
                          'source': 'first-read', 'credits': int(credits), 'data': None})
    return baseline()


def snapshot(logger=None):
    """定时任务本体（每天 0 点）：读一次余额记成今天的基线。

    当天已有基线就不动它，回"已存在"按成功处理（与签到类"今日已签到"同口径）；
    读不到余额算失败，由排班按 retry_in 补跑。
    """
    state = _state()
    today = util.today_local()
    if state.get('date') == today:
        return {'ok': True, 'skipped': True, 'credits': state.get('credits'),
                'result': f"今日基线已存在（{_clock(state.get('at'))} 记的，来源 {state.get('source')}）"}
    r = read_balance()
    if not r.get('ok'):
        (logger or log.get_logger()).warning(f'b.ai 余额快照失败：{r.get("error")}')
        return {'ok': False, 'result': f"余额读取失败：{r.get('error')}"}
    data = r['data']
    credits = data.get('personal_balance')
    util.write_json_file(config.BAI_BASELINE_FILE,
                         {'date': today, 'at': time.time(), 'source': 'snapshot',
                          'credits': credits if isinstance(credits, (int, float)) else None,
                          'data': data})
    (logger or log.get_logger()).info(f'b.ai 每日基线已记：{credits} Credits（{today}）')
    return {'ok': True, 'credits': credits, 'result': f"基线已记：{credits} Credits"}
