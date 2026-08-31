#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全球指数行情：东方财富主源，腾讯财经备用源。
返回统一的当前值/涨跌幅/数据时间，并标明实际使用的数据源。
"""
import datetime, json, subprocess, sys

TZ = datetime.timezone(datetime.timedelta(hours=8))
def now_iso():
    return datetime.datetime.now(TZ).isoformat(timespec="seconds")

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
# 东方财富 secid；收盘后返回最近收盘，交易中返回最新值。
INSTRUMENTS = {
    "nasdaq": {"name": "纳斯达克", "secid": "100.NDX", "unit": "点", "tencent": "usNDX"},
    "sp500": {"name": "标普500", "secid": "100.SPX", "unit": "点", "tencent": "usINX"},
    "hang_seng": {"name": "恒生指数", "secid": "100.HSI", "unit": "点", "tencent": "hkHSI"},
    "hang_seng_tech": {"name": "恒生科技指数", "secid": "124.HSTECH", "unit": "点", "tencent": "hkHSTECH"},
    "hang_seng_china": {"name": "恒生国企指数", "secid": "100.HSCEI", "unit": "点", "tencent": "hkHSCEI"},
    # 腾讯接口未找到稳定的美元指数代码，暂不配置备用代码。
    "dxy": {"name": "美元指数", "secid": "100.UDI", "unit": "点", "tencent": None},
}


def fetch_eastmoney(secids):
    fields = "f2,f3,f4,f12,f13,f14,f124"
    url = ("https://push2.eastmoney.com/api/qt/ulist.np/get?"
           f"fltt=2&fields={fields}&secids={','.join(secids)}")
    p = subprocess.run(["curl", "-sS", "-m", "15", "-A", UA,
                        "-H", "Referer: https://quote.eastmoney.com/", url],
                       capture_output=True)
    if p.returncode:
        raise RuntimeError(f"curl rc={p.returncode}")
    raw = p.stdout.decode("utf-8", errors="replace")
    if not raw.strip():
        raise RuntimeError("空回复")
    obj = json.loads(raw)
    if obj.get("data") is None:
        raise RuntimeError(f"接口无数据 rc={obj.get('rc')}")
    return obj["data"].get("diff") or []


def fetch_tencent(symbol):
    url = f"https://qt.gtimg.cn/q={symbol}"
    p = subprocess.run(["curl", "-sS", "-m", "15", "-A", UA, url], capture_output=True)
    if p.returncode:
        raise RuntimeError(f"curl rc={p.returncode}")
    raw = p.stdout
    if not raw.strip() or b'v_pv_none_match' in raw:
        raise RuntimeError("腾讯接口未匹配该指数")
    text = raw.decode("gbk", errors="replace")
    try:
        payload = text.split('="', 1)[1].rsplit('"', 1)[0]
        fields = payload.split("~")
        if len(fields) < 33 or fields[3] in ("", "-", "--"):
            raise ValueError("字段不完整")
        value = float(fields[3])
        previous = float(fields[4])
        change_abs = float(fields[31]) if fields[31] else value - previous
        change_pct = float(fields[32])
        quote_time = fields[30]
    except (IndexError, ValueError) as exc:
        raise RuntimeError(f"腾讯接口返回格式异常: {exc}") from exc
    return {"value": value, "changePct": change_pct, "changeAbs": change_abs,
            "quoteTime": quote_time, "source": "腾讯财经 qt.gtimg.cn", "sourceSymbol": symbol}


def make_result(key, meta, row, source, fetched_at):
    quote_time = row.get("quoteTime")
    data_as_of = fetched_at
    if isinstance(quote_time, str) and quote_time:
        try:
            dt = datetime.datetime.strptime(quote_time, "%Y-%m-%d %H:%M:%S")
            data_as_of = dt.replace(tzinfo=TZ).isoformat(timespec="seconds")
        except ValueError:
            try:
                dt = datetime.datetime.strptime(quote_time, "%Y/%m/%d %H:%M:%S")
                data_as_of = dt.replace(tzinfo=TZ).isoformat(timespec="seconds")
            except ValueError:
                pass
    return {
        "key": key, "name": meta["name"], "value": row.get("value"),
        "changePct": row.get("changePct"), "changeAbs": row.get("changeAbs"),
        "unit": meta["unit"], "fetchedAt": fetched_at, "source": source,
        "sourceSymbol": row.get("sourceSymbol"),
        "scope": "最新行情；收盘后为最近交易日收盘，交易中为最新值",
        "isRealtime": True, "timezone": "Asia/Shanghai",
        "quoteTime": quote_time, "dataAsOf": data_as_of,
    }


def main():
    keys = sys.argv[1:] or list(INSTRUMENTS)
    bad = [k for k in keys if k not in INSTRUMENTS]
    if bad:
        raise SystemExit(json.dumps({"error": "未知标的", "keys": bad}, ensure_ascii=False))
    fetched_at = now_iso()
    results = []
    warnings = []

    # 主源按批请求；主源失败后，对每个标的独立走腾讯备用源。
    try:
        rows = fetch_eastmoney([INSTRUMENTS[k]["secid"] for k in keys])
        by_code = {str(x.get("f12")): x for x in rows}
        for key in keys:
            meta = INSTRUMENTS[key]
            code = meta["secid"].split(".", 1)[1]
            row = by_code.get(code)
            if row:
                results.append(make_result(key, meta, {
                    "value": row.get("f2"), "changePct": row.get("f3"),
                    "changeAbs": row.get("f4"), "quoteTime": row.get("f124"),
                }, "东方财富全球指数公开行情接口", fetched_at))
            else:
                raise RuntimeError(f"主源未返回标的: {key}")
    except Exception as primary_error:
        warnings.append(f"东方财富主源失败，已切换腾讯备用源: {primary_error}")
        results = []
        for key in keys:
            meta = INSTRUMENTS[key]
            symbol = meta.get("tencent")
            try:
                if not symbol:
                    raise RuntimeError("腾讯暂无稳定的美元指数代码")
                results.append(make_result(key, meta, fetch_tencent(symbol),
                                           "腾讯财经 qt.gtimg.cn（备用）", fetched_at))
            except Exception as fallback_error:
                results.append({"key": key, "name": meta["name"],
                                "error": f"主源与腾讯备用源均失败: {fallback_error}",
                                "primaryError": str(primary_error),
                                "fallbackSource": "腾讯财经 qt.gtimg.cn"})

    print(json.dumps({"schemaVersion": "1.1", "fetchedAt": fetched_at,
                      "timezone": "Asia/Shanghai",
                      "source": "东方财富主源；腾讯财经备用源",
                      "data": results, "warnings": warnings}, ensure_ascii=False))


if __name__ == "__main__":
    main()
