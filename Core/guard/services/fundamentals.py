"""个股业绩腿：东财 F10 财务摘要 → 确定性评分 [-1, 1]。

数据源是东财 F10 财务摘要（最新报告期营收/净利及同比），与估值份额同源、零搜索额度。

评分口径（原样搬过来，一个字没改）：**净利方向定腿**——当期亏损直接 -1；盈利则按净利同比
增速分档（≥100% 满格 1.0，每档 0.25）；营收同比只做 ±0.25 的辅助修正。这个分数进入个股综合
评级，占 20% 权重；ETF 没有公司业绩，不接这条腿。

同一份摘要还被 `financial.py`（三大报表）用来当"最新一期"那一行，所以取数与字段映射只在这里
写一次，别处按需挑字段。
"""
from guard.ports.quotes import eastmoney
from guard.services.quotes import norm

REPORT = 'RPT_F10_FINANCE_MAINFINADATA'

NOTE = ('业绩腿=净利方向定腿(亏损=-1/盈利按同比增速分档)+营收同比±0.25辅助；'
        '进入综合评级个股20%权重，ETF无公司业绩不接此腿；非买卖指令')


def _num(x):
    return x if isinstance(x, (int, float)) else None


def secucode(symbol):
    """`600519` / `sh600519` → `600519.SH`。北交所是 `.BJ`，其余默认深市。"""
    market, code = norm(symbol)
    suffix = {'sh': 'SH', 'bj': 'BJ'}.get(market, 'SZ')
    return market, code, f'{code}.{suffix}'


def latest_row(symbol):
    """最新报告期的财务摘要原始行；没有数据返回 None。"""
    _, _, sec = secucode(symbol)
    rows = eastmoney.securities(REPORT, sec, page_size=1)
    return rows[0] if rows else None


def summary(symbol):
    """最新报告期的标准摘要（营收/净利/扣非/ROE/毛利率 + 报告期与披露日）。

    字段名是旧脚本对外用的那几个（xxxYuan / xxxPct），下游的评分与报表都用它，
    别处再映射一遍就会出现"两个地方同一份数据字段不同名"。
    """
    row = latest_row(symbol)
    if not row:
        return None
    return {
        'reportName': row.get('REPORT_DATE_NAME'),
        'noticeDate': str(row.get('NOTICE_DATE') or '')[:10],
        'revenueYuan': _num(row.get('TOTALOPERATEREVE')),
        'revenueYoyPct': _num(row.get('TOTALOPERATEREVETZ')),
        'profitYuan': _num(row.get('PARENTNETPROFIT')),
        'profitYoyPct': _num(row.get('PARENTNETPROFITTZ')),
        'deductProfitYuan': _num(row.get('KCFJCXSYJLR')),
        'deductProfitYoyPct': _num(row.get('KCFJCXSYJLRTZ')),
        'roe': _num(row.get('ROEJQ')),
        'grossMargin': _num(row.get('XSMLL')),
    }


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


def _plain(report_name, profit, profit_yoy):
    """一句话描述，给报告正文用：亏损必须说明"亏损"，盈利给同比。"""
    yi = 1e8
    if profit is None:
        return f'{report_name}归母净利未披露'
    if profit < 0:
        if profit_yoy is not None:
            return f'{report_name}归母净利 {profit / yi:.1f} 亿元（亏损，同比 {profit_yoy:+.1f}%）'
        return f'{report_name}归母净利 {profit / yi:.1f} 亿元（亏损）'
    tail = f'（同比 {profit_yoy:+.1f}%）' if profit_yoy is not None else ''
    return f'{report_name}归母净利 {profit / yi:.1f} 亿元{tail}'


class NoFinancialData(LookupError):
    """东财 F10 没返回这家公司的财务摘要。"""


def report(symbol):
    """`fundamental.py` 的完整输出（评分 + 一句话 + 原始量）。"""
    row = latest_row(symbol)
    if not row:
        raise NoFinancialData('东财F10财务摘要未返回数据')
    profit = _num(row.get('PARENTNETPROFIT'))
    profit_yoy = _num(row.get('PARENTNETPROFITTZ'))
    revenue_yoy = _num(row.get('TOTALOPERATEREVETZ'))
    return {
        'ok': True,
        'symbol': symbol,
        'reportName': row.get('REPORT_DATE_NAME'),
        'noticeDate': str(row.get('NOTICE_DATE') or '')[:10],
        'data': {
            'revenueYuan': _num(row.get('TOTALOPERATEREVE')),
            'revenueYoyPct': revenue_yoy,
            'profitYuan': profit,
            'profitYoyPct': profit_yoy,
            'deductProfitYuan': _num(row.get('KCFJCXSYJLR')),
            'deductProfitYoyPct': _num(row.get('KCFJCXSYJLRTZ')),
            'roe': _num(row.get('ROEJQ')),
            'grossMargin': _num(row.get('XSMLL')),
        },
        'score': score_profit(profit, profit_yoy, revenue_yoy),
        'plain': _plain(row.get('REPORT_DATE_NAME'), profit, profit_yoy),
        'note': NOTE,
    }
