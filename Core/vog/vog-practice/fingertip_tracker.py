#!/usr/bin/env python3
"""指尖追踪器 —— 前庭眼动（VOG）几何管线的练手靶子。

为什么用手指练手：手指和瞳孔在几何上同构。
    瞳孔  = 暗色椭圆嵌在亮虹膜上 → 找边界上「暗度」这个标量的极值，再拟合边界求中心
    指尖  = 细长突起伸向背景   → 找边界上「沿手指轴向投影」的极值，再拟合圆帽求顶点
两者都是：掩膜 → 标量场 → 极值 → 亚像素拟合 → 时间序列 → 速度 → 事件检测。
这正是后面做瞳孔检测（椭圆拟合）之前必须先掌握的那一段。

用法：
    python fingertip_tracker.py --source 0            # 实时摄像头
    python fingertip_tracker.py --source clip.mp4      # 离线视频
    python fingertip_tracker.py --selftest             # 无摄像头自检（合成数据）
"""
from __future__ import annotations

import argparse
import csv
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

# --- 肤色阈值（YCrCb）：对光照变化比 HSV 稳定，室内可用 -------------------
Y_MIN, Y_MAX = 60, 255
CR_MIN, CR_MAX = 133, 180
CB_MIN, CB_MAX = 75, 130

MIN_MASK_AREA = 1200        # 太小视为没检出手
MIN_BLOB_AREA = 800         # 单个肤色块的最小面积
PROTRUSION_DEPTH = 4.0      # 采样局部厚度时向内偏移的像素
MOTION_BONUS = 60.0         # 正在运动的像素对突起评分的加成
MOTION_THRESHOLD = 18       # 帧间差分阈值（灰度）
BAND_WIDTH = 1.5            # 指尖圆帽在轴向上的取样带宽（像素）
GAP_LIMIT_MS = 50.0         # 超过此时长的间断，速度不可信
TRAIL_LEN = 90              # 画面上保留的轨迹点数（约 3 秒）


def skin_mask(bgr: np.ndarray) -> np.ndarray:
    """肤色分割：返回 0/1 掩膜。"""
    ycrcb = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    y, cr, cb = cv2.split(ycrcb)
    m = ((y >= Y_MIN) & (y <= Y_MAX)
         & (cr >= CR_MIN) & (cr <= CR_MAX)
         & (cb >= CB_MIN) & (cb <= CB_MAX))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, kernel, iterations=1)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, kernel, iterations=2)
    return m


def _axis_from_points(pts: np.ndarray) -> tuple[float, float]:
    """用轮廓点自身的二阶矩求主轴方向（单位向量）。"""
    m = cv2.moments(pts.reshape(-1, 1, 2).astype(np.float32))
    theta = 0.5 * math.atan2(2 * m["mu11"], m["mu20"] - m["mu02"])
    return math.cos(theta), math.sin(theta)


def _parabola_vertex(x: np.ndarray, y: np.ndarray) -> float:
    """对 y(x) 做抛物面拟合，返回顶点横坐标（亚像素）。"""
    if len(x) < 3:
        return 0.0
    A = np.stack([np.ones_like(x), x, x * x], axis=1)
    try:
        coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    except np.linalg.LinAlgError:
        return 0.0
    a, b, c = coef
    if c <= 1e-9:
        return 0.0
    v = -b / (2 * c)
    return float(v) if abs(v) <= abs(x).max() else 0.0


def _blob_candidates(mask: np.ndarray) -> list[dict]:
    """把掩膜拆成若干肤色块，逐块算出「突起评分」。

    关键思路：**指尖 = 细长突起的最远端**，而不是「最大肤色块的某个极值」。
    所以对每个轮廓点算两个量：
      depth       —— 该点到「厚实主体」（距离变换高值区）的距离，越大越是末端；
      local_thick —— 该点内侧的局部厚度，脸/手掌很厚，指尖很薄。
    score = depth − 2·local_thick，把脸和手掌排除掉，只留下手指尖。
    """
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    out = []
    for cnt in cnts:
        area = cv2.contourArea(cnt)
        if area < MIN_BLOB_AREA:
            continue
        pts = cnt.reshape(-1, 2).astype(np.float64)
        if len(pts) < 12:
            continue
        filled = np.zeros_like(mask)
        cv2.drawContours(filled, [cnt], -1, 1, -1)
        dt = cv2.distanceTransform(filled, cv2.DIST_L2, 5)
        dmax = float(dt.max())
        if dmax < 3.0:
            continue
        core = (dt >= 0.5 * dmax).astype(np.uint8)
        core_dist = cv2.distanceTransform((1 - core).astype(np.uint8), cv2.DIST_L2, 5)
        # 局部厚度：轮廓点向内偏移几像素处的距离变换值
        center = pts.mean(axis=0)
        direction = center - pts
        norm = np.linalg.norm(direction, axis=1, keepdims=True)
        norm[norm < 1e-6] = 1.0
        inner = pts + direction / norm * PROTRUSION_DEPTH
        inner[:, 0] = np.clip(inner[:, 0], 0, mask.shape[1] - 1)
        inner[:, 1] = np.clip(inner[:, 1], 0, mask.shape[0] - 1)
        local_thick = dt[inner[:, 1].astype(int), inner[:, 0].astype(int)]
        depth = core_dist[pts[:, 1].astype(int), pts[:, 0].astype(int)]
        out.append({"pts": pts, "area": area, "dmax": dmax,
                    "score": depth - 2.0 * local_thick,
                    "depth": depth, "local_thick": local_thick})
    return out


def _tip_from_blob(blob: dict, motion_mask: np.ndarray | None) -> dict | None:
    """在一块肤色里定位指尖，并做亚像素拟合。"""
    pts = blob["pts"]
    score = blob["score"].copy()
    if motion_mask is not None:
        hit = motion_mask[pts[:, 1].astype(int), pts[:, 0].astype(int)] > 0
        score = score + np.where(hit, MOTION_BONUS, 0.0)   # 优先跟正在动的那块
    seg = np.linalg.norm(np.roll(pts, -1, axis=0) - pts, axis=1)
    total = float(seg.sum())
    s = np.concatenate([[0.0], np.cumsum(seg)[:-1]])
    ismax = (score > np.roll(score, 1)) & (score > np.roll(score, -1))
    idx = np.where(ismax)[0]
    if len(idx) == 0:
        idx = np.array([int(np.argmax(score))])
    i = int(idx[np.argmax(score[idx])])
    # 亚像素：沿弧长对 score 做抛物面拟合
    w = 8
    widx = np.array([(i + k) % len(pts) for k in range(-w, w + 1)])
    rel = s[widx] - s[i]
    rel = np.where(rel > total / 2, rel - total, rel)
    v = _parabola_vertex(rel, score[widx])
    tang = pts[(i + 1) % len(pts)] - pts[(i - 1) % len(pts)]
    tn = np.linalg.norm(tang)
    if tn > 1e-6:
        tang = tang / tn
    x = float(pts[i][0] + tang[0] * v)
    y = float(pts[i][1] + tang[1] * v)
    conf = float(np.clip(score[i] / max(blob["dmax"], 1.0) / 2.0, 0.0, 1.0))
    return {"x": x, "y": y, "conf": conf, "score": float(score[i]),
            "area": float(blob["area"]), "thickness": float(blob["dmax"])}


def find_tip(mask: np.ndarray, motion_mask: np.ndarray | None = None) -> dict | None:
    """在掩膜里定位指尖。

    步骤：
      1. 肤色掩膜拆成若干块（脸、手、手指可能是分开的两块，也可能连成一块）；
      2. 每块按「突起评分」找出最可能的指尖位置；
      3. 在多块之间选突起最深的那一块；
      4. 若给了运动掩膜，正在动的那块优先。
    """
    blobs = _blob_candidates(mask)
    if not blobs:
        return None
    best = None
    for blob in blobs:
        tip = _tip_from_blob(blob, motion_mask)
        if tip is None:
            continue
        if best is None or tip["score"] > best["score"]:
            best = tip
    if best is None:
        return None
    return best


@dataclass
class Tracker:
    """时间域状态：指数平滑 + 速度估计（对应 VOG 里的滤波与中心差分速度估计）。"""
    alpha: float = 0.35
    prev: tuple[float, float] | None = None
    history: list = field(default_factory=list)
    prev_gray: np.ndarray | None = None
    trail: list = field(default_factory=list)   # 轨迹点，None 表示断点

    def update(self, x: float, y: float, t: float, conf: float) -> dict:
        if self.prev is not None:
            x = self.alpha * x + (1 - self.alpha) * self.prev[0]
            y = self.alpha * y + (1 - self.alpha) * self.prev[1]
        self.prev = (x, y)
        self.history.append((t, x, y, conf))
        self.trail.append((x, y))
        if len(self.trail) > TRAIL_LEN:
            self.trail.pop(0)
        return {"t": t, "x": x, "y": y, "conf": conf}

    def break_trail(self) -> None:
        """丢帧时在轨迹里插一个断点，避免把两段不相连的轨迹连成一条线。"""
        if self.trail and self.trail[-1] is not None:
            self.trail.append(None)


def motion_mask(bgr: np.ndarray, prev_gray: np.ndarray | None) -> np.ndarray | None:
    """帧间差分：正在动的地方。用来在脸和手同时出现时优先跟手。"""
    if prev_gray is None:
        return None
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if gray.shape != prev_gray.shape:
        return None
    diff = cv2.absdiff(gray, prev_gray)
    _, m = cv2.threshold(diff, MOTION_THRESHOLD, 255, cv2.THRESH_BINARY)
    m = cv2.dilate(m, np.ones((5, 5), np.uint8), iterations=2)
    return m


def estimate_velocity(history: list) -> tuple[float, float, bool]:
    """中心差分求速度；两端或间断过大时返回无效标记。"""
    n = len(history)
    if n < 3:
        return 0.0, 0.0, False
    (t0, x0, y0, _), _, (t2, x2, y2, _) = history[-3], history[-2], history[-1]
    dt = t2 - t0
    if dt <= 0 or dt * 1000 > 2 * GAP_LIMIT_MS:
        return 0.0, 0.0, False
    return (x2 - x0) / dt, (y2 - y0) / dt, True


def draw_trail(overlay: np.ndarray, trail: list) -> None:
    """画渐隐轨迹带；在单独图层绘制后只混合一次，适合实时高分辨率画面。"""
    if sum(p is not None for p in trail) < 2:
        return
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
        color = (0, int((60 + 195 * (1.0 - age)) * strength), int(255 * strength))
        cv2.line(layer, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])),
                 color, thick, cv2.LINE_AA)
        drawn = True
    if drawn:
        cv2.addWeighted(layer, 0.82, overlay, 0.18, 0, overlay)
        p = trail[-1]
        if p is not None:
            cv2.circle(overlay, (int(p[0]), int(p[1])), 5, (0, 200, 255), 1, cv2.LINE_AA)


def process_frame(bgr: np.ndarray, tracker: Tracker) -> tuple[dict, np.ndarray]:
    mask = skin_mask(bgr)
    mm = motion_mask(bgr, tracker.prev_gray)
    det = find_tip(mask, mm)
    tracker.prev_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    overlay = bgr.copy()
    vis_mask = cv2.cvtColor(mask * 255, cv2.COLOR_GRAY2BGR)
    overlay = cv2.addWeighted(overlay, 0.75, vis_mask, 0.25, 0)
    if det is None:
        tracker.prev = None
        tracker.break_trail()
        return {"ok": False, "t": time.time()}, overlay
    rec = tracker.update(det["x"], det["y"], time.time(), det["conf"])
    vx, vy, valid = estimate_velocity(tracker.history)
    rec.update({"ok": True, "vx": vx, "vy": vy, "v_valid": valid,
                "conf": det["conf"], "thickness": det["thickness"],
                "area": det["area"]})
    draw_trail(overlay, tracker.trail)
    cv2.circle(overlay, (int(round(det["x"])), int(round(det["y"]))), 9, (0, 0, 255), 2)
    cv2.putText(overlay, f"conf {det['conf']:.2f}", (12, 28),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    if valid:
        cv2.putText(overlay, f"v {math.hypot(vx, vy):.0f} px/s", (12, 56),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 0), 2)
    return rec, overlay


def write_outputs(rows: list, out_prefix: Path) -> None:
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    csv_path = out_prefix.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["t", "x", "y", "vx", "vy", "speed", "conf", "valid"])
        for r in rows:
            if not r.get("ok"):
                continue
            w.writerow([f"{r['t']:.4f}", f"{r['x']:.3f}", f"{r['y']:.3f}",
                        f"{r.get('vx', 0):.3f}", f"{r.get('vy', 0):.3f}",
                        f"{math.hypot(r.get('vx', 0), r.get('vy', 0)):.3f}",
                        f"{r.get('conf', 0):.3f}", int(bool(r.get("v_valid")))])
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        xs = [r["x"] for r in rows if r.get("ok")]
        ys = [r["y"] for r in rows if r.get("ok")]
        sp = [math.hypot(r.get("vx", 0), r.get("vy", 0)) for r in rows if r.get("ok")]
        fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
        axes[0].plot(xs, ys, "-o", ms=2.5, lw=1)
        axes[0].set_title("Fingertip trajectory (px)")
        axes[0].set_aspect("equal")
        axes[0].invert_yaxis()
        axes[1].plot(sp, lw=1)
        axes[1].set_title("Speed (px/s)")
        axes[1].set_xlabel("frame")
        fig.tight_layout()
        fig.savefig(out_prefix.with_suffix(".png"), dpi=120)
        plt.close(fig)
    except Exception as exc:  # 画图失败不影响主流程
        print(f"[warn] 绘图跳过: {exc}")


def run_video(src, out_prefix: Path | None, show: bool, max_frames: int | None = None,
              on_frame=None) -> list:
    """处理视频流。on_frame: 每帧回调，可用于把检测结果实时回传给平板 App。"""
    if isinstance(src, str) and src.lower().startswith(("http://", "https://", "rtsp://")):
        # 网络流（手机推流）：用 FFMPEG 后端 + 小缓冲，降低延迟
        cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    else:
        cap = cv2.VideoCapture(src)
        if not cap.isOpened():
            cap.release()
            # OpenCV 的 AVFoundation 后端挑不到设备时，改用 ffmpeg 直取
            if isinstance(src, int):
                print(f"[info] OpenCV 打不开 index {src}，改用 ffmpeg avfoundation")
                cap = FfmpegAvSource(f"{src}:none")
            else:
                raise SystemExit(f"无法打开视频源: {src}")
    if not cap.isOpened():
        raise SystemExit(f"无法打开视频源: {src}")
    tracker = Tracker()
    rows, shown = [], 0
    stat_mark = 0
    writer = None
    if out_prefix is not None:
        out_prefix.parent.mkdir(parents=True, exist_ok=True)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        writer = cv2.VideoWriter(str(out_prefix.with_suffix(".mp4")),
                                 cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        rec, overlay = process_frame(frame, tracker)
        rec["frame"] = shown
        rows.append(rec)
        if on_frame is not None:
            try:
                on_frame(rec)
            except Exception:
                pass
        if writer is not None:
            writer.write(overlay)
        if show:
            cv2.imshow("fingertip tracker", overlay)
            if cv2.waitKey(1) & 0xFF == 27:
                break
        shown += 1
        if shown - stat_mark >= 30:          # 每 30 帧打印一次实时统计
            stat_mark = shown
            window = rows[-30:]
            det_n = sum(1 for r in window if r.get("ok"))
            conf = [r["conf"] for r in window if r.get("ok")]
            spd = [math.hypot(r.get("vx", 0), r.get("vy", 0))
                   for r in window if r.get("v_valid")]
            print(f"[live] 帧 {shown} | 检出 {det_n}/30 | "
                  f"平均置信度 {sum(conf)/max(1,len(conf)):.2f} | "
                  f"平均速度 {sum(spd)/max(1,len(spd)):.0f} px/s")
        if max_frames and shown >= max_frames:
            break
    cap.release()
    if writer is not None:
        writer.release()
    if show:
        cv2.destroyAllWindows()
    if out_prefix is not None:
        write_outputs(rows, out_prefix)
    return rows


def _synth_frame(cx: int, cy: int, angle_deg: float, skin) -> tuple[np.ndarray, tuple]:
    """合成一根指向 angle_deg 的手指，返回图像和真实指尖坐标。

    结构：手掌（粗块）在后 + 手指杆（细长）+ 指尖圆帽（半径 22）。
    真实指尖 = 圆帽沿指向方向的最外缘。
    """
    W, H = 640, 480
    bgr = np.full((H, W, 3), 40, np.uint8)
    rad = math.radians(angle_deg)
    u = np.array([math.cos(rad), math.sin(rad)])
    tip = np.array([float(cx), float(cy)])
    cap_c = tip - 22 * u
    palm_c = tip - 95 * u
    rod_c = tip - 31 * u
    palm = cv2.boxPoints((tuple(palm_c), (110.0, 90.0), angle_deg)).astype(np.int32)
    cv2.fillConvexPoly(bgr, palm, skin)
    rod = cv2.boxPoints((tuple(rod_c), (18.0, 44.0), angle_deg)).astype(np.int32)
    cv2.fillConvexPoly(bgr, rod, skin)
    cv2.circle(bgr, (int(cap_c[0]), int(cap_c[1])), 22, skin, -1)
    return bgr, (float(tip[0]), float(tip[1]))


def selftest() -> None:
    """无摄像头自检：合成一根匀速移动的手指，验证定位误差与速度估计。"""
    skin = (150, 175, 210)  # BGR 肤色
    rows = []
    tracker = Tracker()
    true_v = 180.0  # px/s（6px/frame @30fps）
    t0 = time.time()
    for i in range(60):
        frame, tip = _synth_frame(int(160 + i * 6), 260, 0.0, skin)
        t = t0 + i / 30.0
        det = find_tip(skin_mask(frame))
        assert det is not None, f"第 {i} 帧未检出指尖"
        err = math.hypot(det["x"] - tip[0], det["y"] - tip[1])
        tracker.history.append((t, det["x"], det["y"], det["conf"]))
        vx, vy, valid = estimate_velocity(tracker.history)
        rows.append((i, err, det["conf"], vx, valid))
    errs = [r[1] for r in rows]
    vels = [r[3] for r in rows if r[4]]
    avg_v = sum(vels) / len(vels)
    print(f"自检(水平): 帧数={len(rows)} 定位误差 max={max(errs):.2f}px mean={sum(errs)/len(errs):.2f}px")
    print(f"自检(水平): 估计速度={avg_v:.1f} px/s  真实={true_v:.1f} px/s  "
          f"相对误差={abs(avg_v-true_v)/true_v*100:.1f}%")

    # 换个角度再验一次（主轴不水平时是否仍然成立）
    ang_errs = []
    for ang in (0, 20, -25, 40):
        frame, tip = _synth_frame(300, 240, ang, skin)
        det = find_tip(skin_mask(frame))
        assert det is not None, f"{ang}° 未检出"
        ang_errs.append(math.hypot(det["x"] - tip[0], det["y"] - tip[1]))
    print(f"自检(多角度): 误差 {[f'{e:.1f}' for e in ang_errs]} px")

    assert max(errs) < 8.0, "定位误差过大"
    assert abs(avg_v - true_v) / true_v < 0.25, "速度估计偏差过大"
    assert max(ang_errs) < 10.0, "多角度定位误差过大"
    print("自检通过 ✔")


class FfmpegAvSource:
    """用 ffmpeg 直接抓 macOS AVFoundation 设备（手机以 UVC 方式接入时用得上）。

    OpenCV 的 AVFoundation 后端偶尔挑不到 UVC 设备，或需要指定分辨率/格式时，
    走 ffmpeg 的 avfoundation 输入更稳。分辨率从 ffmpeg 的输出横幅里解析。
    """

    def __init__(self, device: str, fps: int = 30):
        import subprocess
        self.cmd = ["ffmpeg", "-hide_banner", "-loglevel", "info",
                    "-f", "avfoundation", "-framerate", str(fps), "-i", device,
                    "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        self.proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, bufsize=10 ** 8)
        self.size = self._read_size()

    def _read_size(self) -> tuple[int, int]:
        import re
        pat = re.compile(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})")
        try:
            for _ in range(40):
                line = self.proc.stderr.readline().decode("utf-8", "ignore")
                if not line:
                    break
                m = pat.search(line)
                if m:
                    return int(m.group(1)), int(m.group(2))
        except Exception:
            pass
        return 1280, 720

    def read(self):
        need = self.size[0] * self.size[1] * 3
        buf = self.proc.stdout.read(need)
        if not buf or len(buf) < need:
            return None
        return np.frombuffer(buf, np.uint8).reshape(self.size[1], self.size[0], 3)

    def get(self, prop):
        """兼容 OpenCV 的属性查询接口。"""
        if prop == cv2.CAP_PROP_FRAME_WIDTH:
            return float(self.size[0])
        if prop == cv2.CAP_PROP_FRAME_HEIGHT:
            return float(self.size[1])
        if prop == cv2.CAP_PROP_FPS:
            return 30.0
        return 0.0

    def release(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            pass


def list_devices() -> None:
    """列出本机可用的视频源：macOS AVFoundation 设备名 + OpenCV 索引探测。

    把手机当 UVC 摄像头接上后，用这里打印的索引作为 --source 的值。
    """
    import shutil
    import subprocess
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        try:
            out = subprocess.run(
                [ffmpeg, "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                capture_output=True, text=True, timeout=20).stderr
            print("— AVFoundation 设备（ffmpeg 视角，索引可用于 --source）—")
            section = ""
            for line in out.splitlines():
                if "AVFoundation video devices:" in line:
                    section = "video"
                    continue
                if "AVFoundation audio devices:" in line:
                    section = "audio"
                    continue
                if section == "video" and line.strip().startswith("["):
                    print("  ", line.strip())
        except Exception as exc:
            print(f"[warn] 列举 AVFoundation 设备失败: {exc}")
    print("— OpenCV 索引探测 —")
    for idx in range(0, 6):
        cap = cv2.VideoCapture(idx)
        if not cap.isOpened():
            cap.release()
            continue
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        cap.release()
        print(f"   index {idx}: {w}x{h} @ {fps:.0f}fps")
    print("— adb 设备（判断 UVC 摄像头模式是否可用）—")
    adb = shutil.which("adb")
    if not adb:
        print("   adb 未安装")
        return
    try:
        devs = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=20).stdout
        listed = [l for l in devs.splitlines()[1:] if l.strip() and l.strip().endswith("device")]
        if not listed:
            print("   没有已授权的设备（插线并在手机上允许 USB 调试）")
            return
        for d in listed:
            serial = d.split()[0]
            model = subprocess.run([adb, "-s", serial, "shell", "getprop", "ro.product.model"],
                                   capture_output=True, text=True, timeout=20).stdout.strip()
            rel = subprocess.run([adb, "-s", serial, "shell", "getprop", "ro.build.version.release"],
                                 capture_output=True, text=True, timeout=20).stdout.strip()
            patch = subprocess.run([adb, "-s", serial, "shell", "getprop", "ro.build.version.security_patch"],
                                   capture_output=True, text=True, timeout=20).stdout.strip()
            print(f"   {serial}: {model}  Android {rel}  安全补丁 {patch}")
            print("   UVC 摄像头需要 Android 14 QPR1+（2024-12 之后的安全补丁通常已支持）")
    except Exception as exc:
        print(f"[warn] adb 查询失败: {exc}")


def make_synthetic(path: Path, frames: int = 90) -> None:
    """生成一段合成测试视频（无摄像头也能验证整条管线）。"""
    skin = (150, 175, 210)
    W, H = 640, 480
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (W, H))
    for i in range(frames):
        x = int(120 + i * 4 + 60 * math.sin(i / 9))
        y = int(240 + 40 * math.sin(i / 13))
        frame, _ = _synth_frame(x, y, 0.0, skin)
        out.write(frame)
    out.release()
    print(f"合成视频已生成: {path}")


def main() -> None:
    ap = argparse.ArgumentParser(description="指尖追踪器（VOG 几何管线练手）")
    ap.add_argument("--source", default="0", help="视频源：摄像头编号或文件路径")
    ap.add_argument("--out", default=None, help="输出前缀（生成 .csv/.png/.mp4）")
    ap.add_argument("--show", action="store_true", help="实时显示窗口")
    ap.add_argument("--selftest", action="store_true", help="无摄像头自检")
    ap.add_argument("--make-synthetic", default=None, help="生成合成测试视频到指定路径")
    ap.add_argument("--list-devices", action="store_true", help="列出本机可用视频源")
    ap.add_argument("--max-frames", type=int, default=None)
    args = ap.parse_args()

    if args.list_devices:
        list_devices()
        return
    if args.make_synthetic:
        make_synthetic(Path(args.make_synthetic))
        return
    if args.selftest:
        selftest()
        return
    src = int(args.source) if args.source.isdigit() else args.source
    out = Path(args.out) if args.out else None
    rows = run_video(src, out, args.show, args.max_frames)
    ok = [r for r in rows if r.get("ok")]
    print(f"处理 {len(rows)} 帧，检出 {len(ok)} 帧"
          f"（{len(ok)/max(1,len(rows))*100:.1f}%），平均置信度 "
          f"{sum(r['conf'] for r in ok)/max(1,len(ok)):.2f}")
    if out:
        print(f"输出: {out.with_suffix('.csv')} / {out.with_suffix('.png')} / {out.with_suffix('.mp4')}")


if __name__ == "__main__":
    main()
