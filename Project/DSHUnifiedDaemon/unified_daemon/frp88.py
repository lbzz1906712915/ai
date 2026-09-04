"""88FRP 面板（https://88frp.com/）：登录、签到与流量额度查询。

本模块只负责面板业务逻辑；所有能力通过守护程序 HTTP 控制面暴露，
不对外提供任何直接调用入口。
"""
import json
import time
import urllib.error
import urllib.request

from . import config, log, runtime, util


def panel_account():
    data = util.read_json_file(config.PANEL_ACCOUNT_FILE)
    if not isinstance(data, dict):
        return None, None
    return data.get('username'), data.get('password')


def panel_login():
    username, password = panel_account()
    if not username or not password:
        return None, '88FRP 面板账号未配置'
    body = json.dumps({'username': username, 'password': password}).encode()
    req = urllib.request.Request(config.PANEL_BASE + '/auth/login', data=body, method='POST',
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode())
        token = (payload.get('data') or {}).get('token')
        if not token:
            return None, '面板登录响应缺少 token'
        config.PANEL_AUTH['token'] = token
        return token, None
    except Exception as exc:
        return None, f'面板登录失败：{exc}'


def panel_call(path, method='GET', data=None):
    token = config.PANEL_AUTH.get('token') or panel_login()[0]
    if not token:
        return None, '88FRP 面板账号未配置'
    for attempt in (0, 1):
        headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(config.PANEL_BASE + path, method=method, data=data,
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode()), None
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 0:
                config.PANEL_AUTH['token'] = None
                token = panel_login()[0]
                if not token:
                    return None, '面板登录失败'
                continue
            # 面板对重复签到等场景会回 4xx，但响应体仍是正常 JSON（如"今日已签到"），
            # 读出来按正常响应返回，由调用方按 success/message 判断语义。
            try:
                return json.loads(exc.read().decode()), None
            except Exception:
                return None, f'面板请求失败：HTTP {exc.code}'
        except Exception as exc:
            return None, f'面板请求失败：{exc}'
    return None, '面板请求失败'


def tunnel_quota():
    if not all(panel_account()):
        return {'ok': False, 'configured': False, 'error': '88FRP 面板账号未配置'}
    sub_payload, err = panel_call('/subscriptions/mine')
    if err:
        return {'ok': False, 'configured': True, 'error': err}
    subs = (sub_payload or {}).get('data')
    if isinstance(subs, dict):
        subs = [subs]
    sub = (subs or [{}])[0]
    # 套餐是永久的：traffic_limit_gb 是套餐给的总量，无月度重置；签到送的进赠送余额。
    user_payload, _ = panel_call('/users/mine')
    right = (((user_payload or {}).get('data') or {}).get('valueAddedRight')) or {}
    last_sign_in = str(right.get('lastSignInTime') or '')
    # lastSignInTime 是北京时间的裸时间却带 Z 后缀，取日期段与本地当天比对即可。
    signed_today = last_sign_in[:10] == util.today_local()
    if not signed_today:
        state = util.read_json_file(config.CHECKIN_STATE_FILE)
        if isinstance(state, dict):
            signed_today = state.get('date') == util.today_local()
    try:
        gift = float(right.get('giftTraffic') or 0)
    except (TypeError, ValueError):
        gift = 0.0
    return {'ok': True, 'configured': True, 'signedInToday': signed_today,
            'giftTrafficGb': gift, 'subscription': sub}


def tunnel_redeem_gift():
    """把签到赠送流量按账面余额一次性兑换进套餐（等价官网"赠送转套餐"按钮）。

    兑换后 giftTraffic 归零、套餐 traffic_limit_gb 相应增大；无赠送余额时是安全空操作。
    """
    user_payload, err = panel_call('/users/mine')
    if err:
        return {'ok': False, 'error': err}
    right = (((user_payload or {}).get('data') or {}).get('valueAddedRight')) or {}
    try:
        gift = float(right.get('giftTraffic') or 0)
    except (TypeError, ValueError):
        gift = 0.0
    if gift <= 0:
        return {'ok': True, 'redeemed': False, 'message': '没有可兑换的赠送流量'}
    sub_payload, err = panel_call('/subscriptions/mine')
    if err:
        return {'ok': False, 'error': err}
    subs = (sub_payload or {}).get('data')
    if isinstance(subs, dict):
        subs = [subs]
    sub_id = ((subs or [{}])[0]).get('id')
    if sub_id is None:
        return {'ok': False, 'error': '未找到套餐订阅，无法兑换'}
    body = json.dumps({'subscriptionId': sub_id, 'trafficValue': gift}).encode()
    payload, err = panel_call('/subscriptions/redeem-gift-traffic', method='POST', data=body)
    if err:
        return {'ok': False, 'error': err}
    data = payload if isinstance(payload, dict) else {}
    inner = data.get('data') or {}
    if data.get('success') is True:
        return {'ok': True, 'redeemed': True, 'addedTrafficGb': inner.get('addedTraffic'),
                'remainingGiftTrafficGb': inner.get('remainingGiftTraffic')}
    return {'ok': False, 'error': str(data.get('message') or data.get('msg') or '兑换失败'), 'raw': data}


def tunnel_checkin():
    if not all(panel_account()):
        return {'ok': False, 'configured': False, 'error': '88FRP 面板账号未配置'}
    payload, err = panel_call('/domain/value-added-rights/signIn', method='POST')
    if err:
        return {'ok': False, 'configured': True, 'error': err}
    data = payload if isinstance(payload, dict) else {}
    message = str(data.get('message') or data.get('msg') or '')
    if message.lower() == 'success':
        message = '签到成功'
    signed = data.get('success') is True or '已签到' in message
    if signed:
        util.write_json_file(config.CHECKIN_STATE_FILE,
                             {'date': util.today_local(), 'at': util.now_iso_utc()})
    result = {'ok': True, 'configured': True, 'signed': signed, 'message': message or '签到完成', 'raw': data}
    # 签到到手（含"今日已签到"补跑）后，把赠送流量自动兑换进套餐；失败不挡签到结果。
    if signed:
        result['redeem'] = tunnel_redeem_gift()
    return result


def checkin_loop():
    logger = log.get_logger()
    # 88FRP 每日自动签到：每天本地 0 点后触发；守护程序中途重启时若当天还没签，
    # 启动即补签（面板对重复签到返回"今日已签到"，不会重复领奖）。失败 10 分钟后重试。
    while not runtime.STOPPING:
        try:
            state_date = ''
            state = util.read_json_file(config.CHECKIN_STATE_FILE)
            if isinstance(state, dict):
                state_date = state.get('date', '')
            if state_date == util.today_local():
                time.sleep(util.seconds_until_midnight() + 60)
                continue
            result = tunnel_checkin()
            logger.info(f"88FRP 自动签到：{result.get('message') or result.get('error')}")
            if result.get('signed'):
                continue
            # 未配置账号时 1 小时后再看，其他失败 10 分钟重试。
            time.sleep(3600 if result.get('configured') is False else 600)
        except Exception as exc:
            logger.error(f"88FRP 自动签到异常：{exc}")
            time.sleep(600)
