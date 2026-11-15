"""产业链价差指数：用期货主连收盘价做确定性公式计算。

链别（`--chain`）：
  polyester（默认）石化链（PTA—聚酯）：TA/PR/PF/EG/SC
  pig           生猪链：LH 生猪 / C 玉米 / M 豆粕（猪粮比与饲料成本）

口径硬规则（从旧脚本原样搬，一行公式都没动）：
  1. 价差/比值只用「同一套主连日K收盘序列」逐日对齐计算，保证历史口径一致、可算分位；
     夜盘实时价可能指向另一合约，只作参考，不混进历史序列。
  2. 主连换月会在换月当天产生价格跳变，跨品种价差会因此失真：
     对任一参与腿当日涨跌幅异常（默认 |ret| > 8%）的日期标记为「疑似换月」，
     统计分位/均值时剔除，并对外披露剔除天数。
  3. 全部单位随字段给出；计算公式随每个指标一起返回，不做黑箱。

渠道在 `guard/ports/quotes/sina.py`（主连日K + `nf_` 夜盘快照），缓存走
`guard/ports/store.py`（`market.chain` 命名空间）。以前缓存散在脚本目录 `.cache/` 下，
换个机器不知道哪份能删；现在只有一个 sqlite 文件，清了就是清了。
"""
import datetime

from guard.ports import store
from guard.ports.quotes import sina as sina_port

SCHEMA_VERSION = '1.2'
SOURCE = '新浪财经期货行情（nf_ 最新快照 + InnerFuturesNewService 主连日K）'
SCOPE = '价差/分位基于最近完整交易日的主连收盘序列；夜盘快照仅作参考，不混算'
CACHE_NS = 'market.chain'
DAILY_CACHE_TTL = 1800  # 日K一天只变一次，缓存 30 分钟足够
QUOTE_CACHE_TTL = 60

TZ = datetime.timezone(datetime.timedelta(hours=8))

# 参与品种：代码 -> 中文名（按链别选择）
LEGS_BY_CHAIN = {
    'polyester': {
        'TA': 'PTA（郑商所，主连）',
        'PR': '瓶片（郑商所，主连）',
        'PF': '短纤（郑商所，主连）',
        'EG': '乙二醇（郑商所，主连）',
        'SC': '原油（上海原油，主连）',
    },
    'pig': {
        'LH': '生猪（大商所，主连）',
        'C': '玉米（大商所，主连）',
        'M': '豆粕（大商所，主连）',
    },
}
LEGS = LEGS_BY_CHAIN['polyester']  # 默认链，向后兼容

# 单耗（吨产品/吨原料）：1 吨短纤约耗 0.855 吨 PTA；1 吨瓶片约耗 0.855 吨 PTA + 0.335 吨 MEG
PTA_PER_TON = 0.855
MEG_PER_TON = 0.335
BARREL_PER_TON = 7.33  # 原油桶/吨换算，用于无汇率口径的相对指标

ROLL_RET_THRESHOLD = 0.08  # 单腿当日涨跌幅超过该值即视为疑似换月/异动


def now_iso():
    return datetime.datetime.now(TZ).isoformat(timespec='seconds')


# ---------- 缓存与抓取 ----------

def _cached(key, ttl, produce):
    """先查缓存再抓；缓存坏了/写不进去都不影响本次结果（缓存只是加速，不是数据源）。"""
    try:
        hit = store.default_store().get(CACHE_NS, key, ttl)
    except Exception:                     # noqa: BLE001  缓存故障不该拖垮抓取
        hit = None
    if hit is not None:
        return hit
    value = produce()
    try:
        store.default_store().put(CACHE_NS, key, value)
    except Exception:                     # noqa: BLE001
        pass
    return value


def fetch_daily(symbol):
    """主连日K：返回 [{'date','close'}]，按日期升序。"""
    return _cached(f'daily:{symbol}', DAILY_CACHE_TTL,
                   lambda: sina_port.futures_daily(symbol))


def fetch_nf_quotes(symbols):
    """夜盘/最新快照：{代码: {...}}，字段口径见 `sina.futures_night`。"""
    return _cached('night', QUOTE_CACHE_TTL, lambda: sina_port.futures_night(symbols))


# ---------- 计算 ----------

def align_series(dailies):
    """按日期对齐多腿收盘价：dailies = {leg: {date: close}}，只保留所有腿都有值的日期。"""
    legs = list(dailies)
    common = set(dailies[legs[0]])
    for leg in legs[1:]:
        common &= set(dailies[leg])
    rows = {}
    for d in sorted(common):
        rows[d] = {leg: dailies[leg][d] for leg in legs}
    return rows


def suspect_dates(rows, legs, threshold=ROLL_RET_THRESHOLD):
    """换月/异动守卫：某腿当日涨跌幅超阈值即标记该日。"""
    flags = {}
    dates = sorted(rows)
    for idx in range(1, len(dates)):
        d, p = dates[idx], dates[idx - 1]
        for leg in legs:
            base = rows[p][leg]
            if not base:
                continue
            ret = abs(rows[d][leg] - base) / abs(base)
            if ret > threshold:
                flags[d] = True
                break
    return flags


def percentile(latest, values):
    if latest is None or not values:
        return None
    below = sum(1 for v in values if v <= latest)
    return round(below / len(values) * 100, 1)


def stats(series, window=250):
    """series: [(date, value)]，返回最新值、变化、分位、极值、均值。"""
    if not series:
        return None
    values = [v for _, v in series]
    latest_date, latest = series[-1]
    window_vals = values[-window:]

    def pct_change(n):
        if len(values) <= n:
            return None
        base = values[-1 - n]
        if not base:
            return None
        return round((latest - base) / abs(base) * 100, 2)

    return {
        'value': round(latest, 3),
        'valueDate': latest_date,
        'chg20Pct': pct_change(20),
        'chg60Pct': pct_change(60),
        'percentile': percentile(latest, window_vals),
        'percentileWindow': window,
        'min': round(min(window_vals), 3),
        'max': round(max(window_vals), 3),
        'mean': round(sum(window_vals) / len(window_vals), 3),
        'samples': len(window_vals),
    }


def build_indices(rows, flags, window=250, chain='polyester'):
    """按公式计算各价差/比值序列；被标记为疑似换月的日期不进入统计。"""
    dates = sorted(rows)
    out = {}

    def push(key, name, formula, unit, fn, legs, note):
        series = []
        for d in dates:
            try:
                value = fn(rows[d])
            except (KeyError, TypeError, ZeroDivisionError):
                continue
            if value is None:
                continue
            series.append((d, value))
        cleaned = [(d, v) for d, v in series if not flags.get(d)]
        st = stats(cleaned, window)
        if not st:
            return
        excluded = len(series) - len(cleaned)
        out[key] = {
            'key': key, 'name': name, 'formula': formula, 'unit': unit,
            'legs': legs, 'note': note,
            'latest': st,
            'rollSuspectDaysExcluded': excluded,
            'series': [{'date': d, 'value': round(v, 3)} for d, v in series[-120:]],
        }

    if chain == 'pig':
        push('hog_grain_ratio', '猪粮比',
             '生猪主连收盘 ÷ 玉米主连收盘',
             '比值', lambda r: r['LH'] / r['C'] if r['C'] else None, ['LH', 'C'],
             '期货主连收盘口径，对应官方猪粮比监测方向：比值越高分位代表养殖利润越好；盈亏平衡参考约 6:1')

        push('hog_feed_ratio', '猪料比',
             '生猪主连收盘 ÷ (0.7 × 玉米主连收盘 + 0.3 × 豆粕主连收盘)',
             '比值', lambda r: r['LH'] / (0.7 * r['C'] + 0.3 * r['M']), ['LH', 'C', 'M'],
             '0.7/0.3 为饲料配比近似（玉米供能、豆粕供蛋白）；比值越高分位代表养殖利润空间越好')
        return out

    push('polyester_filament_spread', '短纤加工价差',
         '短纤主连收盘 − 0.855 × PTA主连收盘',
         '元/吨', lambda r: r['PF'] - PTA_PER_TON * r['TA'], ['PF', 'TA'],
         '期货口径价差（含期现基差），不等于现金加工利润；1 吨短纤约耗 0.855 吨 PTA')

    push('bottle_chip_spread', '瓶片加工价差',
         '瓶片主连收盘 − 0.855 × PTA主连收盘 − 0.335 × 乙二醇主连收盘',
         '元/吨', lambda r: r['PR'] - PTA_PER_TON * r['TA'] - MEG_PER_TON * r['EG'], ['PR', 'TA', 'EG'],
         '期货口径价差（含期现基差）；1 吨瓶片约耗 0.855 吨 PTA + 0.335 吨乙二醇')

    push('pta_crude_ratio', 'PTA/原油比值',
         'PTA主连收盘 ÷ (原油主连收盘 × 7.33)',
         '吨/桶', lambda r: r['TA'] / (r['SC'] * BARREL_PER_TON) if r['SC'] else None, ['TA', 'SC'],
         '无量纲口径，不含汇率；比值上行表示 PTA 相对原油偏强')

    push('polyester_chain_spread', '聚酯链综合价差',
         '(短纤加工价差 + 瓶片加工价差) ÷ 2',
         '元/吨', lambda r: ((r['PF'] - PTA_PER_TON * r['TA'])
                             + (r['PR'] - PTA_PER_TON * r['TA'] - MEG_PER_TON * r['EG'])) / 2,
         ['PF', 'PR', 'TA', 'EG'],
         '短纤与瓶片两个终端价差的等权平均，代表聚酯端整体加工空间')

    # 归一化指数：以近 250 日（剔除疑似换月后）均值为 100
    for key in ('polyester_chain_spread', 'polyester_filament_spread'):
        item = out.get(key)
        if not item:
            continue
        base = item['latest']['mean']
        if not base:
            continue
        item['index100'] = {
            'baseWindow': item['latest']['percentileWindow'],
            'baseMean': base,
            'latestIndex': round(item['latest']['value'] / base * 100, 2),
            'note': '近 250 日均值为 100 的归一化指数',
        }
    return out


# ---------- 组装 ----------

def _failure(fetched_at, error, message, warnings):
    return {'schemaVersion': SCHEMA_VERSION, 'fetchedAt': fetched_at, 'ok': False,
            'error': error, 'message': message, 'warnings': warnings}


def report(chain='polyester', window=250, history=False):
    """一次完整计算；任何一条腿不可用都只降级不中断（warnings 里如实记）。"""
    chain = chain if chain in LEGS_BY_CHAIN else 'polyester'
    window = max(60, min(750, int(window)))
    legs_map = LEGS_BY_CHAIN[chain]
    fetched_at = now_iso()
    warnings = []

    dailies = {}
    for leg in legs_map:
        try:
            rows = fetch_daily(leg + '0')
            dailies[leg] = {r['date']: r['close'] for r in rows}
        except Exception as exc:                # noqa: BLE001  单腿失败不影响其它腿
            warnings.append({'code': 'LEG_UNAVAILABLE',
                             'message': f'{leg} 日K抓取失败：{exc}'})
    if not dailies:
        return _failure(fetched_at, 'NO_LEG_DATA', '所有期货腿日K均不可用', warnings)

    rows = align_series(dailies)
    if not rows:
        return _failure(fetched_at, 'NO_COMMON_DATES', '各腿没有共同交易日', warnings)

    flags = suspect_dates(rows, list(dailies))
    indices = build_indices(rows, flags, window, chain)

    quotes = {}
    try:
        quotes = fetch_nf_quotes(list(legs_map))
    except Exception as exc:                    # noqa: BLE001
        warnings.append({'code': 'NIGHT_QUOTE_UNAVAILABLE',
                         'message': f'夜盘实时快照不可用：{exc}'})

    last_date = max(rows)
    inputs = {}
    for leg, name in legs_map.items():
        q = quotes.get(leg, {})
        inputs[leg] = {
            'name': name,
            'close': rows[last_date].get(leg),
            'closeDate': last_date,
            'nightLast': q.get('last'),
            'nightDate': q.get('date'),
            'prevSettle': q.get('prevSettle'),
        }

    # 夜盘口径的实时估算（口径与历史不同，仅参考）
    live = {}
    try:
        if chain == 'pig':
            lh = inputs['LH']['nightLast']
            c = inputs['C']['nightLast']
            m = inputs['M']['nightLast']
            if lh and c:
                live['hog_grain_ratio'] = round(lh / c, 4)
            if lh and c and m:
                live['hog_feed_ratio'] = round(lh / (0.7 * c + 0.3 * m), 4)
        else:
            ta = inputs['TA']['nightLast']
            pf = inputs['PF']['nightLast']
            pr = inputs['PR']['nightLast']
            eg = inputs['EG']['nightLast']
            sc = inputs['SC']['nightLast']
            if ta and pf:
                live['polyester_filament_spread'] = round(pf - PTA_PER_TON * ta, 2)
            if ta and pr and eg:
                live['bottle_chip_spread'] = round(pr - PTA_PER_TON * ta - MEG_PER_TON * eg, 2)
            if ta and sc:
                live['pta_crude_ratio'] = round(ta / (sc * BARREL_PER_TON), 4)
    except (KeyError, TypeError, ZeroDivisionError):
        pass

    payload_indices = []
    for key, item in indices.items():
        entry = {k: v for k, v in item.items() if k != 'series'}
        if history:
            entry['series'] = item.get('series', [])
        payload_indices.append(entry)

    return {
        'schemaVersion': SCHEMA_VERSION,
        'chain': chain,
        'fetchedAt': fetched_at,
        'source': SOURCE,
        'scope': SCOPE,
        'asOf': last_date,
        'timezone': 'Asia/Shanghai',
        'inputs': inputs,
        'indices': payload_indices,
        'nightSessionEstimate': live,
        'rollGuard': {
            'thresholdPct': ROLL_RET_THRESHOLD * 100,
            'suspectDays': sum(1 for v in flags.values() if v),
            'note': '主连换月会在换月当天产生跳变；标记日已从分位/均值统计中剔除',
        },
        'warnings': warnings,
    }
