"""个股财报三大报表：利润表 / 资产负债表 / 现金流量表（东财 F10 原始行）。

数据源与业绩腿同源（`guard/services/fundamentals.py` 的最新财务摘要 + 东财 F10 三表），
各取最近 N 期（默认 8 期，最多 12 期）。东财的行字段天然带 `_YOY` 同比列，不再自己算同比。

对外只做三件事：
- `summary`：最新一期摘要（营收/净利/扣非/ROE/毛利率），字段是旧脚本对外的九个，
  **比业绩腿少一个扣非同比**——多给一个字段就改变了对外形状，所以这里显式挑，不外溢；
- `statements`：每张表按白名单挑核心行（缺列自动跳过，不猜、不用 0 填）；
- `derived`：最新一期的结构比例（毛利率/资产负债率/经营现金流净利比），纯口径计算不做评价。
"""
from guard.ports.quotes import eastmoney
from guard.services import fundamentals

# 每张报表挑选的核心行字段：东财英文键 → 中文行名。缺列自动跳过，不猜。
FIELD_LABELS = {
    'income': [
        ('TOTAL_OPERATE_INCOME', '营业总收入'),
        ('TOTAL_OPERATE_INCOME_YOY', '营收同比%'),
        ('OPERATE_COST', '营业成本'),
        ('SALE_EXPENSE', '销售费用'),
        ('MANAGE_EXPENSE', '管理费用'),
        ('RESEARCH_EXPENSE', '研发费用'),
        ('FINANCE_EXPENSE', '财务费用'),
        ('OPERATE_PROFIT', '营业利润'),
        ('TOTAL_PROFIT', '利润总额'),
        ('INCOME_TAX', '所得税'),
        ('NETPROFIT', '净利润'),
        ('PARENT_NETPROFIT', '归母净利润'),
        ('PARENT_NETPROFIT_YOY', '归母净利同比%'),
        ('DEDUCT_PARENT_NETPROFIT', '扣非净利润'),
        ('DEDUCT_PARENT_NETPROFIT_YOY', '扣非同比%'),
        ('BASIC_EPS', '基本每股收益'),
    ],
    'balance': [
        ('MONETARYFUNDS', '货币资金'),
        ('ACCOUNTS_RECE', '应收账款'),
        ('INVENTORY', '存货'),
        ('TOTAL_CURRENT_ASSETS', '流动资产合计'),
        ('FIXED_ASSET', '固定资产'),
        ('CIP', '在建工程'),
        ('INTANGIBLE_ASSET', '无形资产'),
        ('GOODWILL', '商誉'),
        ('TOTAL_ASSETS', '总资产'),
        ('TOTAL_ASSETS_YOY', '总资产同比%'),
        ('ACCOUNTS_PAYABLE', '应付账款'),
        ('SHORT_LOAN', '短期借款'),
        ('LONG_LOAN', '长期借款'),
        ('BOND_PAYABLE', '应付债券'),
        ('TOTAL_CURRENT_LIAB', '流动负债合计'),
        ('TOTAL_LIABILITIES', '总负债'),
        ('TOTAL_PARENT_EQUITY', '归母股东权益'),
        ('CONTRACT_LIAB', '合同负债'),
    ],
    'cashflow': [
        ('SALES_SERVICES', '销售商品收现金'),
        ('TOTAL_OPERATE_INFLOW', '经营流入合计'),
        ('TOTAL_OPERATE_OUTFLOW', '经营流出合计'),
        ('NETCASH_OPERATE', '经营现金流净额'),
        ('TOTAL_INVEST_OUTFLOW', '投资流出合计'),
        ('CONSTRUCT_LONG_ASSET', '购建固定资产'),
        ('NETCASH_INVEST', '投资现金流净额'),
        ('TOTAL_FINANCE_INFLOW', '筹资流入合计'),
        ('PAY_DEBT_CASH', '偿还债务'),
        ('ASSIGN_DIVIDEND_PORFIT', '分配股利利润'),
        ('NETCASH_FINANCE', '筹资现金流净额'),
        ('CCE_ADD', '现金净增加额'),
        ('END_CCE', '期末现金'),
    ],
}

REPORTS = {
    'income': ('RPT_F10_FINANCE_GINCOME', '利润表'),
    'balance': ('RPT_F10_FINANCE_GBALANCE', '资产负债表'),
    'cashflow': ('RPT_F10_FINANCE_GCASHFLOW', '现金流量表'),
}
DEFAULT_TABLES = ('income', 'balance', 'cashflow')

# 对外暴露的摘要字段（旧脚本就这九个；业绩腿另有一个扣非同比，这里不给）。
SUMMARY_FIELDS = ('reportName', 'noticeDate', 'revenueYuan', 'revenueYoyPct', 'profitYuan',
                  'profitYoyPct', 'deductProfitYuan', 'roe', 'grossMargin')

SOURCE = '东财 F10 datacenter（与 quote 估值同源，零搜索额度，无 token 依赖）'
NOTE = ('财报是已披露事实；衍生比例（毛利率/资产负债率/经营现金流净利比）为纯口径计算，'
        '单季与累计期混排需自行按 REPORT_PERIOD 口径甄别；非买卖指令')


def _num(x):
    return x if isinstance(x, (int, float)) else None


def summary(symbol):
    """最新一期摘要；取不到返回 None。字段比业绩腿少一个扣非同比（对外形状不变）。"""
    full = fundamentals.summary(symbol)
    return None if full is None else {k: full[k] for k in SUMMARY_FIELDS}


def table_rows(symbol, table, periods):
    """某张表最近 N 期的原始行。"""
    _, _, sec = fundamentals.secucode(symbol)
    report_name, _ = REPORTS[table]
    return eastmoney.securities(report_name, sec, page_size=periods)


def digest(rows, table):
    """每期只留白名单行字段（None 值不落行），保持输出紧凑。"""
    labels = FIELD_LABELS[table]
    keep = [key for key, _ in labels if rows and key in rows[0]]
    out = []
    for row in rows:
        item = {'reportPeriod': row.get('REPORT_DATE_NAME'),
                'noticeDate': str(row.get('NOTICE_DATE') or '')[:10] or None}
        for key, label in labels:
            if key not in keep:
                continue
            value = _num(row.get(key))
            if value is not None:
                item[label] = value
        out.append(item)
    return out


def derive(latest):
    """最新一期结构比例，纯口径计算不做评价。"""
    income = latest.get('income') or {}
    balance = latest.get('balance') or {}
    cash = latest.get('cashflow') or {}
    out = {}
    revenue, cost = _num(income.get('营业总收入')), _num(income.get('营业成本'))
    if revenue and cost is not None:
        out['grossMarginPct'] = round((revenue - cost) / revenue * 100, 2)
    assets, liabilities = _num(balance.get('总资产')), _num(balance.get('总负债'))
    if assets and liabilities is not None:
        out['debtRatioPct'] = round(liabilities / assets * 100, 2)
    ocf, profit = _num(cash.get('经营现金流净额')), _num(income.get('归母净利润'))
    if profit and ocf is not None:
        out['ocfToProfit'] = round(ocf / profit, 2)
    return out


def _plain(latest_income):
    parts = []
    if latest_income.get('reportPeriod'):
        revenue = _num(latest_income.get('营业总收入'))
        profit = _num(latest_income.get('归母净利润'))
        yoy = _num(latest_income.get('归母净利同比%'))
        if revenue is not None:
            parts.append(f"{latest_income['reportPeriod']}营业总收入 {revenue / 1e8:.1f} 亿")
        if profit is not None:
            parts.append('归母净利 ' + (f'{profit / 1e8:.1f} 亿（同比 {yoy:+.1f}%）'
                                        if yoy is not None else f'{profit / 1e8:.1f} 亿'))
    return '；'.join(parts) if parts else '三大报表未返回数据'


def report(symbol, periods=8, tables=None):
    """`financial.py` 的完整输出。摘要失败不拖垮报表，单张表为空标 `empty`。"""
    market, code, _ = fundamentals.secucode(symbol)
    periods = max(1, min(12, int(periods)))
    selected = [t for t in (tables or DEFAULT_TABLES) if t in REPORTS] or list(DEFAULT_TABLES)

    try:
        latest_summary = summary(symbol)
    except Exception as exc:  # noqa: BLE001 - 摘要只是附带，失败不能连累三表
        latest_summary = {'error': str(exc)[:120]}

    name, statements = None, {}
    for table in selected:
        rows = table_rows(symbol, table, periods)
        if rows and not name:
            name = rows[0].get('SECURITY_NAME_ABBR')
        statements[table] = {'reportName': REPORTS[table][1], 'unit': '元',
                             'rows': digest(rows, table)}
        if not rows:
            statements[table]['empty'] = True

    latest = {t: (statements[t]['rows'][0] if statements[t]['rows'] else {}) for t in statements}
    return {
        'ok': True,
        'symbol': f'{market}{code}',
        'name': name,
        'scope': f'最近 {periods} 期；报告期口径含单季/累计混合（东财 F10 原始口径）',
        'source': SOURCE,
        'summary': latest_summary,
        'statements': statements,
        'derived': derive(latest) if any(latest.values()) else {},
        'plain': _plain(latest.get('income') or {}),
        'note': NOTE,
    }
