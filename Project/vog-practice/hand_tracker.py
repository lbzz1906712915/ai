#!/usr/bin/env python3
"""手部关键点追踪器 —— 用 MediaPipe Hand Landmarker 直接拿指尖，实时画出运动轨迹。

为什么另起一个脚本：几何法（fingertip_tracker.py）在真实肤色 + 大面积暖色背景上会把
整幅画面当成一块肤色，指尖定位完全失效。这里换一条路：让训练好的手部关键点模型直接给出
21 个手部关键点，指尖就是其中之一，稳定且不受背景干扰；再叠一层时间域滤波与轨迹绘制，
就能做到「摄像头对着手 → 识别到手指 → 移动时留下轨迹」。

关键点编号（MediaPipe 标准）：
    0 腕  1-4 拇指  5-8 食指(8=食指尖)  9-12 中指(12=指尖)
    13-16 无名指(16=指尖)  17-20 小指(20=指尖)

用法：
    python hand_tracker.py --source 0 --show --out out/live   # 摄像头
    python hand_tracker.py --source clip.mp4 --out out/clip    # 离线视频
    python hand_tracker.py --source http://<平板IP>:8080/stream --out out/tablet
"""
from __future__ import annotations

import argparse
import csv
import http.client
import math
import time
from pathlib import Path
from urllib.parse import urlsplit

import cv2
import numpy as np

try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision
except ImportError:  # 缺依赖时给一句人话提示
    raise SystemExit(
        "缺少 mediapipe。请用带依赖的解释器运行：\n"
        "  ./.venv-mp/bin/python hand_tracker.py ...\n"
        "或安装： pip install 'mediapipe==0.10.14' 'numpy<2'"
    )

HERE = Path(__file__).resolve().parent
MODEL_CANDIDATES = [
    HERE / "models" / "hand_landmarker.task",
    HERE / "hand_landmarker.task",
    Path.home() / ".cache" / "hand_landmarker.task",
]

TRAIL_LEN = 120        # 轨迹保留点数（约 4 秒 @30fps）
SMOOTH_ALPHA = 0.5    # 位置指数平滑系数
MIN_MOVE_PX = 1.5     # 小于这个位移视为手没动，轨迹不更新

# 五个指尖的关键点索引
FINGER_TIPS = {"thumb": 4, "index": 8, "middle": 12, "ring": 16, "pinky": 20}


def find_model() -> Path:
    for p in MODEL_CANDIDATES:
        if p.exists():
            return p
    raise SystemExit(
        "找不到 hand_landmarker.task 模型文件。下载地址：\n"
        "  https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task\n"
        "放到 " + str(HERE / "models" / "hand_landmarker.task")
    )


class HandTracker:
    """封装 MediaPipe 手部关键点模型 + 时间域滤波。"""

    def __init__(self, model_path: Path, finger: str = "index", num_hands: int = 2):
        self.tip_index = FINGER_TIPS[finger]
        self.finger = finger
        options = vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=num_hands,
            min_hand_detection_confidence=0.4,
            min_hand_presence_confidence=0.4,
            min_tracking_confidence=0.4,
        )
        self.landmarker = vision.HandLandmarker.create_from_options(options)
        self.smooth: tuple[float, float] | None = None
        self.trail: list = []          # 轨迹点，None 表示断点
        self.trail_len = TRAIL_LEN

    def detect(self, bgr: np.ndarray, ts_ms: int, smooth: bool = True) -> dict | None:
        """返回该帧的指尖坐标（像素坐标）；没检出手返回 None。

        smooth=False 时跳过内部指数平滑、返回模型原始点，
        供外部自己做滤波（如算法服务的 alpha-beta 匀速跟踪）。
        """
        h, w = bgr.shape[:2]
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self.landmarker.detect_for_video(image, ts_ms)
        if not result.hand_landmarks:
            self.smooth = None
            return None
        # 多手时选面积最大的手，避免画面中心附近的噪点误抢目标。
        best_index = max(
            range(len(result.hand_landmarks)),
            key=lambda i: (max(p.x for p in result.hand_landmarks[i]) - min(p.x for p in result.hand_landmarks[i]))
            * (max(p.y for p in result.hand_landmarks[i]) - min(p.y for p in result.hand_landmarks[i]))
        )
        hand = result.hand_landmarks[best_index]
        tip = hand[self.tip_index]
        px = float(np.clip(tip.x, 0.0, 1.0) * w)
        py = float(np.clip(tip.y, 0.0, 1.0) * h)
        if smooth:
            if self.smooth is not None:
                px = SMOOTH_ALPHA * px + (1 - SMOOTH_ALPHA) * self.smooth[0]
                py = SMOOTH_ALPHA * py + (1 - SMOOTH_ALPHA) * self.smooth[1]
            self.smooth = (px, py)
        # Tasks API 没有在结果中公开逐帧 hand-presence 分数；成功检出用 1 表示，未检出用 0。
        return {"x": px, "y": py, "hand": hand, "conf": 1.0}

    def push_trail(self, x: float, y: float) -> None:
        """把新位置写进轨迹；抖动太小就不写，避免轨迹被噪声撑爆。"""
        if self.trail and self.trail[-1] is not None:
            if math.hypot(x - self.trail[-1][0], y - self.trail[-1][1]) < MIN_MOVE_PX:
                return
        self.trail.append((x, y))
        if len(self.trail) > self.trail_len:
            self.trail.pop(0)

    def break_trail(self) -> None:
        if self.trail and self.trail[-1] is not None:
            self.trail.append(None)


def draw_trail(overlay: np.ndarray, trail: list, color=(0, 200, 255)) -> None:
    """画渐隐轨迹带；整条轨迹只混合一次，避免实时模式每段复制整帧。"""
    n = len(trail)
    layer = overlay.copy()
    drawn = False
    for i in range(n - 1):
        a, b = trail[i], trail[i + 1]
        if a is None or b is None:
            continue
        age = (n - 1 - i) / max(1, n - 1)
        strength = 0.18 + 0.82 * (1.0 - age) ** 1.4
        thick = max(1, int(round(1 + 5 * (1.0 - age))))
        shade = tuple(int(c * strength) for c in color)
        cv2.line(layer, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])),
                 shade, thick, cv2.LINE_AA)
        drawn = True
    if drawn:
        cv2.addWeighted(layer, 0.82, overlay, 0.18, 0, overlay)
        p = trail[-1]
        if p is not None:
            cv2.circle(overlay, (int(p[0]), int(p[1])), 10, (0, 0, 255), 2, cv2.LINE_AA)


def draw_hand(overlay: np.ndarray, hand, w: int, h: int) -> None:
    """把 21 个关键点和骨架画出来，方便核对模型跟得对不对。"""
    edges = [(0, 1), (1, 2), (2, 3), (3, 4),
             (0, 5), (5, 6), (6, 7), (7, 8),
             (5, 9), (9, 10), (10, 11), (11, 12),
             (9, 13), (13, 14), (14, 15), (15, 16),
             (13, 17), (17, 18), (18, 19), (19, 20), (0, 17)]
    pts = [(int(p.x * w), int(p.y * h)) for p in hand]
    for a, b in edges:
        cv2.line(overlay, pts[a], pts[b], (0, 220, 0), 2, cv2.LINE_AA)
    for i, p in enumerate(pts):
        cv2.circle(overlay, p, 3, (255, 255, 0), -1, cv2.LINE_AA)


class MjpegFrameSource:
    """读取带 CameraX 时间戳的最新帧，不允许旧 JPEG 在 TCP 缓冲区排队。"""
    def __init__(self, url: str):
        parsed = urlsplit(url)
        if parsed.scheme != "http":
            raise ValueError("带时间戳的 MJPEG 计量目前要求 HTTP 流")
        self.host = parsed.hostname
        self.port = parsed.port or 80
        self.path = parsed.path or "/stream"
        self.query = parsed.query
        self.latest_poll = self.path.endswith("/next.jpg")
        self.after_id = -1
        self.conn = None
        self.response = None
        self.stream = None
        if not self.latest_poll:
            self.conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
            path = self.path + ("?" + self.query if self.query else "")
            self.conn.request("GET", path, headers={"Connection": "keep-alive", "Accept": "multipart/x-mixed-replace"})
            self.response = self.conn.getresponse()
            if self.response.status != 200:
                raise RuntimeError(f"MJPEG HTTP {self.response.status}: {self.response.reason}")
            self.stream = self.response.fp
            content_type = self.response.getheader("Content-Type", "")
            boundary = next((p.split("=", 1)[1].strip().strip('"') for p in content_type.split(";") if "boundary=" in p), "frame")
            self.boundary = ("--" + boundary).encode("ascii")

    def _decode(self, payload: bytes, headers: dict):
        read_ns = time.monotonic_ns()
        decode_start = time.monotonic_ns()
        frame = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_COLOR)
        decode_ms = (time.monotonic_ns() - decode_start) / 1e6
        return frame, {
            "source_frame_id": int(headers.get("x-frame-id", "-1")),
            "capture_ns": int(headers.get("x-capture-ns", "0")),
            "read_ns": read_ns,
            "jpeg_decode_ms": decode_ms,
        }

    def read(self):
        if self.latest_poll:
            conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
            path = f"{self.path}?after={self.after_id}"
            if self.query:
                path += "&" + self.query
            try:
                conn.request("GET", path, headers={"Connection": "close", "Accept": "image/jpeg"})
                response = conn.getresponse()
                if response.status == 204:
                    response.read()
                    return None
                if response.status != 200:
                    raise RuntimeError(f"latest-frame HTTP {response.status}: {response.reason}")
                headers = {k.lower(): v for k, v in response.getheaders()}
                payload = response.read()
                self.after_id = int(headers.get("x-frame-id", self.after_id))
                return self._decode(payload, headers)
            finally:
                conn.close()

        while True:
            line = self.stream.readline()
            if not line:
                return None
            if line.strip() == self.boundary:
                break
        headers = {}
        while True:
            line = self.stream.readline()
            if not line:
                return None
            line = line.rstrip(b"\r\n")
            if not line:
                break
            key, sep, value = line.partition(b":")
            if sep:
                headers[key.decode("ascii", "ignore").lower()] = value.strip().decode("ascii", "ignore")
        try:
            count = int(headers["content-length"])
        except (KeyError, ValueError):
            return None
        payload = self.stream.read(count)
        if len(payload) != count:
            return None
        self.stream.read(2)
        return self._decode(payload, headers)

    def release(self):
        try:
            if self.response:
                self.response.close()
            if self.conn:
                self.conn.close()
        except Exception:
            pass


def open_source(src):
    if isinstance(src, str) and src.lower().startswith(("http://", "https://", "rtsp://")):
        cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    else:
        cap = cv2.VideoCapture(src if not str(src).isdigit() else int(src))
    if not cap.isOpened():
        raise SystemExit(f"无法打开视频源: {src}")
    return cap


def video_rotation(src) -> int:
    """返回媒体元数据要求的旋转角；实时设备和网络流不旋转。"""
    if not isinstance(src, str) or src.isdigit() or src.lower().startswith(("http://", "https://", "rtsp://")):
        return 0
    import shutil
    import subprocess
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0
    try:
        result = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream_side_data=rotation", "-of", "csv=p=0", src],
            capture_output=True, text=True, timeout=15, check=True)
        return int(round(float(result.stdout.strip()))) % 360 if result.stdout.strip() else 0
    except Exception:
        return 0


def rotate_frame(frame: np.ndarray, rotation: int) -> np.ndarray:
    # ffprobe 的 rotation=90 表示显示时顺时针转 90°；校正后关键点方向为腕部在指尖下方。
    if rotation == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if rotation == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if rotation == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def run(src, out_prefix: Path | None, show: bool, finger: str,
        max_frames: int | None = None, on_frame=None, rotate: str = "auto",
        capture_clock_offset_ns: int = 0) -> list:
    model = find_model()
    tracker = HandTracker(model, finger=finger)
    mjpeg = MjpegFrameSource(src) if isinstance(src, str) and src.lower().startswith("http://") else None
    cap = None if mjpeg else open_source(src)
    fps = (cap.get(cv2.CAP_PROP_FPS) or 30) if cap else 30.0
    if rotate == "auto":
        rotation = video_rotation(src)
    elif rotate == "none":
        rotation = 0
    else:
        rotation = int(rotate)
    writer = None
    rows: list = []
    shown = 0
    stat_mark = 0
    prev_xy = None
    last_ts = -1
    while True:
        frame_meta = {}
        if mjpeg:
            packet = mjpeg.read()
            if packet is None:
                break
            frame, frame_meta = packet
            ok = frame is not None
        else:
            ok, frame = cap.read()
        if not ok:
            break
        frame = rotate_frame(frame, rotation)
        h, w = frame.shape[:2]  # CAP_PROP_FRAME_WIDTH 在带旋转元数据的视频上会颠倒
        if writer is None and out_prefix is not None:
            out_prefix.parent.mkdir(parents=True, exist_ok=True)
            writer = cv2.VideoWriter(str(out_prefix.with_suffix(".mp4")),
                                     cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        ts = max(last_ts + 1, int(shown * 1000 / max(1.0, fps)))
        last_ts = ts
        inference_start_ns = time.monotonic_ns()
        det = tracker.detect(frame, ts)
        inference_ms = (time.monotonic_ns() - inference_start_ns) / 1e6
        capture_ns = int(frame_meta.get("capture_ns", 0))
        read_ns = int(frame_meta.get("read_ns", time.monotonic_ns()))
        frame_age_ms = ((read_ns + capture_clock_offset_ns - capture_ns) / 1e6
                        if capture_ns > 0 and capture_clock_offset_ns else 0.0)
        rec = {
            "t": time.time(), "frame": shown, "ok": det is not None,
            "width": w, "height": h,
            "source_frame_id": int(frame_meta.get("source_frame_id", shown)),
            "capture_ns": capture_ns,
            "read_ns": read_ns,
            "capture_age_ms": frame_age_ms,
            "jpeg_decode_ms": float(frame_meta.get("jpeg_decode_ms", 0.0)),
            "inference_ms": inference_ms,
        }
        overlay = frame.copy()
        if det is None:
            tracker.break_trail()
            prev_xy = None
            rec.update({"x": 0.0, "y": 0.0, "vx": 0.0, "vy": 0.0,
                        "speed": 0.0, "conf": 0.0})
        else:
            x, y = det["x"], det["y"]
            tracker.push_trail(x, y)
            vx = vy = 0.0
            if prev_xy is not None:
                dt = max(1.0 / fps, (ts - prev_xy[2]) / 1000.0)
                vx = (x - prev_xy[0]) / dt
                vy = (y - prev_xy[1]) / dt
            prev_xy = (x, y, ts)
            speed = math.hypot(vx, vy)
            rec.update({"x": x, "y": y, "vx": vx, "vy": vy,
                        "speed": speed, "conf": det["conf"]})
            draw_hand(overlay, det["hand"], w, h)
            draw_trail(overlay, tracker.trail)
            cv2.putText(overlay, f"{finger} tip", (14, 34),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2, cv2.LINE_AA)
            cv2.putText(overlay, f"{speed:.0f} px/s", (14, 66),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 220, 0), 2, cv2.LINE_AA)
        rows.append(rec)
        if out_prefix is None and len(rows) > 300:
            del rows[:-300]
        if on_frame is not None:
            try:
                mark_start_ns = time.monotonic_ns()
                ack = on_frame(rec)
                rec["mark_http_ms"] = (time.monotonic_ns() - mark_start_ns) / 1e6
                if isinstance(ack, dict):
                    recv_ns = int(ack.get("recv_ns", 0))
                    rec["android_mark_receive_ns"] = recv_ns
                    rec["capture_to_mark_receive_ms"] = (
                        (recv_ns - capture_ns) / 1e6 if recv_ns and capture_ns else 0.0
                    )
            except Exception as exc:
                rec["mark_error"] = f"{type(exc).__name__}: {exc}"
        if writer is not None:
            writer.write(overlay)
        if show:
            cv2.imshow("hand tracker", overlay)
            if cv2.waitKey(1) & 0xFF == 27:
                break
        shown += 1
        if shown - stat_mark >= 30:
            stat_mark = shown
            win = rows[-30:]
            det_n = sum(1 for r in win if r["ok"])
            hits = [r for r in win if r["ok"]]
            def med(key):
                vals = sorted(float(r[key]) for r in hits if r.get(key, 0) > 0)
                return f"{vals[len(vals)//2]:.1f}" if vals else "n/a"
            print(f"[live] frame {shown} | detect {det_n}/30 | "
                  f"capture→Mac p50 {med('capture_age_ms')}ms | "
                  f"MediaPipe p50 {med('inference_ms')}ms | "
                  f"POST p50 {med('mark_http_ms')}ms | "
                  f"capture→tablet receive p50 {med('capture_to_mark_receive_ms')}ms")
        if max_frames and shown >= max_frames:
            break
    if mjpeg:
        mjpeg.release()
    elif cap is not None:
        cap.release()
    if writer is not None:
        writer.release()
    if show:
        cv2.destroyAllWindows()
    if out_prefix is not None:
        write_outputs(rows, out_prefix)
    return rows


def write_outputs(rows: list, out_prefix: Path) -> None:
    fields = ["frame", "source_frame_id", "capture_ns", "x", "y", "vx", "vy", "speed", "ok",
              "capture_age_ms", "jpeg_decode_ms", "inference_ms", "mark_http_ms",
              "android_mark_receive_ns", "capture_to_mark_receive_ms"]
    with out_prefix.with_suffix(".csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({key: r.get(key, "") for key in fields})
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        pts = [(r["x"], r["y"]) for r in rows if r["ok"]]
        sp = [r.get("speed", 0) for r in rows]
        fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
        if pts:
            axes[0].plot([p[0] for p in pts], [p[1] for p in pts], "-o", ms=2.5, lw=1)
        axes[0].set_title("Fingertip trajectory (px)")
        axes[0].set_aspect("equal")
        axes[0].invert_yaxis()
        axes[1].plot(sp, lw=1)
        axes[1].set_title("Speed (px/s)")
        axes[1].set_xlabel("frame")
        fig.tight_layout()
        fig.savefig(out_prefix.with_suffix(".png"), dpi=120)
        plt.close(fig)
    except Exception as exc:
        print(f"[warn] 绘图跳过: {exc}")


def main() -> None:
    ap = argparse.ArgumentParser(description="手部关键点追踪器（指尖轨迹）")
    ap.add_argument("--source", default="0", help="视频源：摄像头编号 / 文件路径 / HTTP 流")
    ap.add_argument("--out", default=None, help="输出前缀（生成 .csv/.png/.mp4）")
    ap.add_argument("--show", action="store_true", help="实时显示窗口")
    ap.add_argument("--finger", default="index", choices=list(FINGER_TIPS),
                    help="跟踪哪根手指的指尖")
    ap.add_argument("--max-frames", type=int, default=None)
    ap.add_argument("--rotate", choices=["auto", "none", "90", "180", "270"], default="auto",
                    help="视频方向：默认按手机视频旋转信息自动校正；摄像头/直播流用 none")
    args = ap.parse_args()

    src = int(args.source) if args.source.isdigit() else args.source
    out = Path(args.out) if args.out else None
    rows = run(src, out, args.show, args.finger, args.max_frames, rotate=args.rotate)
    ok = sum(1 for r in rows if r["ok"])
    print(f"处理 {len(rows)} 帧，检出 {ok} 帧（{ok/max(1,len(rows))*100:.1f}%）")
    if out:
        print(f"输出: {out.with_suffix('.csv')} / {out.with_suffix('.png')} / {out.with_suffix('.mp4')}")


if __name__ == "__main__":
    main()
