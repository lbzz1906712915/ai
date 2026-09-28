"""军队文职蒸馏库接入出题提示词。

- 知识来源：`~/.dsh/skills/wenzhi/knowledge/`（软链到 ai/skill/wenzhi，同一真相源）。
  按科目选文件（公共科目 01+05，数学类 02），按考点抽最贴合的章节。
- 技巧来源：`~/.dsh/skills/practice/references/`（命题质量必检项 + 时政命题纪律）。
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

WENZHI_DIR = Path(os.environ.get("WENZHI_DIR") or Path.home() / ".dsh" / "skills" / "wenzhi")
PRACTICE_SKILL_DIR = Path(os.environ.get("PRACTICE_SKILL_DIR") or Path.home() / ".dsh" / "skills" / "practice")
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
    """标题命中关键词的最短（最具体）章节；无标题命中再退回正文命中行。"""
    sections = _split_sections(text)
    hits = [(i, len(title)) for i, (title, _level, _body) in enumerate(sections)
            if title and any(k in title for k in keywords)]
    if hits:
        hits.sort(key=lambda pair: pair[1])
        return _section_text(sections, hits[0][0], cap)
    # 标题没命中：正文里找含关键词的行，连同下一行拼一小段
    lines = text.splitlines()
    picked = []
    for i, line in enumerate(lines):
        if any(k in line for k in keywords):
            picked.append(line.strip())
            if i + 1 < len(lines) and lines[i + 1].strip() and not lines[i + 1].startswith("#"):
                picked.append(lines[i + 1].strip())
        if len("\n".join(picked)) >= 600:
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
