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
import os
import plistlib
import re
import subprocess
import sys
import time
import socket
import threading
import statistics
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DAEMON = "http://127.0.0.1:8888"
APP_PACKAGE = "com.lbzz.servicemanager"   # 守护程序：手指跟踪页在它的工具页里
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


def app_alive(base_url: str) -> bool:
    status, body = http_get(f"{base_url}/info")
    return status == 200 and b'"frames"' in body


def local_port_available(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def stream_base_url(serial: str, ip: str) -> tuple[str, bool]:
    """局域网不可达时使用 adb forward；不占用或覆盖其他程序的本地端口。"""
    lan = f"http://{ip}:8080"
    if app_alive(lan):
        return lan, False
    forwards = subprocess.run(["adb", "forward", "--list"], capture_output=True,
                              text=True, timeout=15).stdout.splitlines()
    expected = f"{serial} tcp:18080 tcp:8080"
    if expected not in forwards:
        if not local_port_available(18080):
            raise RuntimeError("本机 18080 端口已被占用，无法建立平板 adb 转发")
        subprocess.run(["adb", "-s", serial, "forward", "tcp:18080", "tcp:8080"],
                       check=True, capture_output=True, text=True, timeout=15)
    forwarded = "http://127.0.0.1:18080"
    for _ in range(8):
        if app_alive(forwarded):
            print("[ok] 平板局域网接口不可达，已改用 adb 转发")
            return forwarded, True
        time.sleep(0.5)
    raise RuntimeError("平板采集端 8080 不可访问（局域网与 adb 转发均失败）")


def calibrate_clock(base_url: str, samples: int = 30) -> tuple[int, float]:
    """Estimate Android elapsedRealtime - Mac monotonic offset using minimum-RTT pings."""
    pairs = []
    for _ in range(samples):
        start_ns = time.monotonic_ns()
        status, body = http_get(f"{base_url}/clock", timeout=3)
        end_ns = time.monotonic_ns()
        if status != 200:
            continue
        try:
            phone_ns = int(json.loads(body).get("bootNs", 0))
        except (ValueError, TypeError, json.JSONDecodeError):
            continue
        if phone_ns > 0:
            pairs.append((end_ns - start_ns, phone_ns - (start_ns + end_ns) // 2))
        time.sleep(0.01)
    if not pairs:
        raise RuntimeError("无法同步平板与 Mac 单调时钟，不能计算端到端延迟")
    rtt_ns, offset_ns = min(pairs, key=lambda pair: pair[0])
    return offset_ns, rtt_ns / 1e6


class DrawLatencySampler:
    """Low-rate sampler for Android's per-frame CameraX-capture-to-onDraw stats."""
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.stop_event = threading.Event()
        self.latest = {}
        self.thread = threading.Thread(target=self._run, name="vog-draw-latency", daemon=True)
        self.thread.start()

    def _run(self):
        last_samples = -1
        while not self.stop_event.wait(0.5):
            code, body = http_get(f"{self.base_url}/timing", timeout=2)
            if code != 200:
                continue
            try:
                data = json.loads(body)
            except (ValueError, json.JSONDecodeError):
                continue
            self.latest = data
            n = int(data.get("samples", 0))
            if n and n != last_samples:
                last_samples = n
                print("[draw] capture→平板绘制 "
                      f"P50={data.get('captureToDrawP50Ms', -1)} ms "
                      f"P95={data.get('captureToDrawP95Ms', -1)} ms "
                      f"（{n} 帧）")

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=2)


def ensure_app(ip: str, serial: str | None = None) -> None:
    lan = f"http://{ip}:8080"
    if app_alive(lan):
        print(f"[ok] 采集端已在运行: {ip}")
        return
    if serial:
        installed = subprocess.run(["adb", "-s", serial, "shell", "pm", "path", APP_PACKAGE],
                                   capture_output=True, text=True, timeout=15).stdout.strip()
        if installed:
            print("[..] 守护程序已安装但局域网接口不可达，重新启动手指跟踪页后检查 USB 转发")
            subprocess.run(["adb", "-s", serial, "shell", "am", "start", "-n",
                            f"{APP_PACKAGE}/.FingerTrackActivity"],
                           capture_output=True, text=True, timeout=15)
            return
    print("[..] 守护程序未安装，通过守护工具构建+安装+启动")
    payload = json.dumps({"project": "service-manager"}).encode()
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


def make_mark_sender(base_url: str):
    """把电脑端算出的指尖坐标实时回传给平板 App，让它在画面上画标记。"""
    url = f"{base_url}/mark"
    state = {"sent": 0, "fail": 0, "last": ""}

    state["active"] = False

    def send(rec):
        if not rec.get("ok"):
            if not state["active"]:
                return
            state["active"] = False
            body = json.dumps({"clear": True,
                               "frameId": rec.get("source_frame_id", rec.get("frame", -1)),
                               "captureNs": rec.get("capture_ns", 0)}).encode()
        else:
            state["active"] = True
            body = json.dumps({
                "x": rec["x"], "y": rec["y"],
                "conf": rec.get("conf", 0.0),
                "speed": rec.get("speed", math.hypot(rec.get("vx", 0.0), rec.get("vy", 0.0))),
                "frameId": rec.get("source_frame_id", rec.get("frame", -1)),
                "captureNs": rec.get("capture_ns", 0),
            }).encode()
        req = urllib.request.Request(url, data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with OPENER.open(req, timeout=3) as resp:
                result = resp.read().decode("utf-8", "ignore").strip()
            try:
                ack = json.loads(result)
            except json.JSONDecodeError:
                ack = {"ok": result == "ok"}
            if ack.get("ok"):
                state["sent"] += 1
                state["last"] = "ok"
                return {"recv_ns": ack.get("recvNs", 0), "mark_http_ms": None}
            state["fail"] += 1
            state["last"] = str(ack.get("reason", result or "empty response"))
        except Exception as exc:
            state["fail"] += 1
            state["last"] = f"{type(exc).__name__}: {exc}"

    send.state = state  # type: ignore[attr-defined]
    return send


CONTROL_PORT = 18889
CONTROL_LABEL = "com.lbzz.vog-controller"
_control_lock = threading.RLock()
_control_state = {
    "requested": False, "running": False, "state": "等待平板", "error": "",
    "detections": "", "serial": "", "process": None,
}


def _control_snapshot() -> dict:
    with _control_lock:
        process = _control_state["process"]
        live = process is not None and process.poll() is None
        _control_state["running"] = live
        return {
            "connected": True,
            "requested": bool(_control_state["requested"]),
            "running": live,
            "state": _control_state["state"],
            "error": _control_state["error"],
            "detections": _control_state["detections"],
        }


def _set_control_state(**values) -> None:
    with _control_lock:
        _control_state.update(values)


def _ensure_reverse(serial: str) -> None:
    # `adb reverse` is persistent for the ADB session; don't query reverse --list every few seconds.
    subprocess.run(["adb", "-s", serial, "reverse", f"tcp:{CONTROL_PORT}",
                    f"tcp:{CONTROL_PORT}"], check=True, capture_output=True,
                   text=True, timeout=5)


def _clear_pad_marker() -> None:
    payload = json.dumps({"clear": True}).encode()
    request = urllib.request.Request("http://127.0.0.1:18080/mark", data=payload,
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with OPENER.open(request, timeout=2) as response:
            response.read()
    except Exception:
        pass


def _watch_algorithm(process: subprocess.Popen) -> None:
    pattern = re.compile(r"\[live\] frame (\d+) \| detect (\d+)/30")
    try:
        if process.stdout:
            for raw in process.stdout:
                line = raw.rstrip()
                print("[algorithm]", line, flush=True)
                match = pattern.search(line)
                if match:
                    frame, detected = match.groups()
                    ratio = int(detected) / 30
                    state = "正在识别并标记" if ratio >= 0.5 else "等待手指进入画面"
                    _set_control_state(state=state, detections=f"最近30帧 {detected}/30", error="")
    finally:
        code = process.poll()
        with _control_lock:
            if _control_state.get("process") is process:
                _control_state["process"] = None
                _control_state["running"] = False
                if _control_state["requested"]:
                    _control_state["requested"] = False
                    _control_state["state"] = "算法已退出"
                    _control_state["error"] = f"追踪进程退出码 {code}"
                else:
                    _control_state["state"] = "算法已停止"
                    _control_state["error"] = ""


def _start_algorithm() -> None:
    try:
        devices = adb_devices()
        if not devices:
            raise RuntimeError("Mac 没有授权连接的平板，无法读取相机画面")
        serial = devices[0]
        ip = device_ip(serial)
        if not ip:
            raise RuntimeError("无法读取平板 WLAN 地址")
        _ensure_reverse(serial)
        ensure_app(ip, serial)
        # 建立可供停止命令清除标记的回传隧道，也让子进程复用同一链路。
        stream_base_url(serial, ip)
        command = [sys.executable, "-u", str(HERE / "run_tablet_capture.py"),
                   "--camera", "back", "--detector", "mediapipe", "--no-window", "--no-record"]
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        with _control_lock:
            if not _control_state["requested"]:
                return
            process = subprocess.Popen(command, cwd=str(HERE), stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)
            _control_state.update(process=process, running=True, serial=serial,
                                  state="启动相机和识别模型…", error="", detections="")
        threading.Thread(target=_watch_algorithm, args=(process,),
                         name="vog-algorithm-output", daemon=True).start()
    except Exception as exc:
        _set_control_state(requested=False, running=False, process=None,
                           state="算法启动失败", error=str(exc))
        print("[controller] start failed:", repr(exc), flush=True)


def _stop_algorithm() -> None:
    with _control_lock:
        process = _control_state.get("process")
    _clear_pad_marker()
    if process is not None and process.poll() is None:
        try:
            process.terminate()
            process.wait(timeout=4)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
    _set_control_state(process=None, running=False, requested=False,
                       state="算法已停止", error="", detections="")


def _controller_request(enabled: bool) -> None:
    with _control_lock:
        _control_state["requested"] = enabled
        _control_state["error"] = ""
        _control_state["state"] = "正在启动算法…" if enabled else "正在停止算法…"
    target = _start_algorithm if enabled else _stop_algorithm
    threading.Thread(target=target, name="vog-algorithm-control", daemon=True).start()


class _ControllerHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[controller-http]", fmt % args, flush=True)

    def _reply(self, code: int, value: dict):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if urllib.parse.urlparse(self.path).path in ("/health", "/algorithm/status"):
            self._reply(200, _control_snapshot())
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self):
        if urllib.parse.urlparse(self.path).path != "/algorithm":
            self._reply(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            enabled = request.get("enabled")
            if not isinstance(enabled, bool):
                raise ValueError("enabled must be boolean")
        except Exception as exc:
            self._reply(400, {"error": str(exc)})
            return
        current = _control_snapshot()
        if enabled != current["requested"]:
            _controller_request(enabled)
        self._reply(202, _control_snapshot())


def run_controller() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", CONTROL_PORT), _ControllerHandler)
    server.daemon_threads = True
    print(f"[controller] listening on 127.0.0.1:{CONTROL_PORT}", flush=True)

    def keep_reverse_alive():
        mapped = set()
        while True:
            connected = set(adb_devices())
            mapped.intersection_update(connected)
            for serial in connected - mapped:
                try:
                    _ensure_reverse(serial)
                    mapped.add(serial)
                    print(f"[controller] reverse tunnel ready for {serial}", flush=True)
                except Exception as exc:
                    print("[controller] adb reverse:", str(exc)[:180], flush=True)
            time.sleep(8)

    threading.Thread(target=keep_reverse_alive, name="vog-adb-reverse", daemon=True).start()
    server.serve_forever(poll_interval=0.5)


def install_controller_agent() -> None:
    python = sys.executable
    script = str(HERE / "run_tablet_capture.py")
    label = CONTROL_LABEL
    logs = Path.home() / "Library" / "Logs" / "VOGCapture"
    logs.mkdir(parents=True, exist_ok=True)
    agent = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    agent.parent.mkdir(parents=True, exist_ok=True)
    config = {
        "Label": label,
        "ProgramArguments": [python, "-u", script, "--controller"],
        "WorkingDirectory": str(HERE),
        "RunAtLoad": True,
        "KeepAlive": True,
        "EnvironmentVariables": {"PATH": os.environ.get("PATH",
                                                          str(Path.home() / "AI/assets/runtime/android-sdk/15641748/platform-tools")
                                                          + ":/usr/bin:/bin:/usr/sbin:/sbin"),
                                 "PYTHONUNBUFFERED": "1"},
        "StandardOutPath": str(logs / "controller.log"),
        "StandardErrorPath": str(logs / "controller.log"),
    }
    agent.write_bytes(plistlib.dumps(config))
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{label}"], capture_output=True, text=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(agent)], check=True, capture_output=True, text=True)
    subprocess.run(["launchctl", "kickstart", "-k", f"{domain}/{label}"], check=True,
                   capture_output=True, text=True)
    print(f"[controller] launch agent installed and started: {agent}")


def main() -> None:
    ap = argparse.ArgumentParser(description="平板摄像头 → 电脑端指尖追踪")
    ap.add_argument("ip", nargs="?", default=None, help="平板 IP（默认从 adb 在线设备读取）")
    ap.add_argument("--camera", default="back", choices=["front", "back"])
    ap.add_argument("--no-window", action="store_true", help="不显示实时窗口")
    ap.add_argument("--no-mark", action="store_true", help="不把标记回传给平板 App")
    ap.add_argument("--max-frames", type=int, default=None)
    ap.add_argument("--out", default=None, help="输出前缀")
    ap.add_argument("--no-record", action="store_true", help="只实时追踪，不落盘视频/CSV/轨迹图")
    ap.add_argument("--controller", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--install-controller", action="store_true", help="安装并启动 Mac 端控制服务")
    ap.add_argument("--detector", choices=["geometry", "mediapipe"], default="mediapipe",
                    help="识别方式：geometry 为旧几何法，mediapipe 为手部关键点模型")
    ap.add_argument("--finger", default="index",
                    choices=["thumb", "index", "middle", "ring", "pinky"],
                    help="MediaPipe 模式跟踪哪根手指")
    args = ap.parse_args()

    if args.install_controller:
        install_controller_agent()
        return
    if args.controller:
        run_controller()
        return

    ip = args.ip
    serial = None
    for candidate in adb_devices():
        candidate_ip = device_ip(candidate)
        if candidate_ip and (not ip or ip == candidate_ip):
            ip, serial = candidate_ip, candidate
            print(f"[ok] 平板 {serial} 的局域网地址: {ip}")
            break
    if not ip:
        print("[fail] 找不到平板的 IP，请用参数直接给 IP")
        sys.exit(1)

    ensure_app(ip, serial)
    try:
        base_url, forwarded = stream_base_url(serial, ip) if serial else (f"http://{ip}:8080", False)
    except Exception as exc:
        print("[fail] 采集端不可访问:", exc)
        sys.exit(1)
    camera_status, _ = http_get(f"{base_url}/camera?side={args.camera}")
    if camera_status != 200:
        print(f"[fail] 切换相机失败: HTTP {camera_status}")
        sys.exit(1)
    time.sleep(1.5)
    status, body = http_get(f"{base_url}/status")
    print("[状态]", body.decode("utf-8", "ignore").replace("\n", " | ") if body else "-")

    clock_offset_ns, clock_rtt_ms = calibrate_clock(base_url)
    print(f"[clock] 手机-电脑单调时钟偏移已校准；最小往返 {clock_rtt_ms:.2f} ms")
    draw_sampler = DrawLatencySampler(base_url)
    out = None if args.no_record else (Path(args.out) if args.out else HERE / "out" / f"tablet_{time.strftime('%H%M%S')}")
    sender = make_mark_sender(base_url) if not args.no_mark else None
    # MediaPipe consumes only the newest JPEG per request; this avoids stale frames queueing in TCP.
    stream = f"{base_url}/next.jpg" if args.detector == "mediapipe" else f"{base_url}/stream"
    try:
        if args.detector == "mediapipe":
            import hand_tracker as ht
            rows = ht.run(stream, out, show=not args.no_window, finger=args.finger,
                          max_frames=args.max_frames, on_frame=sender, rotate="none",
                          capture_clock_offset_ns=clock_offset_ns)
        else:
            import fingertip_tracker as ft
            rows = ft.run_video(stream, out, show=not args.no_window,
                                max_frames=args.max_frames, on_frame=sender)
    finally:
        draw_sampler.close()
    ok = [r for r in rows if r.get("ok")]
    print(f"\n处理 {len(rows)} 帧，检出 {len(ok)} 帧（{len(ok)/max(1,len(rows))*100:.1f}%），"
          f"平均置信度 {sum(r['conf'] for r in ok)/max(1,len(ok)):.2f}")
    if args.detector == "mediapipe" and ok:
        def report_metric(name, key):
            vals = sorted(float(r[key]) for r in ok if r.get(key) not in (None, "") and float(r[key]) > 0)
            if vals:
                p50 = vals[int((len(vals) - 1) * 0.50)]
                p95 = vals[int((len(vals) - 1) * 0.95)]
                print(f"{name}: P50 {p50:.1f} ms / P95 {p95:.1f} ms（{len(vals)} 帧）")
        print("\n[实时延迟分段]")
        report_metric("相机采集→Mac收到完整 JPEG", "capture_age_ms")
        report_metric("Mac MediaPipe 推理", "inference_ms")
        report_metric("相机采集→平板收到指尖标记", "capture_to_mark_receive_ms")
        report_metric("Mac→平板标记 HTTP 往返", "mark_http_ms")
        if draw_sampler.latest:
            print("相机采集→平板 onDraw 绘制：", draw_sampler.latest)
    if sender is not None:
        print(f"回传标记: 成功 {sender.state['sent']} 帧，失败 {sender.state['fail']} 帧，最近状态 {sender.state['last']}"
              f"（平板画面上的圈就是电脑端算出来的指尖）")
    if out is not None:
        print(f"输出: {out}.csv / {out}.png / {out}.mp4")


if __name__ == "__main__":
    main()
