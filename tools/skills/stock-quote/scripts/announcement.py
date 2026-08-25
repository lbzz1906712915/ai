#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股公告检索工具（零 Web Search / 零 TokenHub 额度）
权威一手来源：巨潮资讯网 cninfo.com.cn（证监会指定法定信息披露平台，所有 A 股公告 PDF 原文）
能力：按股票代码列出公告（标题/时间/类型），并可下载指定公告的 PDF 原文并提取正文。
依赖：pypdf（pip3 install pypdf）
用法：
  python3 announcement.py 600346                  # 列出最近公告（默认20条）
  python3 announcement.py 600346 --count 5        # 列5条
  python3 announcement.py 600346 --since 2026-07-01
  python3 announcement.py 600346 --read <n>       # 下载并读取第 n 条公告的正文(N从1)
  python3 announcement.py 600346 --read 2026-038  # 按公告编号读
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
CNINFO = "http://www.cninfo.com.cn"

def http_get(url, data=None, referer=None):
    """data 为 GET 查询串或 POST body（字符串）。用 curl 规避 TLS/UA 风控。"""
    cmd = ["curl", "-s", "-m", "20", "-A", UA, "-X", "POST" if data else "GET"]
    if referer:
        cmd += ["-H", f"Referer: {referer}"]
    if data:
        cmd += ["-H", "Content-Type: application/x-www-form-urlencoded", "--data", data]
    cmd.append(url)
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"curl rc={r.returncode} stderr={r.stderr[:150]}")
    raw = r.stdout.strip()
    if not raw:
        raise RuntimeError("空回复")
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")

def get_org(code, mkt):
    """按代码查 orgId（巨潮内部公司标识）。"""
    t = http_get(f"{CNINFO}/new/information/topSearch/query",
                 data=f"keyWord={code}&maxNum=10",
                 referer="http://www.cninfo.com.cn/")
    j = json.loads(t)
    for item in j:
        if item.get("code") == code:
            return item.get("orgId"), item.get("zwjc")
    # 未精确匹配，往里塞一个
    if j:
        return j[0].get("orgId"), j[0].get("zwjc")
    raise RuntimeError(f"未找到代码 {code} 对应的公司")

def list_announcements(code, count=20, since=None, mkt=None):
    org, name = get_org(code, mkt)
    seDate = f"{since}~{time.strftime('%Y-%m-%d')}" if since else ""
    column = "sse" if str(code).startswith(("6", "9")) else "szse"
    data = (f"pageNum=1&pageSize={count}&column={column}&tabName=fulltext&plate="
            f"&stock={code}%2C{org}&searchkey=&secid=&category=&trade="
            f"&seDate={seDate}&sortName=&sortType=&isHLtitle=true")
    t = http_get(f"{CNINFO}/new/hisAnnouncement/query", data=data,
                 referer="http://www.cninfo.com.cn/")
    j = json.loads(t)
    anns = j.get("announcements") or []
    out = []
    for a in anns:
        out.append({
            "title": a.get("announcementTitle"),
            "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(a.get("announcementTime", 0) / 1000)),
            "adjunctUrl": a.get("adjunctUrl"),
            "adjunctSize": a.get("adjunctSize"),
            "type": a.get("announcementTypeName"),
        })
    return {"code": code, "name": name, "total": j.get("totalAnnouncement"), "announcements": out}

def read_pdf(url, out):
    pdf_url = url if url.startswith("http") else f"http://static.cninfo.com.cn/{url.lstrip('/')}"
    subprocess.run(["curl", "-s", "-m", "30", "-A", UA,
                    "-H", "Referer: http://www.cninfo.com.cn/", pdf_url, "-o", out],
                   capture_output=True)
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        raise RuntimeError("PDF 下载失败")
    try:
        from pypdf import PdfReader
        r = PdfReader(out)
        return "\n".join((p.extract_text() or "") for p in r.pages)
    except ImportError:
        return f"[需要 pypdf 才能提取正文，已下载 PDF 到 {out}]"

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = sys.argv[1:]
    if not args:
        print(json.dumps({"error": "用法: announcement.py <代码> [--count N] [--since YYYY-MM-DD] [--read N|公告编号]"}, ensure_ascii=False))
        sys.exit(1)
    code = args[0]
    count = 20
    since = None
    for i, a in enumerate(flags):
        if a == "--count" and i + 1 < len(flags):
            count = int(flags[i + 1])
        if a == "--since" and i + 1 < len(flags):
            since = flags[i + 1]
    read_sel = None
    if "--read" in flags:
        read_sel = flags[flags.index("--read") + 1]

    if read_sel is None:
        print(json.dumps(list_announcements(code, count, since), ensure_ascii=False))
        return

    # --read：先拉列表找到匹配公告
    lst = list_announcements(code, count, since)
    target = None
    try:
        n = int(read_sel)  # 序号，1-based
        if 1 <= n <= len(lst["announcements"]):
            target = lst["announcements"][n - 1]
    except ValueError:
        # 可能是公告编号，模糊匹配标题
        for a in lst["announcements"]:
            if read_sel in a["title"] or read_sel in str(a.get("adjunctUrl", "")):
                target = a
                break
    if not target:
        print(json.dumps({"error": f"未找到匹配的公告: {read_sel}"}, ensure_ascii=False))
        sys.exit(1)
    tmp = f"/tmp/ann_{code}_{int(time.time())}.pdf"
    text = read_pdf(target["adjunctUrl"], tmp)
    print(json.dumps({"code": code, "title": target["title"], "time": target["time"],
                      "pdf": tmp, "content": text}, ensure_ascii=False))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        sys.exit(2)
