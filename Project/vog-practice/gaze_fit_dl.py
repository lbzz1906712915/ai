"""离线视频 → L2CS-Net 视线角映射训练（写 calib.json v2，feat='l2cs'）。

用法：.venv-mp/bin/python gaze_fit_dl.py <视频> [--order 中,左上,右上,左下,右下]
      [--fbounds 7,44,89,149,194,230,263] [--cuts 2,8,15,22] [--mirror] [--holdout 1]

视频要求：按 --order 顺序依次注视屏幕点位（点位与 H5 CALIB_PTS 一致），每点停留均匀。
分段：--fbounds 直接给帧边界（len(order)+1 个），或 --cuts 给第 2~N 段起始秒数，
缺省按帧数均分。每段取中间 60% 稳定帧。
特征：逐帧 face bbox 外扩 12% → 448x448 → ImageNet 归一化 → yaw/pitch°，
与 H5 页面 gazeFeature 预处理完全一致。--mirror：镜像自拍视频 yaw 取反，
对齐手机端"正立不镜像"特征约定。
拟合：[x;y]=W·basis(yaw,pitch)，候选 deg1 [y,p,1] 与 deg2 [y,p,yp,y²,p²,1]
（deg2 需 ≥6 个锚点），× 中心锚定/不锚定，按留出误差自动择优。
--holdout N：最后 N 段不进训练、只作留出验证；对比"中心锚定/不锚定"两种
结果的留出误差，取优写入守护 H5 目录 calib.json。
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
import onnxruntime as ort  # noqa: E402

import gaze_fit  # noqa: E402  (lock_orient)
import gaze_service as gs  # noqa: E402

MODEL_PATH = pathlib.Path.home() / 'AI/Project/guard/h5/gaze/mobileone_s0_gaze.onnx'
OUT_PATH = pathlib.Path.home() / 'AI/Project/guard/h5/gaze/calib.json'

# 屏幕点位：与 H5 CALIB_PTS 完全一致（四角+四边中点+中心）
SCREEN = {'中': (0.5, 0.5), '中心': (0.5, 0.5), '回中': (0.5, 0.5),
          '左上': (0.14, 0.18), '右上': (0.86, 0.18),
          '左下': (0.14, 0.82), '右下': (0.86, 0.82),
          '上': (0.5, 0.18), '下': (0.5, 0.82), '左': (0.14, 0.5), '右': (0.86, 0.5)}

BINS, BINW, BOFF = 90, 4, 180
IDX = np.arange(BINS, dtype=np.float32)
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def softmax(x):
    e = np.exp(x - x.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


def decode(yaw_logits, pitch_logits):
    p1, p2 = softmax(yaw_logits), softmax(pitch_logits)
    yaw = (p1 * IDX).sum(axis=1) * BINW - BOFF
    pitch = (p2 * IDX).sum(axis=1) * BINW - BOFF
    return float(yaw[0]), float(pitch[0])


def face_crop(rgb, lm):
    """与 H5 gazeFeature 同一裁剪约定：landmark 像素包围盒外扩 12%，钳到画面内。"""
    H, W = rgb.shape[:2]
    pts = np.array([(p.x * W, p.y * H) for p in lm], dtype=np.float32)
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    w, h = x1 - x0, y1 - y0
    mx, my = 0.12 * w, 0.12 * h
    ax, ay = max(0, int(x0 - mx)), max(0, int(y0 - my))
    bx, by = min(W, int(x1 + mx)), min(H, int(y1 + my))
    if bx - ax < 40 or by - ay < 40:
        return None
    return rgb[ay:by, ax:bx]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('video')
    ap.add_argument('--order', default='中,左上,右上,左下,右下')
    ap.add_argument('--fbounds', default='', help='帧边界，len(order)+1 个')
    ap.add_argument('--cuts', default='', help='第 2~N 段起始秒数；缺省按帧数均分')
    ap.add_argument('--mirror', action='store_true',
                    help='镜像自拍视频：yaw 取反，对齐手机端"正立不镜像"约定')
    ap.add_argument('--holdout', type=int, default=0, help='最后 N 段只做留出验证不进训练')
    ap.add_argument('--model', default=str(MODEL_PATH))
    args = ap.parse_args()

    order = [s.strip() for s in args.order.split(',')]
    if not order or not all(k in SCREEN for k in order):
        raise SystemExit('--order 点位名不在表内：' + '/'.join(SCREEN))
    if args.holdout and args.holdout >= len(order):
        raise SystemExit('--holdout 必须小于段数')

    sess = ort.InferenceSession(args.model, providers=['CPUExecutionProvider'])
    inp = sess.get_inputs()[0]
    out_names = [o.name for o in sess.get_outputs()]
    in_w, in_h = inp.shape[2], inp.shape[3]

    landmarker = gs._make_landmarker()
    gs._landmarker = landmarker
    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        raise SystemExit('视频打不开：' + args.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    feats = []  # (帧号, yaw, pitch)
    orient = None
    frame_idx = -1
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        frame_idx += 1
        if orient is None:
            if frame_idx == 0:
                orient = gaze_fit.lock_orient(landmarker, bgr)
                if orient is None:
                    raise SystemExit('第一帧 8 种朝向都检不出人脸')
                print(f'朝向锁定 index={orient}')
            else:
                continue
        rgb = cv2.cvtColor(gs._apply_orient(bgr), cv2.COLOR_BGR2RGB)
        gs._last_ts_ms += 1
        r = landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), gs._last_ts_ms)
        if not r.face_landmarks:
            continue
        crop = face_crop(rgb, r.face_landmarks[0])
        if crop is None:
            continue
        img = cv2.resize(crop, (in_w, in_h)).astype(np.float32) / 255.0
        img = (img - MEAN) / STD
        x = np.transpose(img, (2, 0, 1))[None].astype(np.float32)
        yaw, pitch = decode(*sess.run(out_names, {inp.name: x}))
        if args.mirror:
            yaw = -yaw
        feats.append((frame_idx, yaw, pitch))

    cap.release()
    n = frame_idx + 1
    print(f'共 {n} 帧（{fps:.0f}fps），检出特征 {len(feats)} 帧')
    if len(feats) < 50:
        raise SystemExit('有效帧太少')

    if args.fbounds:
        bounds = [int(s) for s in args.fbounds.split(',')]
        if len(bounds) != len(order) + 1:
            raise SystemExit('--fbounds 需要 len(order)+1 个值')
    elif args.cuts:
        bounds = [0] + [int(float(s) * fps) for s in args.cuts.split(',')] + [n]
    else:
        bounds = [int(n * i / len(order)) for i in range(len(order) + 1)]

    arr = np.array(feats)
    segs = []  # (name, 稳定帧特征数组, target)
    for i, key in enumerate(order):
        lo, hi = bounds[i], bounds[i + 1]
        pad = int((hi - lo) * 0.2)
        seg = arr[(arr[:, 0] >= lo + pad) & (arr[:, 0] < hi - pad), 1:]
        if len(seg) < 8:
            raise SystemExit(f'第 {i + 1} 段（{key}）稳定帧不足：{len(seg)}')
        sx, sy = SCREEN[key]
        segs.append((key, seg, (sx, sy)))
        print(f'{key:3}: n={len(seg):3} yaw={seg[:, 0].mean():+7.2f}±{seg[:, 0].std():4.2f} '
              f'pitch={seg[:, 1].mean():+7.2f}±{seg[:, 1].std():4.2f}')

    # 左右分离度诊断
    names = [s[0] for s in segs]
    for a, b in [('左上', '右上'), ('左下', '右下'), ('左', '右')]:
        if a in names and b in names:
            ya = segs[names.index(a)][1][:, 0].mean()
            yb = segs[names.index(b)][1][:, 0].mean()
            print(f'分离度 {a} vs {b}: Δyaw={ya - yb:+.2f}°')

    n_tr = len(segs) - args.holdout
    train, hold = segs[:n_tr], segs[n_tr:]
    X = np.vstack([s[1] for s in train])
    Y = np.vstack([np.tile(np.array(s[2]), (len(s[1]), 1)) for s in train])

    def basis(f, deg):
        if deg >= 2:
            return np.column_stack([f[:, 0], f[:, 1], f[:, 0] * f[:, 1],
                                    f[:, 0] ** 2, f[:, 1] ** 2, np.ones(len(f))])
        return np.column_stack([f[:, 0], f[:, 1], np.ones(len(f))])

    def rmse(W, X_, Y_, deg):
        return np.sqrt(((basis(X_, deg) @ W - Y_) ** 2).mean(axis=0))

    def holdout_err(W, deg):
        if not hold:
            return None
        Xh = np.vstack([s[1] for s in hold])
        Yh = np.vstack([np.tile(np.array(s[2]), (len(s[1]), 1)) for s in hold])
        return rmse(W, Xh, Yh, deg)

    # 候选：deg1/deg2 × 不锚定/中心锚定。deg2 需 ≥6 个不同锚点才进候选
    # （锚点少于未知数时最小二乘欠定，外推必崩——旧视频已验证过这一点）。
    n_anchor = len({tuple(np.round(s[2], 3)) for s in train})
    degs = [1] + ([2] if n_anchor >= 6 else [])
    ck = next((i for i, s in enumerate(train) if s[0] in ('中', '中心')), None)
    candidates = []
    for deg in degs:
        W0, *_ = np.linalg.lstsq(basis(X, deg), Y, rcond=None)
        candidates.append((f'deg{deg}', deg, W0))
        if ck is not None:
            Wa = W0.copy()
            mu = train[ck][1].mean(axis=0)
            pred = basis(mu[None], deg) @ Wa
            Wa[-1, :] += np.array([0.5, 0.5]) - pred[0]
            candidates.append((f'deg{deg}+锚定', deg, Wa))

    scored = []
    for name, deg, Wv in candidates:
        tr = rmse(Wv, X, Y, deg)
        he = holdout_err(Wv, deg)
        line = f'{name:12} 训练RMSE x={tr[0]:.3f} y={tr[1]:.3f}'
        if he is not None:
            line += f' | 留出RMSE x={he[0]:.3f} y={he[1]:.3f} 均值={he.mean():.3f}'
        print(line)
        scored.append((he.mean() if he is not None else tr.mean(), name, deg, Wv, he))

    scored.sort(key=lambda t: t[0])
    _, chosen_name, deg, Wf, best_err = scored[0]
    print(f'选用：{chosen_name}')

    out = {'feat': 'l2cs', 'deg': deg, 'W': Wf.T.tolist(),
           'rmse': rmse(Wf, X, Y, deg).tolist(),
           'anchor': chosen_name,
           'trained_at': time.strftime('%Y-%m-%d %H:%M'),
           'samples': int(len(X)), 'video': str(pathlib.Path(args.video).resolve())}
    if best_err is not None:
        out['holdout_rmse'] = best_err.tolist()
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f'已写 {OUT_PATH}')


if __name__ == '__main__':
    main()
