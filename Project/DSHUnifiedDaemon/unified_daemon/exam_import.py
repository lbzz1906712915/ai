"""军队文职真题资料盘点与原卷抽取工具（图文版）。

按"模块 → 题号"对原卷 PDF 做版面切分、题干/选项识别、答案解析对齐、整页/内嵌
图像资源映射。仅做资料数字化，不生成题目。
"""
from pathlib import Path
import base64
import hashlib
import io
import re

try:
    from pypdf import PdfReader
except Exception:  # 依赖缺失时由接口返回明确错误
    PdfReader = None


# 模块切分锚点：版面上出现"二. 岗位能力"等新模块标签时，从该位置重新开始题号。
MODULE_HEADERS = [
    r"^\s*[一二三四五六七八九十]+\s*[.、]\s*公共知识",
    r"^\s*[一二三四五六七八九十]+\s*[.、]\s*岗位能力",
    r"^\s*一[、.]\s*公共知识",
    r"^\s*一[、.]\s*单项选择题",
    r"^\s*一[、.]\s*多项选择题",
    r"^\s*单项选择题",
    r"^\s*多项选择题",
    r"^\s*系列单项选择题",
    r"^\s*系列选择题",
    r"^\s*资料分析",
    r"^\s*常识判断",
    r"^\s*言语理解",
    r"^\s*数量关系",
    r"^\s*判断推理",
    r"^\s*判断",
    r"^\s*公共基础",
    r"^\s*岗位能力",
    r"^\s*材料题",
    r"^\s*（[一二三四五六七八九十]+）\s*",
]
MODULE_RE = [re.compile(p) for p in MODULE_HEADERS]

ANSWER_RES = [
    re.compile(r"正确答案\s*为\s*([A-E]{1,5})"),
    re.compile(r"正确答案\s*[:：]?\s*([A-E]{1,5})"),
    re.compile(r"答\s*案\s*[:：]\s*([A-E]{1,5})"),
    re.compile(r"答案\s*为\s*([A-E]{1,5})"),
    re.compile(r"答案\s*是\s*([A-E]{1,5})"),
]

OPTION_RE = re.compile(r"(?<![\u4e00-\u9fff\dA-Za-z])[A-E][、\.\s]")


def _clean_text(text):
    if not text:
        return text
    # 合并多空白
    s = re.sub(r"[ \t\u00A0\u3000]+", " ", text)
    # 把被换行切断的中文词合拢（不留全角空格）
    s = s.replace("  ", " ")
    # 去掉行内单空格连续出现的位置（"今天 学习" → "今天学习"）
    s = re.sub(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])", "", s)
    # 页眉/模块标题被 PDF 布局提取到上一题尾部时删除
    s = re.sub(r"\s*20\d{2}年军队文职人员招聘考试[^\n]{0,40}(?:题|试卷)", "", s)
    s = re.sub(r"\s*[一二三四五六七八九十]+[.、]\s*(?:岗位能力|公共知识|单项选择题|多项选择题)[：:]?", "", s)
    s = re.sub(r"^\s*[，。、.]+", "", s)
    return s.strip()

# 题号定位：题号 1-200，后跟分隔符（点、点号、空格），再跟文字；常见错位
QUESTION_HEADER_RES = [
    re.compile(r"(?m)^\s*(\d{1,3})\.\d{4}[\-\u2013\u2014~]?\d{0,4}年"),
    re.compile(r"(?m)^\s*(\d{1,3})\.\d{4}年"),
    re.compile(r"(?m)^\s*(\d{1,3})[\.\s、，](?=[^\d\n])"),
    re.compile(r"(?m)^\s*(\d{1,3})、（"),
    re.compile(r"(?m)^\s*(\d{1,3})，"),
    re.compile(r"(?m)^\s*(\d{1,3})\.\s*[^\d\n]"),
]

# "（多选题）"题头
MULTI_HEADER = re.compile(r"^\s*\(?多选题\)?|^\s*（多选题）")


def _safe_path(path):
    p = Path(str(path or "")).expanduser().resolve()
    if not p.is_file() or p.suffix.lower() != ".pdf":
        raise ValueError("path 必须是存在的 PDF 文件")
    return p


def _question_numbers(text):
    return sorted(set(int(x) for x in re.findall(r"(?m)^\s*(\d{1,3})(?=[^\d\n\s])", text)))


def _strip_page_header(text):
    return re.sub(r"20\d{2}年[^。]*?(试题|试卷（解析）|试卷)\n?", "", text, count=1)


def _strip_wechat(text):
    return re.sub(r"公众号[：:][^\n]*\n?", "", text, count=1)


def _layout_text(path):
    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        try:
            t = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            t = page.extract_text() or ""
        pages.append(t)
    return pages


def _page_image_meta(path):
    """返回每页的图元数据：[{page, images:[{name,bytes,mime,data_base64}]}]。"""
    reader = PdfReader(str(path))
    out = []
    for i, page in enumerate(reader.pages):
        items = []
        for img in page.images:
            data = img.data
            suffix = Path(img.name).suffix.lower() or ".bin"
            mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix, "application/octet-stream")
            width = height = 0
            try:
                from PIL import Image
                with Image.open(io.BytesIO(data)) as im:
                    width, height = im.size
            except Exception:
                pass
            # PDF 内常有 10~50px 的字形/百分号碎片；它们不是题干或材料图，禁止进入题库。
            if width and height and (width < 80 or height < 40):
                continue
            items.append({"name": img.name, "mime": mime, "bytes": len(data), "width": width, "height": height, "data_base64": base64.b64encode(data).decode("ascii")})
        out.append({"page": i + 1, "images": items})
    return out


def _render_page_png(path, page_no, dpi=160):
    """渲染整页 PDF 为 PNG（无 pypdfium2/pymupdf 时返回 None, None，由调用方决定是否依赖内嵌图）。"""
    try:
        import pypdfium2 as pdfium  # type: ignore
        pdf = pdfium.PdfDocument(str(path))
        page = pdf[page_no - 1]
        pil = page.render(scale=dpi / 72).to_pil()
        buf = io.BytesIO(); pil.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii"), "image/png"
    except Exception:
        pass
    return None, None


def _module_segments(text):
    """按模块切分文本。返回 [(start_offset, module_name), ...]。"""
    matches = []
    for line_match in re.finditer(r"(?m)^.*$", text):
        line = line_match.group(0)
        for pat in MODULE_RE:
            if pat.match(line):
                # 取行起始位置
                matches.append((line_match.start(), line.strip()))
                break
    # 排序去重
    seen = set()
    uniq = []
    for off, name in matches:
        key = (off, name[:8])
        if key in seen:
            continue
        seen.add(key)
        uniq.append((off, name))
    uniq.sort()
    return uniq


def _find_question_starts(text):
    """返回按出现顺序的去重题号；优先按题号顺序，避免页眉/材料数字干扰。"""
    candidates = []
    # layout PDF 中题号可能前置空行，也可能是“85. ”后直接进入数字/公式；
    # 只接受行首题号并保留分隔符，避免把材料正文数字当题号。
    primary = re.compile(r"(?m)^\s*(\d{1,3})(?=[\.\s、，])")
    for m in primary.finditer(text):
        candidates.append((int(m.group(1)), m.start(), m.end()))
    if not candidates:
        for pat in QUESTION_HEADER_RES:
            for m in pat.finditer(text):
                candidates.append((int(m.group(1)), m.start(), m.end()))
    candidates.sort(key=lambda x: x[1])
    seen = set()
    out = []
    for number, start, end in candidates:
        if number in seen:
            continue
        if number < 1 or number > 200:
            continue
        seen.add(number)
        out.append((number, start, end))
    return out


def _find_options(block):
    """返回 [(key, content_start, content_end)]；option_key 必须在块内是 A-E。"""
    spans = []  # (start, key, content_start)
    last_end = 0
    for m in OPTION_RE.finditer(block):
        key = m.group(0).strip()[0]
        pos = m.start()
        if pos < last_end:
            continue
        spans.append((pos, key, m.end()))
        last_end = m.end()
    options = []
    for i, (start, key, cstart) in enumerate(spans):
        end = spans[i + 1][0] if i + 1 < len(spans) else len(block)
        content = re.sub(r"\s+", " ", block[cstart:end].strip())
        content = _clean_text(content)
        content = re.sub(r"\s*[一二三四五六七八九十]+[.、]\s*(?:岗位能力|公共知识|单项选择题|多项选择题).*", "", content).strip()
        content = re.sub(r"\s*20\d{2}年军队文职人员招聘考试.*", "", content).strip()
        options.append({"key": key, "content": content, "content_format": "plain"})
    for o in options:
        o["content"] = _clean_text(o["content"])
    return options


def _has_image_stub(options):
    return any(o["content"].startswith("（原卷图像选项") for o in options)


def _find_answer(blocks):
    for block in blocks:
        for pat in ANSWER_RES:
            m = pat.search(block)
            if m:
                return m.group(1).replace(" ", "")
    return ""


def inspect(path, include_pages=False, max_page_chars=12000):
    if PdfReader is None:
        raise RuntimeError("PDF 解析依赖 pypdf 不可用")
    p = _safe_path(path)
    reader = PdfReader(str(p))
    pages = []
    for idx, page in enumerate(reader.pages):
        try:
            text = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            text = page.extract_text() or ""
        try:
            image_count = len(page.images)
        except Exception:
            image_count = 0
        item = {"page": idx + 1, "chars": len(text), "image_count": image_count}
        if include_pages:
            item["text"] = text[:max_page_chars]
        pages.append(item)
    text = "\n".join((page.get("text", "") if isinstance(page, dict) else "") for page in pages)
    if not text:
        text = "\n".join(item.get("text", "") for item in pages)
    return {
        "path": str(p),
        "filename": p.name,
        "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        "page_count": len(reader.pages),
        "text_chars": len(text),
        "question_number_hints": _question_numbers(text),
        "embedded_image_count": sum(item["image_count"] for item in pages),
        "pages": pages,
        "warning": "题量提示来自版面文本，不等于正式题量；图片公式/图表必须人工或视觉核对。",
    }


def extract_page_images(path, page, max_images=20):
    if PdfReader is None:
        raise RuntimeError("PDF 解析依赖 pypdf 不可用")
    p = _safe_path(path)
    page_no = int(page)
    reader = PdfReader(str(p))
    if page_no < 1 or page_no > len(reader.pages):
        raise ValueError("page 超出 PDF 页码范围")
    out = []
    for i, image in enumerate(reader.pages[page_no - 1].images[:max_images]):
        data = image.data
        suffix = Path(image.name).suffix.lower() or ".bin"
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix, "application/octet-stream")
        width = height = 0
        try:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as im:
                width, height = im.size
        except Exception:
            pass
        if width and height and (width < 80 or height < 40):
            continue
        out.append({"name": image.name, "mime": mime, "bytes": len(data), "width": width, "height": height, "data_base64": base64.b64encode(data).decode("ascii")})
    return {"path": str(p), "page": page_no, "images": out}


def parse_exam(path, answer_path, question_count, multi_start=None, include_page_images=False):
    """按模块切分原卷，按题号定位题干/选项，把整页图像资源挂到题目。

    返回 dict：path、answer_path、count、questions、page_image_hints、image_assets（base64 列表）
    """
    if PdfReader is None:
        raise RuntimeError("PDF 解析依赖 pypdf 不可用")
    qp = _safe_path(path)
    ap = _safe_path(answer_path)
    qpages = _layout_text(qp)
    apages = _layout_text(ap)
    qtext = _strip_wechat("\n".join(qpages))
    qtext = _strip_page_header(qtext)
    atext = _strip_wechat("\n".join(apages))
    atext = _strip_page_header(atext)
    # 切分模块后按"题号 1..N"严格顺序排列
    starts = _find_question_starts(qtext)
    if not starts:
        raise ValueError("未匹配到题号")
    # 限制到 question_count 题
    expected = list(range(1, int(question_count) + 1))
    have = {n: (s, e) for n, s, e in starts}
    for n in expected:
        if n not in have:
            raise ValueError(f"题号不连续，缺少 {n}")
    # 构建题块
    sorted_starts = sorted(have.items(), key=lambda x: x[0])[: int(question_count)]
    question_blocks = []
    for i, (number, (s, e)) in enumerate(sorted_starts):
        end = sorted_starts[i + 1][1][0] if i + 1 < len(sorted_starts) else len(qtext)
        block = qtext[e:end].strip()
        question_blocks.append((number, block, s, end))
    # 答案解析按"题号 解析"切分；题号用"考查|解析|试题"等中文标识
    answer_starts = []
    for m in re.finditer(r"(?m)^\s*(\d{1,3})\s*(?:、)?\s*(?:(?:\d+[、.]\s*)+)?(?:本题)?\s*(?:考查|考察|解析|试题|分析)", atext):
        answer_starts.append((int(m.group(1)), m.start(), m.end()))
    # 兼容"X 解析"为单页分隔："  X  " 在独立行；没有"考查/解析"标志的，统一从行首数字
    if not answer_starts:
        for m in re.finditer(r"(?m)^\s*(\d{1,3})(?=\s)", atext):
            answer_starts.append((int(m.group(1)), m.start(), m.end()))
    answer_starts.sort(key=lambda x: x[0])
    seen = set()
    answer_blocks = {}
    for number, s, e in answer_starts:
        if number in seen:
            continue
        seen.add(number)
        answer_blocks[number] = (s, e)
    answer_map = {}
    for number, (s, e) in answer_blocks.items():
        end = max(e, 0)
        # 取本块文本直到下一题起点
        next_start = None
        for other, (os, oe) in answer_blocks.items():
            if os > s and (next_start is None or os < next_start):
                next_start = os
        block = atext[e:next_start] if next_start else atext[e:]
        found = ""
        for pat in ANSWER_RES:
            m = pat.search(block)
            if m:
                found = m.group(1).replace(" ", "")
                break
        if found:
            answer_map[number] = found
    # 题块 → 题目
    questions = []
    image_assets = []  # 全卷共用图片资源（按页整页图）由调用方落盘
    page_image_meta = _page_image_meta(qp) if include_page_images else []
    page_image_lookup = {item["page"]: item for item in page_image_meta}
    page_index = []  # 每个题号所在 PDF 页（按 offset 反推）
    # 估算题号所在页：题块起点在 qpages 累计 offset 的页范围
    page_offsets = [0]
    for t in qpages:
        page_offsets.append(page_offsets[-1] + len(t) + 1)  # 加换行
    for number, block, start, end in question_blocks:
        # 题号页
        page_no = 1
        for i, off in enumerate(page_offsets[1:], start=1):
            if start < off:
                page_no = i
                break
        options = _find_options(block)
        # 题干 = 题号标记之后、第一个 A 之前；先剥离题号和模块标题，再切选项
        cleaned = re.sub(r"^\s*\d{1,3}[\.\s、，]*", "", block, count=1)
        cleaned = re.sub(r"^\s*\(?多选题\)?\s*", "", cleaned)
        for pat in MODULE_RE:
            cleaned = pat.sub("", cleaned, count=1)
        if options:
            opt_start = cleaned.find(options[0]["key"] + "、")
            if opt_start < 0:
                opt_start = cleaned.find(options[0]["key"] + ".")
            if opt_start < 0:
                opt_start = cleaned.find(options[0]["key"] + " ")
            stem = cleaned[:opt_start].strip() if opt_start > 0 else cleaned.strip()
        else:
            stem = cleaned.strip()
        stem = _clean_text(stem)
        # _clean_text 在题块解析后再次执行，消除跨行中文词中间的残余空格
        stem = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", stem)
        # 题干看上去就是文件名 / 装饰图标时，原卷原题无文字题干，把图当题干
        if len(stem) <= 4 and not any('\u4e00' <= c <= '\u9fff' for c in stem):
            stem = "[题干见题干图]"
        # 公式/数字占位（数学1 解析里"将 直接代入函数"那种）以" [公式] "占位，提示用户题干图已挂
        stem = re.sub(r"\s{2,}", " ", stem)
        if not options:
            options = [{"key": k, "content": f"（原卷图像选项 {k}）", "content_format": "plain"} for k in "ABCD"]
        correct = answer_map.get(number, "")
        if not correct:
            # 答案缺失：不导出该题
            continue
        # 选项与答案一致性
        if any(ch not in [o["key"] for o in options] for ch in correct):
            raise ValueError(f"第{number}题答案与选项不匹配：{correct}")
        # 多选题判别
        if len(correct) > 1:
            qtype = "multiple_choice"
        elif any(MULTI_HEADER.match(line) for line in block.splitlines()[:3]):
            qtype = "multiple_choice"
            # 多选题补 E
            keys = [o["key"] for o in options]
            if "E" not in keys:
                options.append({"key": "E", "content": "（原卷图像选项 E）", "content_format": "plain"})
        else:
            qtype = "single_choice"
        needs_visual_review = (
            _has_image_stub(options)
            or any(MULTI_HEADER.match(line) for line in block.splitlines()[:3])
            or "图" in stem
            or "如表" in stem
        )
        asset_meta = page_image_lookup.get(page_no)
        asset_payload = []
        if asset_meta and asset_meta.get("images"):
            seen_sha = set()
            for j, img in enumerate(asset_meta["images"]):
                # 用 base64 sha256 前缀 10 位作 dedupe key（同一图片在多题复用时只挂一次）
                import hashlib
                sha = hashlib.sha256(img["data_base64"].encode("ascii")).hexdigest()[:10]
                if sha in seen_sha:
                    continue
                seen_sha.add(sha)
                img_stem = Path(img["name"]).stem
                asset_payload.append({"role": "stem", "option_key": None,
                                      "path": f"/img/exam-assets/{sha}-{img_stem}.png",
                                      "mime": img["mime"],
                                      "alt": f"第{number}题题干图（原卷 {qp.name} 第{page_no}页）",
                                      "data_base64": img["data_base64"],
                                      "bytes": img["bytes"],
                                      "name": img["name"]})
        questions.append({
            "question_number": number,
            "stem": stem,
            "options": options,
            "answer": correct,
            "question_type": qtype,
            "topic_hint": "待按题目内容映射到 Practice 现有考点",
            "needs_visual_review": needs_visual_review,
            "page": page_no,
            "stem_assets": asset_payload,
        })
    if not questions:
        raise ValueError("无可用题目；不导入残卷")
    # 质量闸门：数学公式/图片 PDF 若选项文字缺失过多，禁止生成可导入整卷。
    # 占位图片只能作为人工复核草案，不能伪装成完整题面。
    if "数学1" in qp.name or "数学" in qp.name:
        option_total = sum(len(q.get("options", [])) for q in questions)
        option_nonempty = sum(1 for q in questions for o in q.get("options", []) if o.get("content") and not o.get("content", "").startswith("（原卷图像选项"))
        if option_total and option_nonempty / option_total < 0.95:
            raise ValueError(f"数学真题选项文字识别不足（{option_nonempty}/{option_total}），禁止导入；需先逐题 OCR/视觉识别")
    if len(questions) < int(question_count):
        missing = sorted(set(expected) - {q["question_number"] for q in questions})
        raise ValueError(f"答案缺失导致缺题：{missing[:30]}{'…' if len(missing) > 30 else ''}")
    return {
        "path": str(qp),
        "answer_path": str(ap),
        "count": len(questions),
        "questions": questions,
        "page_image_hints": page_image_meta,
    }
