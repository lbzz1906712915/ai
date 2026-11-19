"""国际趋势参考指数：境外指数日K + 商品主连日K 的确定性分位/方向计算。

输出 `indices[]` 的字段（key/label/latest.percentile/latest.chg20Pct）与 chain_spread 的
indices 块一致，`stock_report_core` 的外部参照评分直接接这个 shape，所以字段名不许改。

口径（原样搬，一个字没动）：
- 分位 = 收盘价在最近窗口收盘序列里的位置（越高趋势越强，动人口径、非成本口径）；
- 主连换月跳变（|日收益| > 15%）的当日收盘不进统计序列——否则换月当天十几个点的价差
  会被当成"趋势突破"；
- 窗口夹在 60–500 根；不足 60 根不给分位、只报"数据不足"（数据不够算出来的分位没有意义）；
- 输出是趋势状态，不是买卖指令。
"""
from guard.ports.quotes import eastmoney, sina

KEYS = {
    'nasdaq': {'label': '纳斯达克', 'secid': '100.NDX'},
    'hstech': {'label': '恒生科技', 'secid': '124.HSTECH'},
    'sox': {'label': '费城半导体', 'dc': 'EMI00055562'},
    'lithium': {'label': '碳酸锂主连', 'sina': 'lc0'},
    'aluminum': {'label': '沪铝主连', 'sina': 'al0'},
    # 郑煤（ZC）期货 2022 年底后无新挂牌合约，新浪主连序列停更于 2022-12-30；
    # 实测 akshare/东财/卓创/CCTD 均无可用动力煤现货接口，退回郑煤主连并在 label 注明，
    # 输出带 lastDate 如实反映数据截止日。
    'coal': {'label': '动力煤（郑煤主连·2022-12停更）', 'sina': 'zc0'},
}

NOTE = '分位=收盘价在窗口内位置，越高趋势越强（动人口径）；主连换月跳变已剔除；非买卖指令'

DEFAULT_WINDOW = 250
WINDOW_MIN = 60
WINDOW_MAX = 500
MIN_BARS = 60
ROLL_RATE = 0.15


def drop_roll(closes, roll_rate=ROLL_RATE):
    """主连换月/异常跳变剔除：|日收益| > roll_rate 的当日收盘不进统计序列。"""
    out = [closes[0]]
    for prev, cur in zip(closes, closes[1:]):
        if prev > 0 and abs(cur / prev - 1) > roll_rate:
            continue
        out.append(cur)
    return out


def percentile(series, value):
    return round(100.0 * sum(1 for x in series if x < value) / len(series), 1)


def _closes(key):
    """按渠道取收盘序列，顺带返回主连的最后一个交易日（指数没有这个字段）。"""
    meta = KEYS[key]
    if 'secid' in meta:
        return [row['close'] for row in eastmoney.kline(meta['secid'], n=WINDOW_MAX)], None
    if 'dc' in meta:
        return [value for _, value in eastmoney.industry_index(meta['dc'])], None
    rows = sina.futures_daily(meta['sina'])
    return drop_roll([row['close'] for row in rows]), (rows[-1]['date'] if rows else None)


def build_index(key, window=DEFAULT_WINDOW):
    """单个参照键的趋势状态；不足 60 根返回带 `error` 的条目（不抛异常）。"""
    meta = KEYS[key]
    closes, last_date = _closes(key)
    if len(closes) < MIN_BARS:
        return {'key': key, 'label': meta['label'],
                'error': f'数据不足（{len(closes)}<{MIN_BARS} 根）'}
    seg = closes[-window:]
    latest = seg[-1]
    chg20 = round((latest / seg[-21] - 1) * 100, 2) if len(seg) >= 21 else None
    out = {
        'key': key, 'label': meta['label'],
        'latest': {'value': round(latest, 2), 'percentile': percentile(seg, latest),
                   'chg20Pct': chg20},
        'window': len(seg),
    }
    if last_date:
        out['lastDate'] = last_date
    return out


def report(keys, window=DEFAULT_WINDOW):
    """`external_trend.py --keys a,b,c` 的完整输出。

    单个键抓取失败不拖垮整批：进 `warnings`（`EXTERNAL_<KEY>_FAILED`），其余照算。
    未知键也进 warnings，不静默忽略——否则少一个参照腿没人会发现。
    """
    window = max(WINDOW_MIN, min(WINDOW_MAX, int(window)))
    indices, warnings = [], []
    for key in [k.strip() for k in keys if k.strip()]:
        if key not in KEYS:
            warnings.append({'code': 'UNKNOWN_KEY', 'message': f'未知外部参照键：{key}'})
            continue
        try:
            indices.append(build_index(key, window))
        except Exception as exc:  # noqa: BLE001 - 单键失败只降级这一条
            warnings.append({'code': f'EXTERNAL_{key.upper()}_FAILED',
                             'message': str(exc)[:200]})
    return {'ok': bool(indices), 'schemaVersion': '1.0', 'window': window,
            'indices': indices, 'note': NOTE, 'warnings': warnings}
