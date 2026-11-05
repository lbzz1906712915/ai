"""离线视频 → 视线映射训练（配合 gaze_service 的检测管线）。

用法：.venv-mp/bin/python gaze_fit.py <视频路径> [--order 中,左上,右上,左下,右下] [--cuts s1,s2,s3,s4]

视频要求：按 --order 顺序依次注视屏幕上的 5 个点（默认 中心→左上→右上→左下→右下），
每个点停留时长大致均匀。脚本按时间均分 5 段（或用 --cuts 给分段秒数），每段取中间
60% 作稳定帧，逐帧算 (gx, gy) 虹膜特征，最小二乘拟合"视线→屏幕坐标"映射
（一次/二次自动择优），结果写到守护 H5 目录 calib.json，页面加载后免校准直接用。

顺带打印每段特征统计与相关系数——gx/gy 相关性过高说明样本偏对角线，
正好诊断"只有左上↔右下能动"这类方向缺失问题。
"""
import argparse
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import cv2  # noqa: E402
import mediapipe as mp  # noqa: E402
import numpy as np  # noqa: E402

import gaze_service as gs  # noqa: E402

# 与 H5 页面 CALIB_PTS 一致的屏幕点位（归一化）
SCREEN = {'中': (0.5, 0.5), '中心': (0.5, 0.5),
          '左上': (0.14, 0.18), '右上': (0.86, 0.18),
          '左下': (0.14, 0.82), '右下': (0.86, 0.82)}

OUT_PATH = pathlib.Path.home() / 'AI/Project/guard/h5/gaze/calib.json'


def lock_orient(landmarker, bgr_first):
    """前几帧试 8 种朝向，取能检出人脸的一种锁定。时间戳须逐次递增。"""
    for idx in range(len(gs._ORIENTS)):
        gs._orient_idx = idx
        gs._last_ts_ms += 1
        rgb = cv2.cvtColor(gs._apply_orient(bgr_first), cv2.COLOR_BGR2RGB)
        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        r = landmarker.detect_for_video(img, gs._last_ts_ms)
        if r.face_landmarks:
            return idx
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('video')
    ap.add_argument('--order', default='中,左上,右上,左下,右下')
    ap.add_argument('--cuts', default='', help='第 2~5 段的起始秒数，逗号分隔；缺省按帧数均分')
    ap.add_argument('--mirror', action='store_true',
                    help='视频是镜像自拍时启用：gx 取反，对齐手机端"正立不镜像"特征约定')
    args = ap.parse_args()
    order = [s.strip() for s in args.order.split(',')]
    if len(order) != 5 or not all(k in SCREEN for k in order):
        raise SystemExit('--order 必须是 5 个点：' + '/'.join(SCREEN))

    landmarker = gs._make_landmarker()
    gs._landmarker = landmarker
    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        raise SystemExit('视频打不开：' + args.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    feats = []          # (帧号, gx, gy)
    ts_ms = 0
    orient = None
    frame_idx = -1
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        frame_idx += 1
        if orient is None:
            if frame_idx == 0:
                orient = lock_orient(landmarker, bgr)
                if orient is None:
                    raise SystemExit('第一帧 8 种朝向都检不出人脸，换个视频/光线再录')
                print(f'朝向锁定 index={orient}')
            else:
                continue
        rgb = cv2.cvtColor(gs._apply_orient(bgr), cv2.COLOR_BGR2RGB)
        # 时间戳统一由 gs._last_ts_ms 推进：_refine 内部精检也会 +1，
        # 这里若独立自增会撞车（mediapipe 要求严格单调递增）
        gs._last_ts_ms += 1
        ts_ms = gs._last_ts_ms
        r = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts_ms)
        if not r.face_landmarks:
            continue
        m = gs._measure(gs._refine(r.face_landmarks[0], rgb))
        if m is None:
            continue
        feats.append((frame_idx, -m[0] if args.mirror else m[0], m[1]))

    cap.release()
    n = frame_idx + 1
    print(f'共 {n} 帧（{fps:.0f}fps），检出特征 {len(feats)} 帧')
    if len(feats) < 50:
        raise SystemExit('有效帧太少，视频里脸要一直清楚地在画面中')

    if args.cuts:
        bounds = [0] + [int(float(s) * fps) for s in args.cuts.split(',')] + [n]
    else:
        bounds = [int(n * i / 5) for i in range(6)]

    samples = []        # (gx, gy, screen_x, screen_y)
    seg_report = []
    seg_means = {}      # 每个标注点的特征均值（中心锚定用）
    for i, key in enumerate(order):
        lo, hi = bounds[i], bounds[i + 1]
        pad = int((hi - lo) * 0.2)          # 每段中间 60% 作稳定帧
        seg = [(g[1], g[2]) for g in feats if lo + pad <= g[0] < hi - pad]
        if len(seg) < 8:
            raise SystemExit(f'第 {i + 1} 段（{key}）稳定帧不足：{len(seg)}')
        arr = np.array(seg)
        corr = float(np.corrcoef(arr[:, 0], arr[:, 1])[0, 1])
        sx, sy = SCREEN[key]
        samples.extend([(gx, gy, sx, sy) for gx, gy in seg])
        seg_means[key] = (float(arr[:, 0].mean()), float(arr[:, 1].mean()))
        seg_report.append(f'{key}: n={len(seg)} gx={arr[:, 0].mean():+.3f}±{arr[:, 0].std():.3f} '
                          f'gy={arr[:, 1].mean():+.3f}±{arr[:, 1].std():.3f} corr={corr:+.2f}')
    print('\n'.join(seg_report))

    X = np.array([[s[0], s[1]] for s in samples])
    Y = np.array([[s[2], s[3]] for s in samples])

    def basis(x, y, deg):
        if deg == 1:
            return np.column_stack([x, y, np.ones_like(x)])
        return np.column_stack([x, y, x * y, x * x, y * y, np.ones_like(x)])

    best = None
    for deg in (1, 2):
        A = basis(X[:, 0], X[:, 1], deg)
        W, *_ = np.linalg.lstsq(A, Y, rcond=None)
        pred = A @ W
        rmse = np.sqrt(((pred - Y) ** 2).mean(axis=0))
        print(f'deg={deg} RMSE x={rmse[0]:.3f} y={rmse[1]:.3f}')
        if best is None or rmse.mean() < best[2].mean() - 0.005:   # 二次要明显更好才选
            best = (deg, W, rmse)
    deg, W, rmse = best

    # 中心锚定：把"注视中心"的特征均值强制映射到 (0.5, 0.5)。
    # 回归只保证整体误差最小，中心可能偏 1~3%；锚定后视线对中心时光标必在正中。
    ck = next((k for k in ('中', '中心') if k in seg_means), None)
    if ck:
        gcx, gcy = seg_means[ck]
        pred = np.array(basis(np.array([gcx]), np.array([gcy]), deg))[0] @ W
        W[-1, :] += np.array([0.5, 0.5]) - pred
        print(f'中心锚定：偏移 ({pred[0] - 0.5:+.3f}, {pred[1] - 0.5:+.3f}) 已校正')

    # H5 侧约定：W 为 2 行（x/y 各一行），每行 deg1=3 / deg2=6 个系数
    out = {'deg': deg, 'W': W.T.tolist(), 'rmse': rmse.tolist(),
           'trained_at': time.strftime('%Y-%m-%d %H:%M'), 'samples': len(samples),
           'video': str(pathlib.Path(args.video).resolve())}
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f'已写 {OUT_PATH}（deg={deg}，RMSE x={rmse[0]:.3f} y={rmse[1]:.3f}）')


if __name__ == '__main__':
    main()
