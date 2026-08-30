#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""费城半导体指数 SOX：东方财富数据中心最近交易日收盘数据。"""
import datetime, json, subprocess, urllib.parse

TZ = datetime.timezone(datetime.timedelta(hours=8))
def now_iso(): return datetime.datetime.now(TZ).isoformat(timespec="seconds")

BASE = "https://datacenter-web.eastmoney.com/api/data/v1/get"

def main():
    params = {
        "reportName":"RPT_INDUSTRY_INDEX",
        "columns":"REPORT_DATE,INDICATOR_VALUE,CHANGE_RATE",
        "filter":"(INDICATOR_ID=\"EMI00055562\")",
        "source":"WEB", "client":"WEB", "pageNumber":"1", "pageSize":"20",
        "sortColumns":"REPORT_DATE", "sortTypes":"-1"
    }
    url = BASE + "?" + urllib.parse.urlencode(params)
    p = subprocess.run(["curl","-LfsS","-m","20","-A","Mozilla/5.0",url],capture_output=True)
    fetched = now_iso()
    if p.returncode:
        print(json.dumps({"fetchedAt":fetched,"source":"东方财富数据中心","error":f"curl rc={p.returncode}","data":[]},ensure_ascii=False)); return 2
    try:
        obj=json.loads(p.stdout.decode("utf-8","replace")); rows=obj["result"]["data"]
        # 页面接口会重复行，按日期去重；取最近日期。
        seen=[]
        for r in rows:
            day=r.get("REPORT_DATE"," ")[:10]
            if day not in seen: seen.append(day)
        rows=[r for r in rows if r.get("REPORT_DATE","")[:10]==seen[0]]
        r=rows[0]
        item={"key":"sox","name":"费城半导体指数","value":r["INDICATOR_VALUE"],"changePct":r.get("CHANGE_RATE"),"unit":"点","dataDate":seen[0],"fetchedAt":fetched,"source":"东方财富数据中心（RPT_INDUSTRY_INDEX）","scope":"最近交易日收盘；非实时行情","isRealtime":False,"timezone":"Asia/Shanghai","sourceKey":"EMI00055562"}
        print(json.dumps({"schemaVersion":"1.1","fetchedAt":fetched,"timezone":"Asia/Shanghai","source":"东方财富数据中心（RPT_INDUSTRY_INDEX）","data":[item]},ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"fetchedAt":fetched,"source":"东方财富数据中心","error":str(e),"data":[]},ensure_ascii=False)); return 2

if __name__ == "__main__": raise SystemExit(main())
