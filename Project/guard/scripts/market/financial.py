#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个股财报三大报表：东财 F10 datacenter（利润表/资产负债表/现金流量表）+ 财务摘要。

数据源：东财数据中心 RPT_F10_FINANCE_GINCOME / GBALANCE / GCASHFLOW 全量行字段，
    与 quote.py / fundamental.py 同源（零搜索额度），三大报表各取最近 N 期（默认 8 期）。
    东财 F10 行字段天然带 _YOY 同比列，资产负债表还可求关键结构比例。

调用：python3 financial.py <6位代码或带市场前缀> [--periods N] [--tables income,balance,cashflow]
    对外统一走 http://127.0.0.1:8888/v1/market?kind=financial，本脚本仅供工具服务内部运行。
输出 JSON：{ok, symbol, name, summary, statements, derived, plain, note}
"""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from quote import http_get, norm  # noqa: E402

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


def _num(x):
    return x if isinstance(x, (int, float)) else None


def fetch_summary(code):
    """最新报告期财务摘要；同口径字段直接复用 fundamental.py 的取数与命名。"""
    import fundamental
    # fundamental.fetch 内部自行推断市场，只传 6 位纯代码
    row = fundamental.fetch(code)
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
        'roe': _num(row.get('ROEJQ')),
        'grossMargin': _num(row.get('XSMLL')),
    }


def fetch_table(secucode, table, periods):
    report_name, _ = REPORTS[table]
    url = ('https://datacenter.eastmoney.com/securities/api/data/v1/get'
           '?reportName=' + report_name + '&columns=ALL'
           '&filter=(SECUCODE%3D%22' + quote(secucode) + '%22)'
           f'&pageNumber=1&pageSize={periods}&sortTypes=-1&sortColumns=REPORT_DATE')
    j = json.loads(http_get(url))
    return (j.get('result') or {}).get('data') or []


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
            v = _num(row.get(key))
            if v is not None:
                item[label] = v
        out.append(item)
    return out


def derive(latest):
    """最新一期结构比例，纯口径计算不做评价。"""
    income, balance, cash = latest.get('income') or {}, latest.get('balance') or {}, latest.get('cashflow') or {}
    out = {}
    rev, cost = _num(income.get('营业总收入')), _num(income.get('营业成本'))
    if rev and cost is not None:
        out['grossMarginPct'] = round((rev - cost) / rev * 100, 2)
    assets, liab = _num(balance.get('总资产')), _num(balance.get('总负债'))
    if assets and liab is not None:
        out['debtRatioPct'] = round(liab / assets * 100, 2)
    ocf, profit = _num(cash.get('经营现金流净额')), _num(income.get('归母净利润'))
    if profit and ocf is not None:
        out['ocfToProfit'] = round(ocf / profit, 2)
    return out


def main():
    parser = argparse.ArgumentParser(description='个股财报三大报表（东财 F10）')
    parser.add_argument('symbol')
    parser.add_argument('--periods', type=int, default=8)
    parser.add_argument('--tables', default='income,balance,cashflow')
    args = parser.parse_args()

    mkt, code = norm(args.symbol)
    suffix = {'sh': 'SH', 'bj': 'BJ'}.get(mkt, 'SZ')
    secucode = f'{code}.{suffix}'
    periods = max(1, min(12, args.periods))
    tables = [t.strip() for t in args.tables.split(',') if t.strip() in REPORTS] or ['income', 'balance', 'cashflow']

    name, summary, statements = None, None, {}
    try:
        summary = fetch_summary(code)
    except Exception as exc:  # 摘要失败不拖垮报表
        summary = {'error': str(exc)[:120]}
    for table in tables:
        rows = fetch_table(secucode, table, periods)
        if rows:
            name = rows[0].get('SECURITY_NAME_ABBR') or name
        statements[table] = {'reportName': REPORTS[table][1], 'unit': '元', 'rows': digest(rows, table)}
        if not rows:
            statements[table]['empty'] = True

    if name is None and isinstance(summary, dict):
        name = summary.get('name')
    latest = {t: (statements[t]['rows'][0] if statements[t]['rows'] else {}) for t in statements}
    derived = derive(latest) if any(latest.values()) else {}

    first = latest.get('income') or {}
    parts = []
    if first.get('reportPeriod'):
        rev = _num(first.get('营业总收入'))
        profit = _num(first.get('归母净利润'))
        yoy = _num(first.get('归母净利同比%'))
        if rev is not None:
            parts.append(f"{first['reportPeriod']}营业总收入 {rev / 1e8:.1f} 亿")
        if profit is not None:
            parts.append('归母净利 ' + (f'{profit / 1e8:.1f} 亿（同比 {yoy:+.1f}%）' if yoy is not None
                                        else f'{profit / 1e8:.1f} 亿'))
    plain = '；'.join(parts) if parts else '三大报表未返回数据'

    print(json.dumps({
        'ok': True,
        'symbol': f'{mkt}{code}',
        'name': name,
        'scope': f'最近 {periods} 期；报告期口径含单季/累计混合（东财 F10 原始口径）',
        'source': '东财 F10 datacenter（与 quote 估值同源，零搜索额度，无 token 依赖）',
        'summary': summary,
        'statements': statements,
        'derived': derived,
        'plain': plain,
        'note': '财报是已披露事实；衍生比例（毛利率/资产负债率/经营现金流净利比）为纯口径计算，'
                '单季与累计期混排需自行按 REPORT_PERIOD 口径甄别；非买卖指令',
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
