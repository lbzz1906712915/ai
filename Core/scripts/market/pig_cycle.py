"""猪周期观察（牧原专用，确定性事实段，不参与评级）：
1) 生猪期货期限结构：新浪对在册的奇数月 LH 合约取最新价，
   近月 vs 远月价差 = 期货市场对未来供需的预期（远月升水=预期收紧/涨价）。
2) 牧原月度销售简报：巨潮公告里最近的「销售简报」PDF，正则抽取
   销售量（万头）/销售收入（亿元）/均价（元/kg），均价对比近月期货价。

输出 JSON：{'ok','termStructure':{...},'salesBrief':{...},'warnings':[...]}
用法：python3 pig_cycle.py [--code 002714]；守护链路经 stock_report_core 调用。
"""
import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import announcement  # noqa: E402

UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://finance.sina.com.cn'}
TMP_DIR = os.path.expanduser('~/AI/.tmp')


def _sina_month_quotes(months):
    """months: ['2611','2701',...] 返回 {code: (last, volume, oi, date)}"""
    url = 'https://hq.sinajs.cn/list=' + ','.join('nf_LH' + m for m in months)
    req = urllib.request.Request(url, headers=UA)
    raw = urllib.request.urlopen(req, timeout=10).read().decode('gbk', 'ignore')
    out = {}
    for m in re.finditer(r'_nf_LH(\d+)="([^"]*)"', raw):
        code, body = m.group(1), m.group(2)
        f = body.split(',')
        if len(f) < 18 or not f[0]:
            continue
        try:
            last, vol, oi = float(f[8]), float(f[13]), float(f[14])
        except ValueError:
            continue
        out[code] = (last, vol, oi, f[17])
    return out


def term_structure(today_ym):
    """从今天起向后 24 个月的奇数月（01/03/05/07/09/11）探测在册合约。"""
    y, mo = int(today_ym[:2]), int(today_ym[2:])
    months = []
    for k in range(24):
        t = mo + k
        yy, mm = (y + (t - 1) // 12), (t - 1) % 12 + 1
        if mm % 2 == 1:
            months.append(f'{yy % 100:02d}{mm:02d}')
    q = _sina_month_quotes(months)
    valid = [(c, v) for c, v in sorted(q.items())
             if v[2] > 1000 and v[0] > 0]
    if len(valid) < 2:
        return {'available': False, 'note': '在册合约不足，期限结构不评'}
    near_c, near = valid[0]
    far_c, far = valid[-1]
    spread_pct = (far[0] / near[0] - 1) * 100
    mid = valid[len(valid) // 2] if len(valid) > 2 else None
    label = lambda c: f'20{c[:2]}年{int(c[2:])}月'
    return {
        'available': True,
        'near': {'code': 'LH' + near_c, 'label': label(near_c), 'price': near[0], 'openInterest': int(near[2])},
        'far': {'code': 'LH' + far_c, 'label': label(far_c), 'price': far[0], 'openInterest': int(far[2])},
        'farVsNearPct': round(spread_pct, 2),
        'mid': {'code': 'LH' + mid[0], 'label': label(mid[0]), 'price': mid[1][0]} if mid else None,
        'curve': 'contango' if spread_pct > 2 else ('backwardation' if spread_pct < -2 else 'flat'),
        'note': '期限结构=同一时点不同交割月合约的价格排列，远月升水代表市场预期未来供给收紧/涨价；非买卖指令',
    }


def spot_series():
    """生猪现货价（外三元全国均价，玄田数据/中国养猪网，akshare 同源接口实测日更）。
    注：同源的全国能繁母猪存栏（ptype=7）与官方猪粮比（ptype=11）已停更，不接。"""
    url = 'https://xt.yangzhu.vip/data/getzhujiahitsdata?ptype=1&areano=-1&datetype=0'
    req = urllib.request.Request(url, method='POST', headers=UA)
    rows = json.loads(urllib.request.urlopen(req, timeout=10).read().decode('utf-8', 'ignore')).get('data') or []
    series = [(r.get('pricedate'), float(r['pigprice'])) for r in rows
              if r.get('pigprice') not in (None, '')]
    if len(series) < 30:
        return {'available': False, 'note': '现货序列不足 30 天'}
    vals = [v for _, v in series]
    latest, date = vals[-1], series[-1][0]
    chg20 = (latest / vals[-21] - 1) * 100 if len(vals) > 21 else None
    pct = sum(1 for v in vals if v <= latest) / len(vals) * 100
    return {'available': True, 'date': date, 'priceYuanPerKg': latest,
            'chg20Pct': round(chg20, 2) if chg20 is not None else None,
            'percentile1y': round(pct, 1),
            'note': '外三元全国日均价，窗口约一年；来源玄田数据（akshare futures_hog 同源）；非买卖指令'}


def latest_sales_brief(code, mkt):
    items = (announcement.list_announcements(code, count=40, mkt=mkt)
             or {}).get('announcements') or []
    cand = next((a for a in items if '销售简报' in (a.get('title') or '')), None)
    if not cand:
        return {'available': False, 'note': '近 40 条公告未见销售简报'}
    os.makedirs(TMP_DIR, exist_ok=True)
    tmp = os.path.join(TMP_DIR, f'sales_{code}.pdf')
    try:
        text = announcement.read_pdf(cand['adjunctUrl'], tmp)
    except Exception as exc:
        return {'available': False, 'note': f'PDF 读取失败：{exc}'}
    t = re.sub(r'\s+', ' ', text or '')
    num = r'([0-9]+(?:\.[0-9]+)?)'
    vol = re.search(r'销售商品猪\s*' + num + r'\s*万头(?:，?同比变动\s*([-+]?[0-9.]+)%)?', t)
    rev = re.search(r'销售收入\s*' + num + r'\s*(?:亿元|万元)', t)
    price = re.search(r'销售均价\s*' + num + r'\s*元\s*[/／]\s*公斤(?:，?同比变动\s*([-+]?[0-9.]+)%)?', t)
    sows = re.search(r'能繁母猪存栏为\s*' + num + r'\s*万头', t)
    month = re.search(r'(20\d{2})\s*年\s*(0?[1-9]|1[0-2])\s*月份', cand.get('title') or '')
    if not (vol or price):
        return {'available': False, 'note': 'PDF 文本抽取成功但关键数字未匹配（表格版式变化）',
                'title': cand.get('title'), 'textLen': len(t)}
    return {
        'available': True,
        'title': cand.get('title'),
        'month': f'{month.group(1)}-{int(month.group(2)):02d}' if month else None,
        'soldWanHead': float(vol.group(1)) if vol else None,
        'soldYoyPct': float(vol.group(2)) if vol and vol.group(2) else None,
        'revenueYiYuan': float(rev.group(1)) if rev else None,
        'avgPriceYuanPerKg': float(price.group(1)) if price else None,
        'priceYoyPct': float(price.group(2)) if price and price.group(2) else None,
        'sowStockWanHead': float(sows.group(1)) if sows else None,
        'note': '公司月度销售简报公告口径（商品猪+能繁母猪存栏），披露滞后约半个月；非买卖指令',
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--code', default='002714')
    ap.add_argument('--today', default=None, help='YYYYMM，默认取系统日期')
    a = ap.parse_args()
    today = a.today or __import__('datetime').date.today().strftime('%y%m')
    warnings = []
    ts = term_structure(today)
    if not ts.get('available'):
        warnings.append({'code': 'TERM_FAILED', 'message': ts.get('note')})
    sb = latest_sales_brief(a.code, 'sz' if a.code.startswith(('0', '3')) else 'sh')
    if not sb.get('available'):
        warnings.append({'code': 'SALES_FAILED', 'message': sb.get('note')})
    spot = spot_series()
    if not spot.get('available'):
        warnings.append({'code': 'SPOT_FAILED', 'message': spot.get('note')})
    points = []
    if ts.get('available'):
        d = '高于' if ts['farVsNearPct'] > 0 else '低于'
        shape = {'contango': '远月升水（预期涨价）', 'backwardation': '远月贴水（预期跌价）',
                 'flat': '近远月基本持平（预期分歧小）'}[ts['curve']]
        points.append(f'期货期限结构：{ts["far"]["label"]}收 {ts["far"]["price"]:.0f}，'
                      f'{d}{ts["near"]["label"]}的 {ts["near"]["price"]:.0f} 约 {abs(ts["farVsNearPct"]):.1f}%——{shape}')
    if sb.get('available'):
        seg = [f'{sb["month"]} 销售商品猪 {sb["soldWanHead"]} 万头'
               + (f'（同比 {sb["soldYoyPct"]:+.1f}%）' if sb.get('soldYoyPct') is not None else '')]
        if sb.get('avgPriceYuanPerKg') is not None and ts.get('available'):
            near_yuan = ts['near']['price'] / 1000
            cmp_ = '高于' if sb['avgPriceYuanPerKg'] > near_yuan else '低于'
            seg.append(f'均价 {sb["avgPriceYuanPerKg"]} 元/kg，{cmp_}近月期货（{near_yuan:.2f} 元/kg）')
        if sb.get('sowStockWanHead') is not None:
            seg.append(f'能繁母猪存栏 {sb["sowStockWanHead"]} 万头（公司产能，月度公告口径）')
        points.append('销售简报：' + '；'.join(seg))
    if spot.get('available'):
        seg = [f'现货（外三元）{spot["priceYuanPerKg"]} 元/kg（{spot["date"]}），'
               + ('近20日' + ('涨' if (spot['chg20Pct'] or 0) > 0 else '跌')
                  + f' {abs(spot["chg20Pct"]):.1f}%，' if spot.get('chg20Pct') is not None else '')
               + f'一年分位 {spot["percentile1y"]:.0f}%']
        if ts.get('available'):
            near_yuan = ts['near']['price'] / 1000
            d = '升水' if near_yuan > spot['priceYuanPerKg'] else '贴水'
            seg.append(f'近月期货较现货{d} {abs(near_yuan / spot["priceYuanPerKg"] - 1) * 100:.1f}%')
        points.append('；'.join(seg))
    print(json.dumps({'ok': True, 'schemaVersion': '1.0', 'termStructure': ts,
                      'spot': spot, 'salesBrief': sb, 'points': points, 'warnings': warnings},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
