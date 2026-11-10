#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ETF 动向（宽基指数 ETF 份额 / 主力资金 / 成交额，日级状态描述非买卖指令）。

渠道（全部免费公开接口，与 A 股行情同域同机制，无需登录）：
- 最新披露总份额/总市值/现价：东财 push2 stock/get（f84/f116/f43/f170，fltt=2 已标度）；
- 主力资金日频历史：东财 push2his fflow/daykline（主力=超大单+大单净额，可回溯 5-60 日）；
- 成交额/收盘日K：东财 push2his kline/get（klt=101，与 quote.py 同参）；
- 份额日级时间序列：本地 data/etf.db（etf_store.py），定时任务每工作日收盘后 --store 积累。

口径纪律：
1. f84 是交易所最新披露总份额（T+1 披露），不是盘中实时申赎；份额变化=本次披露-上次本地快照，
   净申购估算=份额变化×当日收盘（元/份，近似单位净值），属估算口径。
2. 主力净流入是东财大单划分口径，只作资金行为侧证，不能唯一归属任何特定主体。
3. 输出只有状态与序列，无买卖建议；最终判断按 ai/memory/persona/ 原则。
4. 数据库冷启动（不足 2 个交易日）时份额变化与净申购返回 null，带 warning，不冒充历史。
"""
import argparse
import datetime
import json
import subprocess
import sys
import time

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "Chrome/120.0.0.0 Safari/537.36")
MIN_INTERVAL = 0.2
LAST_CALL = {"t": 0.0}

# 宽基篮子：篮名 -> [ETF 代码]（场外认申赎主要经由这些大盘品种，是"国家队动向"的常规观察池）
BASKETS = [
    ("沪深300", ["510300", "510310", "510330", "159919"]),
    ("上证50", ["510050"]),
    ("中证500", ["510500", "159922"]),
    ("中证1000", ["512100"]),
    ("科创50", ["588000", "588080"]),
    ("创业板", ["159915", "159948"]),
]

YI = 1e8      # 亿
WAN = 1e4     # 万


def http_get(url, referer=None):
    cmd = ["curl", "-s", "-m", "12", "-A", UA]
    if referer:
        cmd += ["-H", "Referer: %s" % referer]
    cmd.append(url)
    wait = MIN_INTERVAL - (time.time() - LAST_CALL["t"])
    if wait > 0:
        time.sleep(wait)
    r = subprocess.run(cmd, capture_output=True)
    LAST_CALL["t"] = time.time()
    if r.returncode != 0:
        raise RuntimeError("curl rc=%d stderr=%s" % (r.returncode, r.stderr[:150]))
    raw = r.stdout.strip()
    if not raw:
        raise RuntimeError("空回复（可能被限流）")
    return json.loads(raw.decode("utf-8", "replace"))


def secid(code):
    return ("1." if code[0] in "56" else "0.") + code


def fetch_snapshot(code):
    """push2 stock/get：现价/涨跌幅/最新披露总份额/总市值。"""
    url = ("https://push2.eastmoney.com/api/qt/stock/get?secid=%s"
           "&fields=f43,f57,f58,f84,f116,f170&invt=2&fltt=2" % secid(code))
    j = http_get(url, referer="https://quote.eastmoney.com/").get("data") or {}
    if not j:
        raise RuntimeError("无快照数据")
    return {"name": j.get("f58"), "price": j.get("f43"), "changePct": j.get("f170"),
            "shares": float(j.get("f84") or 0), "marketCapYuan": float(j.get("f116") or 0)}


def fetch_fflow(code, days):
    """push2his fflow/daykline：主力/超大单净额日频历史（升序）。"""
    url = ("https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get?"
           "lmt=%d&klt=101&secid=%s&fields1=f1,f2,f3,f7"
           "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63"
           "&ut=b2884a393a59ad64002292a3e90d46a5" % (days, secid(code)))
    j = http_get(url, referer="https://quote.eastmoney.com/").get("data") or {}
    rows = []
    for k in j.get("klines") or []:
        p = k.split(",")
        rows.append({"date": p[0], "mainNet": float(p[1]), "xlargeNet": float(p[5]),
                     "close": float(p[11]) if len(p) > 11 and p[11] else None,
                     "chgPct": float(p[12]) if len(p) > 12 and p[12] else None})
    return rows


def fetch_kline(code, n=150):
    """push2his kline/get：日K（收盘/成交额），升序。"""
    beg = (datetime.date.today() - datetime.timedelta(days=int(n * 1.6))).strftime("%Y%m%d")
    end = datetime.date.today().strftime("%Y%m%d")
    url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=%s"
           "&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f58"
           "&klt=101&fqt=1&beg=%s&end=%s" % (secid(code), beg, end))
    j = http_get(url, referer="https://quote.eastmoney.com/").get("data") or {}
    out = []
    for k in j.get("klines") or []:
        p = k.split(",")
        out.append({"date": p[0], "close": float(p[2]), "amount": float(p[6])})
    return out


def build_item(code, basket, days, do_store, warnings):
    try:
        snap = fetch_snapshot(code)
        fflow = fetch_fflow(code, days)
        kline = fetch_kline(code)
    except Exception as e:
        warnings.append("etf-partial:%s(%s)" % (code, str(e)[:60]))
        return None, None
    as_of = (fflow or kline or [{}])[-1].get("date") or ""
    trade_date = as_of.replace("-", "")
    closes = {r["date"]: r["close"] for r in kline}
    main_today = fflow[-1]["mainNet"] if fflow else None
    main_5 = sum(r["mainNet"] for r in fflow[-5:]) if fflow else None
    main_n = sum(r["mainNet"] for r in fflow) if fflow else None
    xlarge_5 = sum(r["xlargeNet"] for r in fflow[-5:]) if fflow else None
    amt_today = kline[-1]["amount"] if kline else None
    prior = [r["amount"] for r in kline if r["date"] != as_of][-20:]
    amt_vs20 = round(amt_today / (sum(prior) / len(prior)), 2) if amt_today and prior else None
    close_now = snap.get("price") or (closes.get(as_of) if closes else None)

    # 份额变化：本次披露(f84) - 最近一条更早的本地快照；冷启动给 null
    share_chg_wan, net_sub_yi, hist_days = None, None, 0
    try:
        import etf_store
        hist = etf_store.history(code, before_date=trade_date or None, limit=1)
        hist_days = len(hist)
        if hist and hist[0].get("shares") and snap.get("shares"):
            chg = snap["shares"] - float(hist[0]["shares"])
            share_chg_wan = round(chg / WAN, 1)
            if close_now:
                net_sub_yi = round(chg * close_now / YI, 2)
    except Exception as e:
        warnings.append("etf-db-unavailable(%s)" % str(e)[:60])

    item = {
        "code": code, "name": snap.get("name"), "basket": basket,
        "tradeDate": as_of, "price": snap.get("price"), "changePct": snap.get("changePct"),
        "sharesYi": round(snap.get("shares", 0) / YI, 2),          # 亿份（交易所最新披露）
        "marketCapYi": round(snap.get("marketCapYuan", 0) / YI, 1),  # 亿元
        "shareChgWan": share_chg_wan,                              # 万份，相对上一本地快照
        "netSubEstYi": net_sub_yi,                                 # 亿元，份额变化×收盘（估算）
        "shareHistDays": hist_days,
        "mainNetTodayYi": round(main_today / YI, 2) if main_today is not None else None,
        "mainNet5dYi": round(main_5 / YI, 2) if main_5 is not None else None,
        "mainNetNdYi": round(main_n / YI, 2) if main_n is not None else None,
        "xlargeNet5dYi": round(xlarge_5 / YI, 2) if xlarge_5 is not None else None,
        "amountTodayYi": round(amt_today / YI, 2) if amt_today is not None else None,
        "amountVs20dAvg": amt_vs20,
        "series": [{"d": r["date"], "main": round(r["mainNet"] / YI, 2)} for r in fflow],
    }
    store_row = {"trade_date": trade_date, "code": code, "name": snap.get("name"),
                 "shares": snap.get("shares"), "close": close_now,
                 "amount": amt_today} if (do_store and trade_date) else None
    return item, store_row


def summarize(items, baskets):
    tot = lambda f: round(sum(x[f] for x in items if isinstance(x.get(f), (int, float))), 2)
    main_today = tot("mainNetTodayYi")
    main_5 = tot("mainNet5dYi")
    share_ok = [x for x in items if x.get("shareChgWan") is not None]
    head = "宽基 %d 只：主力净流入 今日 %+.1f 亿、近5日 %+.1f 亿；今日份额快照合计 %.0f 亿份" % (
        len(items), main_today or 0.0, main_5 or 0.0, tot("sharesYi"))
    if share_ok:
        head += "，较上一披露日 %+.1f 万份（净申购估算 %+.1f 亿，覆盖 %d/%d 只）" % (
            round(sum(x["shareChgWan"] for x in share_ok), 1),
            round(sum(x["netSubEstYi"] for x in share_ok if x["netSubEstYi"] is not None), 2),
            len(share_ok), len(items))
    else:
        head += "；份额日序列未积累（本地快照不足两天），份额变化与净申购暂空"
    parts = []
    for b in baskets:
        if isinstance(b.get("mainNet5dYi"), (int, float)):
            parts.append("%s 近5日 %+0.1f 亿" % (b["name"], b["mainNet5dYi"]))
    if parts:
        head += "。分篮：" + "、".join(parts)
    head += "。状态描述非买卖指令，资金归属不可唯一判定。"
    return head


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="逗号分隔 6 位 ETF 代码，缺省=宽基篮子")
    ap.add_argument("--days", type=int, default=20, help="主力资金日K根数 5-60")
    ap.add_argument("--store", action="store_true", help="把当日快照写入本地份额日序列库")
    args = ap.parse_args()

    days = max(5, min(60, args.days))
    warnings = []
    if args.symbols:
        codes = [c.strip() for c in args.symbols.split(",") if c.strip()]
        pairs = [(c, "自定义") for c in codes]
    else:
        pairs = [(c, name) for name, codes in BASKETS for c in codes]

    items, store_rows = [], []
    for code, basket in pairs:
        item, row = build_item(code, basket, days, args.store, warnings)
        if item:
            items.append(item)
        if row:
            store_rows.append(row)

    if not items:
        print(json.dumps({"ok": False, "error": "ALL_SYMBOLS_FAILED",
                          "message": "全部 ETF 抓取失败", "warnings": warnings},
                         ensure_ascii=False))
        return 1

    baskets = []
    if not args.symbols:
        for name, codes in BASKETS:
            sub = [x for x in items if x["code"] in codes]
            if not sub:
                continue
            num = lambda f: [x[f] for x in sub if isinstance(x.get(f), (int, float))]
            baskets.append({
                "name": name, "codes": [x["code"] for x in sub],
                "sharesYi": round(sum(num("sharesYi")), 2),
                "marketCapYi": round(sum(num("marketCapYi")), 1),
                "mainNetTodayYi": round(sum(num("mainNetTodayYi")), 2) or None,
                "mainNet5dYi": round(sum(num("mainNet5dYi")), 2) or None,
                "mainNetNdYi": round(sum(num("mainNetNdYi")), 2) or None,
                "shareChgSumWan": round(sum(num("shareChgWan")), 1) if num("shareChgWan") else None,
                "netSubEstSumYi": round(sum(num("netSubEstYi")), 2) if num("netSubEstYi") else None,
                "amountVs20dAvg": round(sum(num("amountTodayYi")), 2),
            })

    stored = 0
    if args.store and store_rows:
        try:
            import etf_store
            stored = etf_store.upsert(store_rows)
        except Exception as e:
            warnings.append("etf-store-failed(%s)" % str(e)[:80])

    if items and all(x.get("shareHistDays", 0) == 0 for x in items):
        warnings.append("etf-db-coldstart：份额日序列从本次起积累，次个交易日起给日更份额变化")

    out = {
        "ok": True, "schemaVersion": "1.0",
        "fetchedAt": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": "东财 push2（份额/市值快照）+ push2his（主力资金日K、成交日K）+ 本地 etf.db",
        "scope": ("份额=交易所最新披露总份额(T+1，非盘中实时申赎)；净申购估算=份额变化×当日收盘，"
                  "仅当本地有上一披露日快照；主力=超大单+大单净额（东财口径），归属不可唯一判定；"
                  "输出为日级状态描述非买卖指令"),
        "asOf": (items[0].get("tradeDate") if items else None),
        "days": days,
        "stored": stored if args.store else None,
        "baskets": baskets,
        "summary": summarize(items, baskets),
        "items": items,
        "warnings": warnings,
    }
    print(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
