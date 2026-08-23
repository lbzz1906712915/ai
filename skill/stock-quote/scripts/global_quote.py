#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全球指数行情：东财公开行情接口，返回统一的当前值/涨跌幅/数据时间。
不使用搜索摘要；接口失败或标的不可用时明确返回 error。
"""
import json, subprocess, sys, time

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
# 这些 secid 已通过东财全球指数页实测。指数收盘后返回最近收盘；交易中返回最新值。
INSTRUMENTS = {
    "nasdaq": {"name": "纳斯达克", "secid": "100.NDX", "unit": "点"},
    "sp500": {"name": "标普500", "secid": "100.SPX", "unit": "点"},
    "hang_seng": {"name": "恒生指数", "secid": "100.HSI", "unit": "点"},
    "hang_seng_tech": {"name": "恒生科技指数", "secid": "124.HSTECH", "unit": "点"},
    "hang_seng_china": {"name": "恒生国企指数", "secid": "100.HSCEI", "unit": "点"},
    "dxy": {"name": "美元指数", "secid": "100.UDI", "unit": "点"},
}

def fetch(secids):
    fields = "f2,f3,f4,f12,f13,f14,f124"
    url = ("https://push2.eastmoney.com/api/qt/ulist.np/get?"
           f"fltt=2&fields={fields}&secids={','.join(secids)}")
    p = subprocess.run(["curl", "-sS", "-m", "15", "-A", UA,
                        "-H", "Referer: https://quote.eastmoney.com/" , url],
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

def main():
    keys = sys.argv[1:] or list(INSTRUMENTS)
    bad = [k for k in keys if k not in INSTRUMENTS]
    if bad:
        raise SystemExit(json.dumps({"error": "未知标的", "keys": bad}, ensure_ascii=False))
    fetched_at = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        rows = fetch([INSTRUMENTS[k]["secid"] for k in keys])
    except Exception as e:
        print(json.dumps({"fetchedAt": fetched_at, "source": "东方财富全球指数公开行情接口", "error": str(e), "data": []}, ensure_ascii=False))
        return 2
    by_code = {str(x.get("f12")): x for x in rows}
    result = []
    for key in keys:
        meta = INSTRUMENTS[key]
        # 接口返回 f12 代码；HSTECH 属于 124 市场，其余映射按代码。
        code = meta["secid"].split(".", 1)[1]
        row = by_code.get(code)
        if not row:
            result.append({"key": key, "name": meta["name"], "error": "接口未返回该标的"})
            continue
        result.append({
            "key": key, "name": meta["name"], "value": row.get("f2"),
            "changePct": row.get("f3"), "changeAbs": row.get("f4"),
            "unit": meta["unit"], "fetchedAt": fetched_at,
            "source": "东方财富全球指数公开行情接口",
            "sourceSecid": meta["secid"],
            "scope": "最新行情；收盘后为最近交易日收盘，交易中为最新值",
            "quoteTime": row.get("f124"),
        })
    print(json.dumps({"schemaVersion": "1.0", "fetchedAt": fetched_at,
                      "source": "东方财富全球指数公开行情接口", "data": result}, ensure_ascii=False))

if __name__ == "__main__":
    sys.exit(main())
