#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
股票数据抓取工具（零 Web Search / 零 TokenHub 额度，国内权威稳定渠道）
渠道：东财 push2(实时) + 腾讯 ifzq(分时) + 东财 push2his(日K)，新浪/腾讯做降级。
用法：
  python3 quote.py 600346              # 实时
  python3 quote.py 600346 --all        # 实时 + 分时 + 最近20根日K
  python3 quote.py 600346 --kline 20   # 实时 + 最近20根日K
  python3 quote.py 600346 --intraday   # 实时 + 分时
"""
import json
import os
import subprocess
import sys
import time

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
            "low": v("f45"), "preClose": v("f60"), "pct": j.get("f170"),
            "vol": j.get("f47"), "amount": j.get("f48"), "chan": "eastmoney"}

def rt_sina(sym):
    t = http_get(f"https://hq.sinajs.cn/list={sym}", referer="https://finance.sina.com.cn")
    p = t.split('"')[1].split(",")
    price = float(p[3]); pre = float(p[2])
    return {"name": p[0], "open": float(p[1]), "preClose": pre, "price": price,
            "high": float(p[4]), "low": float(p[5]), "vol": float(p[8]),
            "amount": float(p[9]), "pct": round((price / pre - 1) * 100, 2) if pre else None,
            "chan": "sina"}

def rt_tencent(sym):
    t = http_get(f"https://qt.gtimg.cn/q={sym}")
    p = t.split('"')[1].split("~")
    return {"name": p[1], "price": float(p[3]), "preClose": float(p[4]),
            "open": float(p[5]), "vol": float(p[6]), "high": float(p[33]),
            "low": float(p[34]), "pct": float(p[32]), "chan": "tencent"}

def intraday_tencent(sym):
    t = http_get(f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={sym}")
    j = json.loads(t)
    node = j["data"][sym]["data"]
    rows = []
    for line in node.get("data", []):
        p = line.split()
        rows.append({"t": p[0], "price": float(p[1]), "cumVol": float(p[2]), "cumAmt": float(p[3])})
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
            "chan": "sina"}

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
                    "amount": float(p[6])})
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
             "high": float(r["high"]), "low": float(r["low"]), "vol": float(r.get("volume", 0))}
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
    out = {"market": mkt, "code": code, "fetchedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
           "source": "eastmoney/sina/tencent 公开行情接口（零搜索额度）"}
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
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        sys.exit(2)
