#!/usr/bin/env python3
"""一键：用平板的摄像头捕捉指尖（识别与计算全部在电脑端）。

流程：
  1. 找到平板（参数给 IP，或从 adb 在线设备里读 wlan0 地址）
  2. 确认平板上的采集端 App 在跑；不在就通过守护工具构建+安装+启动
  3. 拉局域网 MJPEG 流，喂给指尖追踪器，实时显示 + 落盘 CSV/PNG/MP4

用法：
    python run_tablet_capture.py              # 自动找平板，前置摄像头，带画面窗口
    python run_tablet_capture.py 192.168.1.64 --camera back
    python run_tablet_capture.py --no-window  # 无窗口，只出统计与文件
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DAEMON = "http://127.0.0.1:8888"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def adb_devices() -> list[str]:
    try:
        out = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=20).stdout
        return [l.split()[0] for l in out.splitlines()[1:]
                if l.strip() and l.strip().endswith("device")]
    except Exception:
        return []


def device_ip(serial: str) -> str | None:
    try:
        out = subprocess.run(["adb", "-s", serial, "shell",
                              "ip -4 addr show wlan0 | grep inet"],
                             capture_output=True, text=True, timeout=20).stdout
        parts = out.split()
        for i, tok in enumerate(parts):
            if tok == "inet" and i + 1 < len(parts) and "/" in parts[i + 1]:
                return parts[i + 1].split("/")[0]
    except Exception:
        pass
    return None


def http_get(url: str, timeout: float = 5.0):
    try:
        with OPENER.open(url, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception:
        return None, b""


def app_alive(ip: str) -> bool:
    status, body = http_get(f"http://{ip}:8080/info")
    return status == 200 and b'"frames"' in body


def ensure_app(ip: str) -> None:
    if app_alive(ip):
        print(f"[ok] 采集端已在运行: {ip}")
        return
    print("[..] 采集端未运行，通过守护工具构建+安装+启动")
    payload = json.dumps({"project": "vog-capture"}).encode()
    req = urllib.request.Request(f"{DAEMON}/v1/android/build", data=payload,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with OPENER.open(req, timeout=900) as resp:
            body = json.loads(resp.read().decode())
        if not body.get("ok"):
            print("[fail] 守护工具返回失败:", str(body.get("error"))[:300])
            sys.exit(1)
    except Exception as exc:
        print("[fail] 守护工具调用失败:", exc)
        sys.exit(1)
    for _ in range(30):
        time.sleep(1)
        if app_alive(ip):
            print(f"[ok] 采集端已就绪: {ip}")
            return
    print("[fail] 采集端启动后仍无响应")
    sys.exit(1)


def make_mark_sender(ip: str):
    """把电脑端算出的指尖坐标实时回传给平板 App，让它在画面上画标记。"""
    url = f"http://{ip}:8080/mark"
    state = {"sent": 0, "fail": 0}

    def send(rec):
        if not rec.get("ok"):
            return
        body = json.dumps({
            "x": rec["x"], "y": rec["y"],
            "conf": rec.get("conf", 0.0),
            "speed": math.hypot(rec.get("vx", 0.0), rec.get("vy", 0.0)),
        }).encode()
        req = urllib.request.Request(url, data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            OPENER.open(req, timeout=3).read()
            state["sent"] += 1
        except Exception:
            state["fail"] += 1

    send.state = state  # type: ignore[attr-defined]
    return send


def main() -> None:
    ap = argparse.ArgumentParser(description="平板摄像头 → 电脑端指尖追踪")
    ap.add_argument("ip", nargs="?", default=None, help="平板 IP（默认从 adb 在线设备读取）")
    ap.add_argument("--camera", default="front", choices=["front", "back"])
    ap.add_argument("--no-window", action="store_true", help="不显示实时窗口")
    ap.add_argument("--no-mark", action="store_true", help="不把标记回传给平板 App")
    ap.add_argument("--max-frames", type=int, default=None)
    ap.add_argument("--out", default=None, help="输出前缀")
    args = ap.parse_args()

    ip = args.ip
    if not ip:
        for serial in adb_devices():
            ip = device_ip(serial)
            if ip:
                print(f"[ok] 平板 {serial} 的局域网地址: {ip}")
                break
    if not ip:
        print("[fail] 找不到平板的 IP，请用参数直接给 IP")
        sys.exit(1)

    ensure_app(ip)
    http_get(f"http://{ip}:8080/camera?side={args.camera}")
    time.sleep(1.5)
    status, body = http_get(f"http://{ip}:8080/status")
    print("[状态]", body.decode("utf-8", "ignore").replace("\n", " | ") if body else "-")

    import fingertip_tracker as ft
    out = Path(args.out) if args.out else HERE / "out" / f"tablet_{time.strftime('%H%M%S')}"
    sender = make_mark_sender(ip) if not args.no_mark else None
    rows = ft.run_video(f"http://{ip}:8080/stream", out, show=not args.no_window,
                         max_frames=args.max_frames, on_frame=sender)
    ok = [r for r in rows if r.get("ok")]
    print(f"\n处理 {len(rows)} 帧，检出 {len(ok)} 帧（{len(ok)/max(1,len(rows))*100:.1f}%），"
          f"平均置信度 {sum(r['conf'] for r in ok)/max(1,len(ok)):.2f}")
    if sender is not None:
        print(f"回传标记: 成功 {sender.state['sent']} 帧，失败 {sender.state['fail']} 帧"
              f"（平板画面上的圈就是电脑端算出来的指尖）")
    print(f"输出: {out}.csv / {out}.png / {out}.mp4")


if __name__ == "__main__":
    main()
