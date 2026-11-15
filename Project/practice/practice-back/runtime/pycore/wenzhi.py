"""军队文职蒸馏库接入出题提示词。

- 知识来源：`~/AI/assets/skill/wenzhi/knowledge/`（技能库真相源，守护启动时以 WENZHI_DIR 注入）。
  按科目选文件（公共科目 01+05，数学类 02），按考点抽最贴合的章节。
- 技巧来源：`~/AI/assets/skill/practice/references/`（命题质量必检项 + 时政命题纪律）。
- 文件内容按 mtime 缓存：技能改了，出题提示词自动跟着变。
- 技能目录缺失或无命中时返回空串：出题流程照常，不报错。
- 只依赖标准库；目录可用 WENZHI_DIR / PRACTICE_SKILL_DIR 覆盖（测试用）。
"""
from __future__ import annotations

import os
import re
import threading
from collections import OrderedDict
from pathlib import Path

WENZHI_DIR = Path(os.environ.get("WENZHI_DIR") or Path.home() / ".guard" / "skills" / "wenzhi")
PRACTICE_SKILL_DIR = Path(os.environ.get("PRACTICE_SKILL_DIR") or Path.home() / ".guard" / "skills" / "practice")
KNOWLEDGE_MAX = 1600
TECHNIQUE_MAX = 900
# 数学命题方式一段带改写对照，比通用必检项长；只有数学科目会注入它，单独放宽上限。
MATH_TECHNIQUE_MAX = 1500

# 科目 → 知识文件。公共科目与岗位能力都在 01（含命题通则/易混点），05 是扫描精华互补。
_MATH_MARKS = ("高等数学", "线性代数", "概率论", "概率统计", "数学")
_FILES_MATH = ("knowledge/02-数学1.md",)
_FILES_PUBLIC = ("knowledge/01-公共科目.md", "knowledge/05-扫描精华笔记.md")

# 考点名 → 追加检索关键词（章节标题与考点名不是字面一致时用）。
_TOPIC_SYNONYMS = {
    # 数学1专业考点名称与知识库分章标题并非总是同名；映射到稳定的章节检索词，
    # 避免只按整串考点名搜索时命中空或误取过宽章节。
    "函数、极限和连续": ("函数", "极限", "连续"),
    "一元函数微分学": ("一元函数微分", "导数", "微分中值定理", "极值"),
    "一元函数积分学": ("一元函数积分", "不定积分", "定积分", "反常积分"),
    "多元函数微分学": ("多元函数微分", "偏导数", "全微分", "极值"),
    "多元函数积分学": ("多元函数积分", "二重积分", "三重积分", "曲线积分", "曲面积分"),
    "向量代数与空间解析几何": ("向量", "平面方程", "直线方程", "位置关系"),
    "行列式": ("行列式", "代数余子式", "克莱姆法则"),
    "矩阵": ("矩阵", "秩", "逆矩阵", "初等变换"),
    "线性方程组": ("线性方程组", "有解", "基础解系", "增广矩阵"),
    "矩阵的相似化简": ("相似", "特征值", "特征向量", "对角化"),
    "二次型": ("二次型", "正定", "规范形", "合同"),
    "概率论与数理统计": ("概率", "随机变量", "数字特征", "参数估计"),
    "时事政治": ("时事政治", "时政"),
    "中国国防": ("国防",),
    "人民军队": ("人民军队", "军队", "武装力量"),
    "法治知识": ("法治", "法律"),
    "科学技术": ("科技",),
    "马克思主义哲学": ("马原", "马克思主义哲学", "哲学"),
    "思想道德": ("思想道德", "核心价值观"),
    "中国特色社会主义理论体系": ("中国特色社会主义", "邓小平", "习思想"),
    "习近平新时代中国特色社会主义思想": ("习近平", "新时代"),
    "毛泽东思想": ("毛泽东思想",),
    "中国历史": ("中国历史", "历史"),
    "文化常识": ("文化", "文化科技"),
    "国情国力": ("国情",),
}

# 知识文件缓存：最多 _CACHE_MAX 条（技能文件只有个位数，32 已宽裕），
# 命中移到末尾、超限逐出最旧；mtime 变化照旧即时失效重读。
# ThreadingHTTPServer 下多个出题任务可能并发读，加一把小锁。
_CACHE_MAX = 32
_cache = OrderedDict()  # path -> (mtime, text)
_cache_lock = threading.Lock()


def _read_cached(path):
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return ""
    key = str(path)
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] == mtime:
            _cache.move_to_end(key)
            return hit[1]
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    with _cache_lock:
        _cache[key] = (mtime, text)
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return text


def is_math_subject(subject_name):
    """数学类科目判定（与选知识文件同一份标记，避免两处口径漂移）。"""
    return any(mark in (subject_name or "") for mark in _MATH_MARKS)


def _files_for_subject(subject_name):
    if is_math_subject(subject_name):
        return _FILES_MATH
    return _FILES_PUBLIC


def _split_sections(text):
    """按 2–4 级标题切块；返回 [(标题, 级别, 正文)]。"""
    sections = []
    current_title, current_level, buf = "", 0, []
    for line in text.splitlines():
        match = re.match(r"^(#{2,4})\s+(.*)$", line)
        if match:
            if current_title or buf:
                sections.append((current_title, current_level, "\n".join(buf)))
            current_title, current_level, buf = match.group(2).strip(), len(match.group(1)), []
        else:
            buf.append(line)
    if current_title or buf:
        sections.append((current_title, current_level, "\n".join(buf)))
    return sections


def _section_text(sections, index, cap):
    """取第 index 节（标题+正文，正文吃到下一个同级或更高级标题为止）。"""
    title, level, body = sections[index]
    pieces = [f"【{title}】" if title else ""]
    for nxt in sections[index + 1:]:
        if nxt[1] <= level:
            break
        if nxt[0]:
            pieces.append(f"◆ {nxt[0]}")
        pieces.append(nxt[2])
    pieces.append(body)
    text = "\n".join(piece for piece in pieces if piece)
    return text.strip()[:cap]


def _best_section(text, keywords, cap):
    """优先取标题最具体的单节；没有标题命中时，合并若干高相关正文行。"""
    sections = _split_sections(text)
    hits = []
    for i, (title, _level, _body) in enumerate(sections):
        if not title:
            continue
        matched = [k for k in keywords if k and k in title]
        if matched:
            # 多关键词覆盖通常代表该节更贴近完整考点；再优先具体标题，
            # 避免“函数、极限和连续”被过宽的“函数”小节截走。
            hits.append((i, len(matched), len(title)))
    if hits:
        hits.sort(key=lambda row: (-row[1], row[2]))
        return _section_text(sections, hits[0][0], cap)
    # 标题没命中：按命中词数和行的覆盖度排序，不再因关键词首项/文件顺序截断。
    # 对多个同义关键词设置轻微多样性：优先取每个不同命中词的最佳行，再补高分行。
    lines = text.splitlines()
    ranked = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        matched = [k for k in keywords if k and k in stripped]
        if not matched:
            continue
        score = sum(min(len(k), 10) for k in matched) + min(len(stripped), 180) / 100
        ranked.append((score, i, matched, stripped))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    picked, seen_terms = [], set()
    for _score, index, matched, line in ranked:
        new_terms = set(matched) - seen_terms
        if not new_terms and len(picked) >= 2:
            continue
        picked.append(line)
        seen_terms.update(matched)
        if index + 1 < len(lines):
            nxt = lines[index + 1].strip()
            if nxt and not nxt.startswith("#") and len("\n".join(picked)) + len(nxt) < cap:
                picked.append(nxt)
        if len("\n".join(picked)) >= cap:
            break
    return "\n".join(picked)[:cap]


def knowledge_excerpt(subject_name, topic_name, cap=KNOWLEDGE_MAX):
    """按科目/考点抽取蒸馏知识；无命中或技能缺失返回空串。"""
    keywords = _TOPIC_SYNONYMS.get(topic_name, ()) or (topic_name,)
    pieces = []
    for rel in _files_for_subject(subject_name):
        text = _read_cached(WENZHI_DIR / rel)
        if not text:
            continue
        excerpt = _best_section(text, keywords, cap)
        if excerpt:
            pieces.append(excerpt)
    if not pieces:
        return ""
    return "\n\n".join(pieces)[:cap]


def _reference_section(filename, start_marker, cap):
    """从 practice 技能参考文件里抽 start_marker 起的段落（到下一个 ## 或文件尾）。"""
    text = _read_cached(PRACTICE_SKILL_DIR / "references" / filename)
    if not text:
        return ""
    lines = text.splitlines()
    out, started = [], False
    for line in lines:
        if started and line.startswith("## ") and not line.startswith(start_marker):
            break
        if line.startswith(start_marker):
            started = True
        if started:
            out.append(line)
    return "\n".join(out).strip()[:cap]


def technique_excerpt(topic_name, cap=TECHNIQUE_MAX):
    """命题技巧块：命题质量必检项；时政考点额外加时政命题纪律。"""
    blocks = []
    quality = _reference_section("question-quality.md", "## 必检项", cap)
    if quality:
        blocks.append(quality)
    if "时政" in topic_name:
        discipline = _reference_section("exam-pattern.md", "**时政命题纪律", 800)
        if discipline:
            blocks.append(discipline)
    return "\n\n".join(blocks)[:cap]


def math_technique_excerpt(cap=MATH_TECHNIQUE_MAX):
    """数学命题方式（计算为主，概念只能在计算中考查）。

    只注入数学科目的出题提示词：公共科目带上这段既占 token 又容易被模型套错。
    技能文件缺失时返回空串，由调用方的内置兜底规则顶上。
    """
    return _reference_section("question-quality.md", "## 数学命题方式", cap)


def build_blocks(subject_name, topic_name):
    """出题提示词的两个注入块；没有就给空串，调用方省略对应段落。"""
    return {
        "knowledge": knowledge_excerpt(subject_name, topic_name),
        "technique": technique_excerpt(topic_name),
        "math": math_technique_excerpt() if is_math_subject(subject_name) else "",
    }
