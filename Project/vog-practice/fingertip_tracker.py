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
BAND_WIDTH = 1.5            # 指尖圆帽在轴向上的取样带宽（像素）
GAP_LIMIT_MS = 50.0         # 超过此时长的间断，速度不可信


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


def _major_axis(mask: np.ndarray) -> tuple[float, float]:
    """用图像矩求手部主轴方向（单位向量）。伸出一根手指时，主轴 ≈ 手指指向。"""
    m = cv2.moments(mask, binaryImage=True)
    mu20, mu02, mu11 = m["mu20"], m["mu02"], m["mu11"]
    theta = 0.5 * math.atan2(2 * mu11, mu20 - mu02)
    return math.cos(theta), math.sin(theta)


def _cap_vertex(along: np.ndarray, perp: np.ndarray, pmax: float) -> tuple[float, float]:
    """在指尖圆帽上做二次拟合，求圆帽顶点（亚像素）。

    圆帽边界满足 along ≈ A - B·(perp - perp_c)²，A 就是顶点位置。
    这与「用椭圆拟合瞳孔边界取中心」是同一类操作。
    """
    band = along >= pmax - BAND_WIDTH
    if band.sum() < 4:
        band = along >= pmax - (BAND_WIDTH * 3)
    if band.sum() < 3:
        return float(pmax), 0.0
    perp_c = 0.5 * (perp[band].min() + perp[band].max())
    x = perp[band] - perp_c
    y = along[band]
    A = np.stack([np.ones_like(x), x * x], axis=1)
    try:
        coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    except np.linalg.LinAlgError:
        return float(pmax), float(perp_c)
    c0, cb = coef
    if cb >= 0:                      # 不是开口向外的圆帽，退回投影极值
        return float(pmax), float(perp_c)
    return float(c0), float(perp_c)


def find_tip(mask: np.ndarray) -> dict | None:
    """在掩膜轮廓上定位指尖。

    步骤（与瞳孔检测同构）：
      1. 取手部外轮廓；
      2. 用图像矩求主轴 a，手指沿 a 伸出；
      3. 沿主轴的投影 along 达到最大的那一段轮廓 = 指尖圆帽；
      4. 对圆帽做二次拟合 → 亚像素顶点；
      5. 输出顶点坐标、置信度（手指伸得越长越可信）。
    """
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None
    cnt = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(cnt) < MIN_MASK_AREA:
        return None
    pts = cnt.reshape(-1, 2).astype(np.float64)
    if len(pts) < 12:
        return None

    ax, ay = _major_axis(mask)

    # 掌心核心（距离变换高值区）中心，用于把主轴方向修正到「指尖指向」
    filled = np.zeros_like(mask)
    cv2.drawContours(filled, [cnt], -1, 1, -1)
    dt = cv2.distanceTransform(filled, cv2.DIST_L2, 5)
    dmax = float(dt.max())
    if dmax < 3.0:
        return None
    core = (dt >= 0.5 * dmax).astype(np.uint8)
    mo = cv2.moments(core, binaryImage=True)
    core_c = (np.array([mo["m10"] / mo["m00"], mo["m01"] / mo["m00"]])
              if mo["m00"] > 0 else pts.mean(axis=0))

    tip_x = tip_y = 0.0
    pmax = pmin = 0.0
    for _ in range(2):                       # 方向修正迭代
        along = pts[:, 0] * ax + pts[:, 1] * ay
        perp = -pts[:, 0] * ay + pts[:, 1] * ax
        pmax, pmin = float(along.max()), float(along.min())
        tip_along, perp_c = _cap_vertex(along, perp, pmax)
        tip_x = tip_along * ax - perp_c * ay
        tip_y = tip_along * ay + perp_c * ax
        vx, vy = tip_x - core_c[0], tip_y - core_c[1]
        n = math.hypot(vx, vy)
        if n < 5.0:
            break
        ax, ay = vx / n, vy / n               # 用「掌心→指尖」方向替换矩主轴

    # 置信度：手的延展程度（主轴跨度 / 平均厚度）
    elong = (pmax - pmin) / max(2.0 * dmax, 1e-6)
    conf = float(np.clip(elong / 2.0, 0.0, 1.0))

    return {
        "x": float(tip_x), "y": float(tip_y),
        "axis": (ax, ay),
        "elongation": float(elong),
        "thickness": dmax,
        "conf": conf,
        "area": int(mask.sum()),
    }


@dataclass
class Tracker:
    """时间域状态：指数平滑 + 速度估计（对应 VOG 里的滤波与中心差分速度估计）。"""
    alpha: float = 0.35
    prev: tuple[float, float] | None = None
    history: list = field(default_factory=list)

    def update(self, x: float, y: float, t: float, conf: float) -> dict:
        if self.prev is not None:
            x = self.alpha * x + (1 - self.alpha) * self.prev[0]
            y = self.alpha * y + (1 - self.alpha) * self.prev[1]
        self.prev = (x, y)
        self.history.append((t, x, y, conf))
        return {"t": t, "x": x, "y": y, "conf": conf}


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


def process_frame(bgr: np.ndarray, tracker: Tracker) -> tuple[dict, np.ndarray]:
    mask = skin_mask(bgr)
    det = find_tip(mask)
    overlay = bgr.copy()
    vis_mask = cv2.cvtColor(mask * 255, cv2.COLOR_GRAY2BGR)
    overlay = cv2.addWeighted(overlay, 0.75, vis_mask, 0.25, 0)
    if det is None:
        tracker.prev = None
        return {"ok": False, "t": time.time()}, overlay
    rec = tracker.update(det["x"], det["y"], time.time(), det["conf"])
    vx, vy, valid = estimate_velocity(tracker.history)
    rec.update({"ok": True, "vx": vx, "vy": vy, "v_valid": valid,
                "conf": det["conf"], "thickness": det["thickness"],
                "area": det["area"]})
    ax, ay = det["axis"]
    cv2.line(overlay, (int(det["x"] - 40 * ax), int(det["y"] - 40 * ay)),
             (int(det["x"] + 40 * ax), int(det["y"] + 40 * ay)), (255, 200, 0), 1)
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
