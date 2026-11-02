"""个股基本面业绩腿：东财 F10 财务摘要（最新报告期营收/净利及同比）→ 确定性评分 [-1,1]。

数据源：东财数据中心 RPT_F10_FINANCE_MAINFINADATA（与 quote.py 估值同源东财，字段已交叉验证）。
口径：净利方向定腿（当期亏损 = -1，盈利按净利同比增速分档），营收同比作 ±0.25 辅助修正；
    评分进入 stock_report_core 综合评级（个股 20% 权重；ETF 无公司业绩，不接此腿）。

调用：python3 fundamental.py <6位代码或带市场前缀>  → 仅供 stock_report_core 内部调用
输出 JSON：{ok, reportName, noticeDate, data, score, plain, note}
"""
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from quote import norm, http_get  # noqa: E402


def fetch(symbol):
    mkt, code = norm(symbol)
    suffix = 'SH' if mkt == 'sh' else ('BJ' if mkt == 'bj' else 'SZ')
    secucode = f'{code}.{suffix}'
    url = ('https://datacenter.eastmoney.com/securities/api/data/v1/get'
           '?reportName=RPT_F10_FINANCE_MAINFINADATA&columns=ALL'
           '&filter=(SECUCODE%3D%22' + secucode + '%22)'
           '&pageNumber=1&pageSize=1&sortTypes=-1&sortColumns=REPORT_DATE')
    j = json.loads(http_get(url))
    rows = (j.get('result') or {}).get('data') or []
    return rows[0] if rows else None


def _num(x):
    return x if isinstance(x, (int, float)) else None


def score_profit(profit, profit_yoy, revenue_yoy=None):
    """净利方向定腿：亏损=-1；盈利按净利同比增速分档；营收同比 ±0.25 辅助。"""
    if profit is None:
        return None
    if profit < 0:
        s = -1.0
    elif profit_yoy is None:
        s = 0.25
    elif profit_yoy >= 100:
        s = 1.0
    elif profit_yoy >= 50:
        s = 0.75
    elif profit_yoy >= 20:
        s = 0.5
    elif profit_yoy >= 0:
        s = 0.25
    elif profit_yoy >= -30:
        s = 0.0
    else:
        s = -0.5
    if revenue_yoy is not None:
        if revenue_yoy >= 10:
            s += 0.25
        elif revenue_yoy <= -10:
            s -= 0.25
    return round(max(-1.0, min(1.0, s)), 3)


def main():
    if len(sys.argv) < 2:
        print(json.dumps({'ok': False, 'error': 'USAGE',
                          'message': 'fundamental.py <代码>'}, ensure_ascii=False))
        sys.exit(2)
    symbol = sys.argv[1]
    try:
        row = fetch(symbol)
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': 'FETCH_FAILED',
                          'message': str(exc)[:200]}, ensure_ascii=False))
        return
    if not row:
        print(json.dumps({'ok': False, 'error': 'NO_DATA',
                          'message': '东财F10财务摘要未返回数据'}, ensure_ascii=False))
        return
    profit = _num(row.get('PARENTNETPROFIT'))
    profit_yoy = _num(row.get('PARENTNETPROFITTZ'))
    revenue_yoy = _num(row.get('TOTALOPERATEREVETZ'))
    revenue = _num(row.get('TOTALOPERATEREVE'))
    score = score_profit(profit, profit_yoy, revenue_yoy)
    yi = 1e8
    if profit is not None and profit < 0:
        plain = f'{row.get("REPORT_DATE_NAME")}归母净利 {profit / yi:.1f} 亿元（亏损，同比 {profit_yoy:+.1f}%）' \
            if profit_yoy is not None else \
            f'{row.get("REPORT_DATE_NAME")}归母净利 {profit / yi:.1f} 亿元（亏损）'
    else:
        plain = (f'{row.get("REPORT_DATE_NAME")}归母净利 {profit / yi:.1f} 亿元'
                 + (f'（同比 {profit_yoy:+.1f}%）' if profit_yoy is not None else ''))
    out = {
        'ok': True,
        'symbol': symbol,
        'reportName': row.get('REPORT_DATE_NAME'),
        'noticeDate': str(row.get('NOTICE_DATE') or '')[:10],
        'data': {
            'revenueYuan': revenue,
            'revenueYoyPct': revenue_yoy,
            'profitYuan': profit,
            'profitYoyPct': profit_yoy,
            'deductProfitYuan': _num(row.get('KCFJCXSYJLR')),
            'deductProfitYoyPct': _num(row.get('KCFJCXSYJLRTZ')),
            'roe': _num(row.get('ROEJQ')),
            'grossMargin': _num(row.get('XSMLL')),
        },
        'score': score,
        'plain': plain,
        'note': '业绩腿=净利方向定腿(亏损=-1/盈利按同比增速分档)+营收同比±0.25辅助；'
                '进入综合评级个股20%权重，ETF无公司业绩不接此腿；非买卖指令',
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()