"""国际趋势参考指数：境外指数（东财日K）+ 商品主连（新浪日K）的确定性分位/方向计算。

输出 schema 与 chain_spread 的 indices 块一致（key/label/latest.percentile/latest.chg20Pct），
可直接接入 stock_report_core 的外部参照评分。
口径：分位=收盘价在最近窗口收盘序列中的位置（越高趋势越强，动人口径、非成本口径）；
主连合约换月跳变（|日收益|>15%）剔除后再统计；输出是趋势状态，不是买卖指令。
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from quote import http_get  # noqa: E402
from chain_spread import fetch_daily  # noqa: E402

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


def _em_closes(secid, n):
    beg = (datetime.date.today() - datetime.timedelta(days=int(n * 1.6) + 40)).strftime('%Y%m%d')
    end = datetime.date.today().strftime('%Y%m%d')
    url = (f'https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={secid}'
           f'&fields1=f1,f2,f3&fields2=f51,f53&klt=101&fqt=1&beg={beg}&end={end}')
    j = json.loads(http_get(url)).get('data') or {}
    return [float(k.split(',')[1]) for k in (j.get('klines') or [])]


def _sina_closes(symbol):
    return [(r['date'], r['close']) for r in fetch_daily(symbol)
            if isinstance(r.get('close'), (int, float))]


def _dc_closes(indicator_id):
    """东财数据中心行业指数日收盘序列（如费城半导体 SOX）：单页 500 行，按日期去重升序。"""
    import urllib.parse
    url = ('https://datacenter-web.eastmoney.com/api/data/v1/get?' + urllib.parse.urlencode({
        'reportName': 'RPT_INDUSTRY_INDEX', 'columns': 'REPORT_DATE,INDICATOR_VALUE',
        'filter': f'(INDICATOR_ID="{indicator_id}")', 'source': 'WEB', 'client': 'WEB',
        'pageNumber': '1', 'pageSize': '500', 'sortColumns': 'REPORT_DATE', 'sortTypes': '-1'}))
    j = json.loads(http_get(url)).get('result') or {}
    seen, pairs = set(), []
    for r in j.get('data') or []:
        day = str(r.get('REPORT_DATE', ''))[:10]
        v = r.get('INDICATOR_VALUE')
        if day and day not in seen and isinstance(v, (int, float)):
            seen.add(day)
            pairs.append((day, float(v)))
    return [v for _, v in sorted(pairs)]


def _drop_roll(closes, roll_pct=0.15):
    """主连换月/异常跳变剔除：|日收益|>roll_pct 的当日收盘不进统计序列。"""
    out = [closes[0]]
    for prev, cur in zip(closes, closes[1:]):
        if prev > 0 and abs(cur / prev - 1) > roll_pct:
            continue
        out.append(cur)
    return out


def _percentile(series, value):
    return round(100.0 * sum(1 for x in series if x < value) / len(series), 1)


def build_index(key, window):
    meta = KEYS[key]
    last_date = None
    if 'secid' in meta:
        closes = _em_closes(meta['secid'], window)
    elif 'dc' in meta:
        closes = _dc_closes(meta['dc'])
    else:
        pairs = _sina_closes(meta['sina'])
        last_date = pairs[-1][0] if pairs else None
        closes = _drop_roll([c for _, c in pairs])
    if len(closes) < 60:
        return {'key': key, 'label': meta['label'], 'error': f'数据不足（{len(closes)}<60 根）'}
    seg = closes[-window:]
    latest = seg[-1]
    chg20 = round((latest / seg[-21] - 1) * 100, 2) if len(seg) >= 21 else None
    out = {
        'key': key, 'label': meta['label'],
        'latest': {'value': round(latest, 2), 'percentile': _percentile(seg, latest), 'chg20Pct': chg20},
        'window': len(seg),
    }
    if last_date:
        out['lastDate'] = last_date
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--keys', required=True, help='逗号分隔：nasdaq,hstech,sox,lithium,aluminum,coal')
    ap.add_argument('--window', type=int, default=250)
    args = ap.parse_args()
    window = max(60, min(500, args.window))
    indices, warnings = [], []
    for key in [k.strip() for k in args.keys.split(',') if k.strip()]:
        if key not in KEYS:
            warnings.append({'code': 'UNKNOWN_KEY', 'message': f'未知外部参照键：{key}'})
            continue
        try:
            indices.append(build_index(key, window))
        except Exception as exc:
            warnings.append({'code': f'EXTERNAL_{key.upper()}_FAILED', 'message': str(exc)[:200]})
    out = {'ok': bool(indices), 'schemaVersion': '1.0', 'window': window, 'indices': indices,
           'note': '分位=收盘价在窗口内位置，越高趋势越强（动人口径）；主连换月跳变已剔除；非买卖指令',
           'warnings': warnings}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()
