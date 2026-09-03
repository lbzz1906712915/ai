#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
股票数据抓取工具（零 Web Search / 零 TokenHub 额度，国内权威稳定渠道）
渠道：东财 push2(实时) + 腾讯 ifzq(分时) + 东财 push2his(日K)，新浪/腾讯做降级。
说明：本文件仅作为 DSH 通用工具服务的内部抓取实现；对外统一调用
http://127.0.0.1:18883/v1/market?kind=quote，不直接运行本脚本。
"""
import json
import os
import subprocess
import sys
import time
import datetime

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache")
CACHE_TTL = 60
LAST_CALL = {"t": 0.0}
MIN_INTERVAL = 1.2
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"

def http_get(url, referer=None):
    cmd = ["curl", "-s", "-m", "12", "-A", UA]
    if referer:
        cmd += ["-H", f"Referer: {referer}"]
    cmd.append(url)
    wait = MIN_INTERVAL - (time.time() - LAST_CALL["t"])
    if wait > 0:
        time.sleep(wait)
    r = subprocess.run(cmd, capture_output=True)
    LAST_CALL["t"] = time.time()
    if r.returncode != 0:
        raise RuntimeError(f"curl rc={r.returncode} stderr={r.stderr[:150]}")
    raw = r.stdout.strip()
    if not raw:
        raise RuntimeError("空回复（可能被限流），请稍后重试或换渠道")
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gbk", errors="replace")

def norm(raw):
    raw = raw.strip().lower()
    if raw[:2] in ("sh", "sz", "bj"):
        mkt, code = raw[:2], raw[2:]
    elif raw.startswith(("6", "9")):
        mkt, code = "sh", raw
    else:
        mkt, code = "sz", raw
    return mkt, code

def rt_eastmoney(secid, name):
    url = (f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}"
           f"&fields=f43,f44,f45,f46,f47,f48,f57,f58,f60,f170,f169")
    j = json.loads(http_get(url)).get("data") or {}
    def v(k, div=100.0):
        x = j.get(k)
        return round(x / div, 3) if isinstance(x, (int, float)) else None
    return {"name": name, "price": v("f43"), "open": v("f46"), "high": v("f44"),
            "low": v("f45"), "preClose": v("f60"),
            "pct": round(j.get("f170") / 100.0, 2) if isinstance(j.get("f170"), (int, float)) else None,
            "vol": j.get("f47"), "amount": j.get("f48"), "chan": "eastmoney",
            "volUnit": "手"}

def rt_sina(sym):
    t = http_get(f"https://hq.sinajs.cn/list={sym}", referer="https://finance.sina.com.cn")
    p = t.split('"')[1].split(",")
    price = float(p[3]); pre = float(p[2])
    return {"name": p[0], "open": float(p[1]), "preClose": pre, "price": price,
            "high": float(p[4]), "low": float(p[5]), "vol": float(p[8]),
            "amount": float(p[9]), "pct": round((price / pre - 1) * 100, 2) if pre else None,
            "chan": "sina", "volUnit": "股"}

def rt_tencent(sym):
    t = http_get(f"https://qt.gtimg.cn/q={sym}")
    p = t.split('"')[1].split("~")
    return {"name": p[1], "price": float(p[3]), "preClose": float(p[4]),
            "open": float(p[5]), "vol": float(p[6]), "high": float(p[33]),
            "low": float(p[34]), "pct": float(p[32]), "chan": "tencent",
            "volUnit": "手"}

def intraday_tencent(sym):
    t = http_get(f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={sym}")
    j = json.loads(t)
    node = j["data"][sym]["data"]
    rows = []
    for line in node.get("data", []):
        p = line.split()
        rows.append({"t": p[0], "price": float(p[1]), "cumVol": float(p[2]), "cumAmt": float(p[3]),
                     "cumVolUnit": "手", "cumAmtUnit": "元",
                     "period": "当日开盘至该分钟"})
    return {"rows": rows, "chan": "tencent"}

def intraday_sina(sym, datalen=240):
    url = (f"https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_=/CN_MarketDataService.getKLineData"
           f"?symbol={sym}&scale=1&ma=no&datalen={datalen}")
    t = http_get(url, referer="https://finance.sina.com.cn")
    if "([" not in t:
        raise RuntimeError("新浪分时返回异常")
    seg = t[t.index("([") + 1: t.rindex("])") + 1]
    j = json.loads(seg)
    return {"rows": [{"t": r["day"], "price": float(r["close"]), "vol": float(r.get("volume", 0))} for r in j],
            "chan": "sina", "period": "当日开盘至该分钟", "volUnit": "股"}

def kline_eastmoney(secid, n=20):
    import datetime
    beg = (datetime.date.today() - datetime.timedelta(days=int(n * 1.6))).strftime("%Y%m%d")
    end = datetime.date.today().strftime("%Y%m%d")
    url = (f"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={secid}"
           f"&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f58"
           f"&klt=101&fqt=1&beg={beg}&end={end}")
    j = json.loads(http_get(url)).get("data") or {}
    out = []
    for k in j.get("klines") or []:
        p = k.split(",")
        out.append({"date": p[0], "open": float(p[1]), "close": float(p[2]),
                    "high": float(p[3]), "low": float(p[4]), "vol": float(p[5]),
                    "amount": float(p[6]), "volUnit": "股", "amountUnit": "元",
                    "period": "交易日全天"})
    return out[-n:]

def kline_sina(sym, n=20):
    url = (f"https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_=/CN_MarketDataService.getKLineData"
           f"?symbol={sym}&scale=240&ma=no&datalen={n}")
    t = http_get(url, referer="https://finance.sina.com.cn")
    if "([" not in t:
        raise RuntimeError("新浪日K返回异常")
    seg = t[t.index("([") + 1: t.rindex("])") + 1]
    j = json.loads(seg)
    return [{"date": r["day"][:10], "open": float(r["open"]), "close": float(r["close"]),
             "high": float(r["high"]), "low": float(r["low"]), "vol": float(r.get("volume", 0)),
             "volUnit": "股", "period": "交易日全天"}
            for r in j][-n:]

def kline_any(secid, sym, n):
    try:
        return kline_eastmoney(secid, n)
    except Exception:
        return kline_sina(sym, n)

def cache_get(code, kind):
    os.makedirs(CACHE_DIR, exist_ok=True)
    f = os.path.join(CACHE_DIR, f"{code}_{kind}.json")
    if os.path.exists(f) and time.time() - os.path.getmtime(f) < CACHE_TTL:
        with open(f) as fh:
            return json.load(fh)
    return None

def cache_put(code, kind, data):
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(os.path.join(CACHE_DIR, f"{code}_{kind}.json"), "w") as fh:
        json.dump(data, fh, ensure_ascii=False)

def market_session(now=None):
    """返回中国市场交易时段，所有字段使用同一 Asia/Shanghai 时间口径。"""
    now = now or datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    t = now.time()
    weekday = now.weekday() < 5
    if weekday and (datetime.time(9, 30) <= t <= datetime.time(11, 30) or datetime.time(13) <= t <= datetime.time(15)):
        return "trading"
    if weekday and t < datetime.time(9, 30):
        return "pre_open"
    if weekday and t < datetime.time(15, 30):
        return "post_close_pending"
    return "closed"


def standardize_output(out):
    """给不同行情渠道补齐统一口径，避免把盘中累计和日线全天混读。"""
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    out["fetchedAt"] = now.isoformat(timespec="seconds")
    out["timezone"] = "Asia/Shanghai"
    out["session"] = market_session(now)
    rt = out.get("realtime")
    if isinstance(rt, dict):
        rt.setdefault("asOf", out.get("fetchedAt"))
        rt.setdefault("timezone", out.get("timezone", "Asia/Shanghai"))
        # 对外统一使用股；保留原始 vol 以便追溯渠道口径。
        raw_vol = rt.get("vol")
        raw_unit = rt.get("volUnit")
        if isinstance(raw_vol, (int, float)):
            rt["volumeShares"] = raw_vol * 100 if raw_unit == "手" else raw_vol
            rt["volumeLots"] = raw_vol if raw_unit == "手" else raw_vol / 100
        rt.setdefault("amountUnit", "元")
        rt.setdefault("priceUnit", "元/股")
        rt.setdefault("pctUnit", "%")
        rt.setdefault("period", "今日开盘至抓取时刻（累计）")
        rt.setdefault("scope", "盘中实时快照")

    intraday = out.get("intraday")
    if isinstance(intraday, dict):
        intraday.setdefault("scope", "今日分时；成交量/成交额为开盘至各分钟的累计值")
        rows = intraday.get("rows")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("cumVol"), (int, float)):
                    row["cumVolumeShares"] = row["cumVol"] * 100 if row.get("cumVolUnit") == "手" else row["cumVol"]

    # 让最常用的比较数据集中在 summary，不需要调用方自己猜字段含义。
    if isinstance(rt, dict):
        out["summary"] = {
            "asOf": out.get("fetchedAt"),
            "price": rt.get("price"),
            "priceUnit": "元/股",
            "changePct": rt.get("pct"),
            "todayCumulativeVolumeShares": rt.get("volumeShares"),
            "todayCumulativeAmountYuan": rt.get("amount"),
            "period": "今日开盘至抓取时刻",
            "isFullTradingDay": False,
        }

    kline = out.get("kline")
    if isinstance(kline, list):
        closes = [r.get("close") for r in kline if isinstance(r, dict) and isinstance(r.get("close"), (int, float))]
        volumes = [r.get("vol") for r in kline if isinstance(r, dict) and isinstance(r.get("vol"), (int, float))]
        if closes:
            def avg(seq): return round(sum(seq) / len(seq), 4) if seq else None
            last = closes[-1]
            v20 = volumes[-20:] if volumes else []
            out["technical"] = {
                "asOf": kline[-1].get("date") if kline else None,
                "latestClose": last,
                "returnFromFirstPct": round((last / closes[0] - 1) * 100, 2) if closes[0] else None,
                "periodHigh": max(closes), "periodLow": min(closes),
                "sma20": avg(closes[-20:]), "sma60": avg(closes[-60:]),
                "latestVolume": volumes[-1] if volumes else None,
                "avgVolume20": avg(v20),
                "volumeRatio20": round(volumes[-1] / avg(v20), 2) if volumes and avg(v20) else None,
                "trend": "上升" if len(closes) >= 20 and last > avg(closes[-20:]) else "偏弱或整理",
                "interpretation": "技术指标仅基于返回的日线，不构成投资建议"
            }
        out["daily"] = {
            "scope": "历史日线；每一行都是对应交易日全天",
            "volUnit": "股",
            "amountUnit": "元",
            "rows": kline,
        }

    out["schemaVersion"] = "2.0"
    out["dataGuide"] = {
        "time": "fetchedAt、realtime.asOf、daily.rows[].date 均为数据时间；fetchedAt使用Asia/Shanghai",
        "realtime": "当前价格，以及今日截至抓取时刻的累计成交量/成交额",
        "intraday": "今天各分钟的累计成交数据，不是单分钟成交量",
        "daily": "历史交易日全天数据，可与其他交易日直接比较",
        "volumeUnits": "股或手；字段中的 volUnit/cumVolUnit 会明确标注",
        "amountUnit": "元",
    }
    return out

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = set(a for a in sys.argv[1:] if a.startswith("--"))
    if not args:
        print(json.dumps({"error": "用法: quote.py <代码> [--all|--intraday|--kline N] [--no-cache]"}, ensure_ascii=False))
        sys.exit(1)
    mkt, code = norm(args[0])
    sym = mkt + code
    secid = ("1." if mkt == "sh" else "0.") + code
    use_cache = "--no-cache" not in flags
    kline_n = 0
    for i, a in enumerate(sys.argv):
        if a == "--kline" and i + 1 < len(sys.argv):
            kline_n = int(sys.argv[i + 1])
    do_intraday = "--intraday" in flags or "--all" in flags
    do_kline = kline_n > 0 or "--all" in flags
    if "--all" in flags and not kline_n:
        kline_n = 20
    fetched_at = time.strftime("%Y-%m-%d %H:%M:%S")
    out = {"market": mkt, "code": code, "fetchedAt": fetched_at,
           "source": "eastmoney/sina/tencent 公开行情接口（零搜索额度）",
           "query": {"code": code, "market": mkt, "fetchedAt": fetched_at},
           "scope": "实时快照 + 今日分时累计 + 历史日线（按参数返回）"}
    errs = []
    c = cache_get(code, "rt") if use_cache else None
    if c:
        out["realtime"] = c
        out["realtime"]["cached"] = True
    else:
        rt = None
        for fn in (lambda: rt_eastmoney(secid, code), lambda: rt_sina(sym), lambda: rt_tencent(sym)):
            try:
                rt = fn(); break
            except Exception as e:
                errs.append(f"{getattr(fn, '__name__', 'chan')}: {e}")
        if not rt:
            out["rtErrors"] = errs
        else:
            out["realtime"] = rt
            if use_cache:
                cache_put(code, "rt", rt)
    if do_intraday:
        idata = None
        for fn in (lambda: intraday_tencent(sym), lambda: intraday_sina(sym)):
            try:
                idata = fn(); break
            except Exception:
                continue
        out["intraday"] = idata or {"error": "分时渠道均失败"}
    if do_kline:
        try:
            out["kline"] = kline_any(secid, sym, kline_n)
        except Exception as e:
            out["kline"] = {"error": str(e)}
    print(json.dumps(standardize_output(out), ensure_ascii=False))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        sys.exit(2)
