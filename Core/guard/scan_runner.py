"""扫描增强子进程入口：收原图 → 定四角 → 透视校正 → 增强 → 出图。

为什么是独立脚本而不是被 `guard/` 里 import 的模块：
守护的 venv 里没有 numpy/cv2（`Core/pyproject.toml` 只声明 pyyaml/pypdf），
把 200 MB 的图像栈塞进常驻进程不划算。照 `ports/asr.py` 的先例，依赖用
`uv run --with` 现拉、缓存在 `~/.cache/uv`，稳定后每次 0.1 秒。

调用约定（由 `ports/scan.py` 拼）：
    python scan_runner.py <in.png> <out.png> <mode> <auto_crop> <grow>

为什么增强是这个做法（2026-11-27 与用户样张实测对齐）：
扫描全能王的增强是「先判类型再分派」（`classifyShadowTypeBitmap` 判出阴影类型后
分派 deshadow / 银弹 / 去摩尔纹）。这里照同一形状实现：估笔画宽度 → 定局部窗口
→ Sauvola → 按类型决定要不要补笔。骨架是「光照压平 + 局部自适应二值」，
不是调滤镜参数——纸纹、渐变、阴影在这一步就没了。

几条实测踩到的坑，别再改回去：
- Sauvola 判据是 `f < thresh`（墨比纸暗）。写成 `>` 会把整张纸判成前景，
  ink_ratio 从 0.13 翻到 0.85，后面所有形态学都在纸面上做，输出成一片碎斑。
- 掩膜是「墨=255」，输出要 `255 - 掩膜` 才是白纸黑字。
- 不能按面积删小连通块（`remove_stains` 那版）：字符「1」「、」和噪点面积同量级，
  阈值一设就丢字——实测「B1、B2」被删成「B B」。Sauvola 之后本来就没脏点，这步多余。
- 不要靠膨胀补笔：目标样张笔画 2.0px，膨胀一次的 3x3 直接到 4.0px，
  墨量从 0.156 涨到 0.231，和扫描王差得更远。闭运算接断就够了。
"""
import json
import sys
import zlib

import cv2
import numpy as np


# ---- 定四角 -------------------------------------------------------------

def order_corners(pts):
    """四角排成 左上/右上/右下/左下：先按 x 分左右，左右各按 y 分上下。

    比「按角度排序」稳，不会因为某角略靠内就整圈错位。
    """
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    by_x = pts[np.argsort(pts[:, 0])]
    left, right = by_x[:2], by_x[2:]
    tl, bl = left[np.argsort(left[:, 1])]
    tr, br = right[np.argsort(right[:, 1])]
    return np.array([tl, tr, br, bl], dtype=np.float32)


def _quad_stats(gray, pts):
    """四边形内、外侧的亮度与边缘强度（用来判断它是不是「纸」而不是画面里的矩形）。"""
    h, w = gray.shape
    mask = np.zeros((h, w), np.uint8)
    cv2.fillPoly(mask, [pts.astype(np.int32)], 255)
    # 往里缩/往外扩一点，避开边线本身：边线上的梯度会把两边的统计拉平
    gap = max(3, int(min(h, w) * 0.02))
    kernel = np.ones((gap * 2 + 1, gap * 2 + 1), np.uint8)
    inner = cv2.erode(mask, kernel)
    outer = cv2.bitwise_not(cv2.dilate(mask, kernel))
    energy = np.abs(cv2.Laplacian(gray, cv2.CV_32F, ksize=3))

    def one(m):
        if int((m > 0).sum()) < 200:
            return None
        return {'mean': float(gray[m > 0].mean()), 'edge': float(energy[m > 0].mean())}

    return one(inner), one(outer)


def detect_page(gray):
    """找纸张四角；找不到或不像「一张纸」就返回 None（调用方原样用整图）。

    判据不是「面积最大的四边形」——实测一张已裁好的扫描件里，表格外框比纸边还规整，
    按面积取会把标题裁掉。真正的纸有两个物理特征：
      - 外侧是桌面/背景，**比纸面暗**（实测纸内 200、桌面 62；而表格外侧 225、内侧 213，基本一样）；
      - 外侧**结构干净**，边缘强度明显低于纸面（纸上有字：实测 0.22 倍）。
    两者同时成立才认，与「贴不贴画面边缘」无关，拍照时纸没占满取景框也成立。
    """
    h, w = gray.shape
    scale = 900.0 / max(h, w)
    small = cv2.resize(gray, (int(w * scale), int(h * scale))) if scale < 1 else gray
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    edges = cv2.dilate(cv2.Canny(blur, 50, 150), np.ones((3, 3), np.uint8), 1)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    sh, sw = small.shape[:2]
    img_area = sh * sw
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:6]:
        # 纸至少占画面一半：更小的是桌上的物件或纸上的框
        if cv2.contourArea(c) < img_area * 0.5:
            break
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue
        pts = order_corners(approx.reshape(4, 2) / scale)
        inner, outer = _quad_stats(gray, pts)
        if not inner or not outer:
            continue
        # 纸比周围亮且周围更平静，才是纸；表格框两侧都是白纸，这两条都不成立
        if outer['mean'] > inner['mean'] - 15:
            continue
        if outer['edge'] > inner['edge'] * 0.6:
            continue
        return pts
    return None


def _warp_size(corners, margin_ratio=0.0):
    """透视目标图的尺寸（宽, 高）：取对边长度的最大值，保证斜拍不丢像素。"""
    tl, tr, br, bl = corners
    width = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    height = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    return width, height


def _warp_matrix(corners, margin_ratio=0.0):
    """四角 → 透视矩阵；四角太挤（框错）时返回 None，调用方原样用整图。"""
    width, height = _warp_size(corners, margin_ratio)
    if width < 32 or height < 32:
        return None
    margin_w, margin_h = int(width * margin_ratio), int(height * margin_ratio)
    dst = np.array([[margin_w, margin_h], [width - margin_w, margin_h],
                    [width - margin_w, height - margin_h], [margin_w, height - margin_h]],
                   dtype=np.float32)
    return cv2.getPerspectiveTransform(corners.astype(np.float32), dst)


def warp(gray, corners, margin_ratio=0.0):
    """透视校正；`margin_ratio` 是向内收的比例（扫描王默认会裁掉边缘一点纸边）。"""
    if corners is None:
        return gray
    matrix = _warp_matrix(corners, margin_ratio)
    if matrix is None:
        return gray
    return cv2.warpPerspective(gray, matrix, _warp_size(corners, margin_ratio),
                               flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def trim_box(gray, tol=12, max_ratio=0.25):
    """算出该裁掉的四边像素数 `(top, bottom, left, right)`。

    判据用**行/列的中位数亮度**而不是「有没有暗像素」：文字只占少数像素，
    中位数仍是纸色，整行都被判成暗边才说明是边，不会因为写到边上的字被误裁。
    `max_ratio` 限制单边最多裁 25%——防止把满版照片裁成一条。
    单独拆出来是为了彩色模式能按灰度算出的同一组边去裁，两张图裁完仍对齐。
    """
    h, w = gray.shape
    row_med = np.median(gray, axis=1)
    col_med = np.median(gray, axis=0)
    limit_y, limit_x = int(h * max_ratio), int(w * max_ratio)

    def first_content(med, limit):
        """从头往后找第一个「不是边」的位置：要么明显亮起来，要么越过上限。"""
        base = float(np.median(med))
        for i in range(min(limit, len(med))):
            if med[i] >= max(base - tol, 0):
                return i
        return 0

    return (first_content(row_med, limit_y),
            first_content(row_med[::-1], limit_y),
            first_content(col_med, limit_x),
            first_content(col_med[::-1], limit_x))


def crop_to(img, box):
    """按 `(top, bottom, left, right)` 裁图；box 全 0 时原样返回。"""
    top, bottom, left, right = box
    if not any(box):
        return img
    h, w = img.shape[:2]
    return img[top:h - bottom or None, left:w - right or None]


# ---- 增强 ---------------------------------------------------------------

def stroke_width(gray):
    """估笔画宽度（px）：Otsu 出墨迹后量距离变换的中位脊线。

    用途只有一个——给 Sauvola 定窗口。窗口远大于笔宽时粗笔画内部会被判成背景
    （实测粗标题字中间被挖空），窗口太小则对纸纹过敏。
    """
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    dist = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
    vals = dist[ink > 0]
    return float(np.median(vals) * 2) if vals.size else 3.0


def flatten_illumination(gray, ratio=0.08):
    """光照压平：大核闭运算估纸面亮度，再相除。

    闭运算会把暗的笔画吃掉、只剩纸，于是得到「如果没有字，这张纸会长什么样」；
    原图除以它，阴影和渐变就一起没了，笔画对比反而被拉高。
    """
    h, w = gray.shape
    k = max(3, int(min(h, w) * ratio) | 1)
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE,
                          cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    bg = cv2.GaussianBlur(bg, (0, 0), k / 4)
    return cv2.divide(gray, bg, scale=255)


def sauvola(flat, window, k=0.18, r=128.0):
    """局部自适应二值，返回「墨=255」掩膜。判据 f < thresh，别写反。"""
    f = flat.astype(np.float32)
    mean = cv2.boxFilter(f, cv2.CV_32F, (window, window), normalize=True)
    sq = cv2.boxFilter(f * f, cv2.CV_32F, (window, window), normalize=True)
    std = np.sqrt(np.maximum(sq - mean * mean, 0))
    thresh = mean * (1 + k * (std / r - 1))
    return (f < thresh).astype(np.uint8) * 255


def close_breaks(ink, grow=0):
    """接断笔：闭运算补 1~2px 的断口；`grow`>0 才加粗（默认不加，见文件头说明）。"""
    out = cv2.morphologyEx(ink, cv2.MORPH_CLOSE,
                           cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    if grow > 0:
        out = cv2.dilate(out, cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                                        (2 * grow + 1, 2 * grow + 1)))
    return out


def enhance_binary(gray, grow=0):
    """标准文稿：白纸黑字，字迹完整。"""
    sw = stroke_width(gray)
    window = max(15, int(sw * 12) | 1)
    flat = flatten_illumination(gray)
    ink = close_breaks(sauvola(flat, window), grow=grow)
    return 255 - ink


def enhance_gray(gray):
    """保留灰度层次：照片、盖章页、手写彩色底用这个（不二值化）。"""
    flat = flatten_illumination(gray)
    return cv2.normalize(flat, None, 0, 255, cv2.NORM_MINMAX)


# ---- 入口 ---------------------------------------------------------------

def read_image(path):
    """读图并按 EXIF 摆正方向，返回 BGR ndarray。

    为什么不用 `cv2.imread`：手机直出照片带 EXIF Orientation（竖拍记成「需转 90°」），
    `IMREAD_UNCHANGED` **不应用**这个标记，竖拍会变成横躺；`IMREAD_COLOR` 会应用但
    丢掉 alpha、也不处理 CMYK。实测 200x100 图带 Orientation=6：
    `IMREAD_UNCHANGED` 出来还是 (100,200)，`IMREAD_COLOR` 才是 (200,100)。
    扫 A4 竖版是主场景，方向错了整页都白处理。PIL 的 `exif_transpose` 一次到位，
    顺带把调色板/16 位/透明通道统一成 8 位 BGR。
    """
    from PIL import Image, ImageOps

    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ('RGB', 'L'):
                # CMYK 扫描件、调色板 PNG、带 alpha 的截图：先落到 RGB，alpha 用白底压掉
                if im.mode in ('RGBA', 'LA', 'P'):
                    im = im.convert('RGBA')
                    bg = Image.new('RGB', im.size, (255, 255, 255))
                    bg.paste(im, mask=im.split()[-1])
                    im = bg
                else:
                    im = im.convert('RGB')
            arr = np.array(im)
    except Exception as exc:
        raise SystemExit(f'读不到输入图: {path}（{exc}）') from None

    if arr.ndim == 2:
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    if arr.shape[2] == 4:
        return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def process(path_in, path_out, mode='magic', auto_crop=False, grow=0, margin=0.01):
    raw = read_image(path_in)

    gray = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
    corners = detect_page(gray) if auto_crop else None
    if corners is not None:
        # 校正后的边要按同一组四角裁，彩色模式才能和灰度对齐
        matrix = _warp_matrix(corners, margin_ratio=margin)
        if matrix is not None:
            gray = cv2.warpPerspective(gray, matrix, _warp_size(corners, margin), flags=cv2.INTER_CUBIC,
                                       borderMode=cv2.BORDER_REPLICATE)

    # 裁边框只算一次（在增强前的灰度图上算），三种模式共用：同一张照片出三种成品，
    # 裁完尺寸必须一致，否则端上切模式会看到画面跳一下
    box = trim_box(gray)

    if mode == 'gray':
        out = crop_to(enhance_gray(gray), box)
    elif mode == 'color':
        # 彩色页：只压平光照、不动彩色信息；合成时保留原图色相
        base = raw
        if corners is not None:
            matrix = _warp_matrix(corners, margin_ratio=margin)
            if matrix is not None:
                base = cv2.warpPerspective(raw, matrix, _warp_size(corners, margin),
                                           flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        flat = flatten_illumination(gray)
        gain = (flat.astype(np.float32) / np.maximum(gray.astype(np.float32), 1))
        out = np.clip(base.astype(np.float32) * gain[..., None], 0, 255).astype(np.uint8)
        out = crop_to(out, box)
    else:
        out = crop_to(enhance_binary(gray, grow=grow), box)

    if not cv2.imwrite(path_out, out):
        raise SystemExit(f'写不出输出图: {path_out}')
    return {'mode': mode, 'size': [int(out.shape[0]), int(out.shape[1])],
            'corners': [[round(float(x), 1), round(float(y), 1)] for x, y in corners]
            if corners is not None else None}


# ---- 出 PDF -------------------------------------------------------------

def _encode_page(gray, quality=88):
    """把一页编码成 PDF 内嵌流的字节，返回 `(data, filter, bits)`。

    按内容选压缩方式，实测差 11 倍：
      - **二值图（magic 的成品，只有 0/255）**：1bit/px + Flate，1116x1488 实测 30.6 KB；
        同一张图走 JPEG 要 350 KB——二值边缘对 DCT 是最坏情况，
        高频被切成振铃，体积还膨胀。
      - **灰度图**：JPEG 更小（230 KB vs Flate 292 KB），且有损几乎看不出来。
    """
    uniq = np.unique(gray)
    if len(uniq) <= 2 and set(uniq.tolist()) <= {0, 255}:
        bits = (gray > 127).astype(np.uint8)
        packed = np.packbits(bits, axis=1)
        data = zlib.compress(packed.tobytes(), 9)
        return data, '/FlateDecode', 1, None
    ok, buf = cv2.imencode('.jpg', gray, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise SystemExit('JPEG 编码失败')
    return buf.tobytes(), '/DCTDecode', 8, None


def make_pdf(paths, path_out, dpi=150):
    """多张图拼成多页 PDF，一图一页，页面按 A4 大小摆（图按比例居中）。

    为什么手写 PDF 而不引 img2pdf/Pillow：整条链路只为了「排版好的 A4 页」，
    PDF 的图片页语法就十几行；多装一个包等于给守护的依赖面添债。
    压缩方式见 `_encode_page`：二值走 Flate 1bit，灰度走 JPEG。
    """
    a4_w, a4_h = 595.28, 841.89          # A4 的 PDF 点（1/72 英寸）
    pages = []
    for p in paths:
        img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise SystemExit(f'读不到输入图: {p}')
        data, filt, bits, _ = _encode_page(img)
        ih, iw = img.shape
        # 等比缩放到页内（留 12pt 边）
        avail_w, avail_h = a4_w - 24, a4_h - 24
        scale = min(avail_w / iw, avail_h / ih)
        dw, dh = iw * scale, ih * scale
        x, y = (a4_w - dw) / 2, (a4_h - dh) / 2
        pages.append((data, filt, bits, iw, ih, x, y, dw, dh))

    # 对象编号：1=Catalog, 2=Pages, 之后每页 3 个（Page / Contents / Image）
    objs = {}
    kids = []
    for idx, (data, filt, bits, iw, ih, x, y, dw, dh) in enumerate(pages):
        page_no = 3 + idx * 3
        content_no, image_no = page_no + 1, page_no + 2
        kids.append(page_no)
        stream = (f'q {dw:.2f} 0 0 {dh:.2f} {x:.2f} {y:.2f} cm /Im0 Do Q').encode()
        objs[content_no] = b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'\nendstream'
        objs[image_no] = (b'<< /Type /XObject /Subtype /Image /Width %d /Height %d '
                          b'/ColorSpace /DeviceGray /BitsPerComponent %d '
                          b'/Filter %s /Length %d >>\nstream\n'
                          % (iw, ih, bits, filt.encode(), len(data))
                          + data + b'\nendstream')
        objs[page_no] = (('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] '
                          '/Resources << /XObject << /Im0 %d 0 R >> >> /Contents %d 0 R >>')
                         % (a4_w, a4_h, image_no, content_no)).encode()
    objs[1] = b'<< /Type /Catalog /Pages 2 0 R >>'
    objs[2] = ('<< /Type /Pages /Kids [%s] /Count %d >>'
               % (' '.join(f'{k} 0 R' for k in kids), len(kids))).encode()

    out = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = {}
    for no in sorted(objs):
        offsets[no] = len(out)
        out += b'%d 0 obj\n' % no + objs[no] + b'\nendobj\n'
    xref = len(out)
    total = max(objs) + 1
    out += b'xref\n0 %d\n' % total
    out += b'0000000000 65535 f \n'
    for no in range(1, total):
        out += b'%010d 00000 n \n' % offsets.get(no, 0)
    out += (b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'
            % (total, xref))
    with open(path_out, 'wb') as fh:
        fh.write(out)
    return {'pages': len(pages), 'bytes': len(out), 'dpi': dpi}


if __name__ == '__main__':
    arg = sys.argv[1:]
    # 两种子命令：pdf <out.pdf> <img...>；其余按单图增强处理
    if arg and arg[0] == 'pdf':
        if len(arg) < 3:
            raise SystemExit('用法: scan_runner.py pdf <out.pdf> <img1> [img2 ...]')
        info = make_pdf(arg[2:], arg[1])
    else:
        if len(arg) < 2:
            raise SystemExit('用法: scan_runner.py <in> <out> [mode] [auto_crop] [grow]')
        info = process(arg[0], arg[1],
                       mode=arg[2] if len(arg) > 2 else 'magic',
                       auto_crop=(len(arg) > 3 and arg[3] == '1'),
                       grow=int(arg[4]) if len(arg) > 4 else 0)
    # 结果走 stdout 一行 JSON：父进程按最后一行 '{"' 取，不受 uv 自身提示干扰
    sys.stdout.write(json.dumps(info, ensure_ascii=False) + '\n')
