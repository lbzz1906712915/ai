#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上海黄金交易所 Au99.99（常称 Au9999）行情。
官方页面为延时行情，不冒充实时；同时抓当日和前一交易日官方页面计算涨跌。
"""
import datetime, json, re, subprocess, sys

TZ = datetime.timezone(datetime.timedelta(hours=8))
def now_iso(): return datetime.datetime.now(TZ).isoformat(timespec="seconds")

BASE = "http://www.sge.com.cn/sjzx/yshqbg"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"

def page(day):
    url = f"{BASE}?start_date={day}&end_date={day}"
    p = subprocess.run(["curl", "-LfsS", "-m", "15", "-A", UA, url], capture_output=True)
    if p.returncode:
        raise RuntimeError(f"curl rc={p.returncode}")
    return p.stdout.decode("utf-8", errors="replace")

def latest(html, contract="Au99.99"):
    # Restrict parsing to the contract row; this prevents picking another gold product.
    m = re.search(r"<td[^>]*>\s*" + re.escape(contract) + r"\s*</td>(.*?)(?:</tr>)", html, re.S | re.I)
    if not m:
        raise RuntimeError(f"官方页面未找到{contract}")
    nums = re.findall(r">\s*(-?\d+(?:\.\d+)?)\s*<", m.group(1))
    if not nums:
        raise RuntimeError("官方页面未找到最新价")
    return float(nums[0])

def main():
    today = datetime.date.today()
    # 交易所页面显示的是交易日延时行情；逐日回退找最近两个有数据的日期。
    values = []
    for delta in range(0, 8):
        day = (today - datetime.timedelta(days=delta)).isoformat()
        try:
            value = latest(page(day))
            if value > 0:
                values.append((day, value))
                if len(values) == 2: break
        except Exception:
            continue
    fetched = now_iso()
    if not values:
        print(json.dumps({"fetchedAt": fetched, "source": "上海黄金交易所官方延时行情", "error": "未取得Au99.99数据", "data": []}, ensure_ascii=False))
        return 2
    day, value = values[0]
    prev = values[1][1] if len(values) > 1 else None
    change_pct = round((value / prev - 1) * 100, 2) if prev else None
    result = {"key": "au9999", "name": "上海金 Au99.99（Au9999）", "value": value,
              "changePct": change_pct, "unit": "元/克", "dataDate": day,
              "fetchedAt": fetched, "source": "上海黄金交易所官方延时行情",
              "scope": "交易所官方延时行情；非实时行情",
              "previousDataDate": values[1][0] if len(values) > 1 else None,
              "previousValue": prev}
    print(json.dumps({"schemaVersion": "1.0", "fetchedAt": fetched,
                      "source": "上海黄金交易所官方延时行情", "data": [result]}, ensure_ascii=False))

if __name__ == "__main__": sys.exit(main())
