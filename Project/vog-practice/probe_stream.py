#!/usr/bin/env python3
"""探测局域网里可用的相机推流地址，并可直接接上指尖追踪器。

用法：
    python probe_stream.py 192.168.1.64            # 探测并列出可用地址
    python probe_stream.py 192.168.1.64 --run      # 探测后立刻跑指尖追踪
"""
from __future__ import annotations

import argparse
import socket
import sys
import time
import urllib.error
import urllib.request

CANDIDATES = [
    "http://{ip}:8080/stream",
    "http://{ip}:8080/?action=stream",
    "http://{ip}:8080/video",
    "http://{ip}:4747/video",
    "http://{ip}:8080/mjpeg",
]


def reachable(url: str, timeout: float = 3.0) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            head = resp.read(64)
            ctype = resp.headers.get("Content-Type", "")
            return True, f"{resp.status} {ctype} {len(head)}B"
    except urllib.error.HTTPError as exc:
        return True, f"HTTP {exc.code}"
    except Exception as exc:
        return False, type(exc).__name__


def main() -> None:
    ap = argparse.ArgumentParser(description="探测局域网相机推流地址")
    ap.add_argument("ip", help="设备 IP")
    ap.add_argument("--port", type=int, default=None, help="只测这个端口")
    ap.add_argument("--run", action="store_true", help="探测成功后直接跑指尖追踪")
    ap.add_argument("--out", default=None, help="追踪输出前缀")
    args = ap.parse_args()

    found = []
    for tpl in CANDIDATES:
        url = tpl.format(ip=args.ip)
        if args.port and f":{args.port}/" not in url:
            continue
        ok, info = reachable(url)
        print(f"{'OK  ' if ok else 'FAIL'} {url}  {info}")
        if ok:
            found.append(url)

    if not found:
        print("\n没有可用地址。检查：平板上 App 是否在前台运行、是否与电脑同一 Wi-Fi、"
              "系统是否拦截了 App 的网络访问。")
        sys.exit(1)

    if not args.run:
        print("\n可用地址：", found[0])
        return

    import fingertip_tracker as ft
    rows = ft.run_video(found[0], ft.Path(args.out) if args.out else None, show=True)
    ok = [r for r in rows if r.get("ok")]
    print(f"处理 {len(rows)} 帧，检出 {len(ok)} 帧"
          f"（{len(ok)/max(1,len(rows))*100:.1f}%）")


if __name__ == "__main__":
    main()
