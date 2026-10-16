"""AI 出题流水线的纯函数部分（S2 归一化 / S3 配平 / S4 闸门）。

系统主导：答案分布 A–D×5、权重 12/6/2、题干尾巴禁令、选项互异等结构约束
全部由本模块确定性保证；AI 只负责内容生成。红线：
- 配平只交换选项内容的位置，不改题干/选项/解析的语义；
- 闸门只做判定与剔除，不改写题面。
"""
from __future__ import annotations

import json
import random
import re

LETTERS = "ABCD"
CHOICES = tuple(LETTERS)   # 单字母成员判定：`"AB" in "ABCD"` 是 True，字符串包含判不得
PLAN_COUNT = 20
QUESTION_SOLVE_LIMIT_SECONDS = 180  # 单题上限 3 分钟，按普通考生阅读、推理和计算总时长验收
# 权重配额 12/6/2 的唯一生效点已收敛到 ai_question_sets.py 的 _PLAN_WEIGHTS
# （校验与导入共用同一份）；这里曾有一份重复的 PLAN_WEIGHTS，删除以防双源漂移。

# 题干尾巴禁令：分值括号、题号、"本题/根据上述"式引用
TAIL_RE = re.compile(
    r"(（\s*\d+\s*分\s*）|\(\s*\d+\s*分\s*\)|第\s*[一二三四五六七八九十\d]+\s*题|共\s*\d+\s*题|本题|根据上述|综上所述)"
)
# 兜底话术选项禁令：只认「以上…/全部…/都…」这类整句兜底。
# 旧写法 `都?不对?` 里「不」是必需字、前后可选，任何含「不」的选项（并不必然、不矛盾、永不）
# 都被当成兜底话术剔除，属于误杀；改成必须带「以上/全部/都/均」这类指代全体才算。
CATCHALL_RE = re.compile(
    r"(?:以上|上面|四个选项|各选项)[^，。;；]{0,3}(?:对|错|正确|不正确|皆是|都是|都不是|均)"
    r"|(?:全部|全都)(?:正确|错误|对|错)"
    r"|(?:都|均)(?:对|错|正确|不正确|不对)"
)

# 结构模板重复不等于考点重复。以模板形态命中时适度提高阈值；明显相同文本仍拦截。
TEMPLATE_STEM_MARKERS = (
    "下列哪项正确", "下列说法正确", "下列哪项表述正确", "正确的一项是",
    "下列哪一项正确", "哪句话没有语病", "哪句话表述规范",
)
DUPLICATE_DICE_THRESHOLD = 0.65
TEMPLATE_DUPLICATE_DICE_THRESHOLD = 0.82


class GateError(ValueError):
    """题目未过闸门；message 为具体原因。"""


# ---------- 数学题：概念只能在计算中考查 ----------
# 背景（2026-09-25 实盘）：数学1·行列式·第1套 20 题里，「符号 |A| 表示什么」
# 「交换两行行列式怎么变」「余子式是如何得到的」这类纯背性质题占到一半——题干没有一个可算的
# 对象，答对靠记忆而不是算对。官方大纲这一段考的是"定义、性质及计算方法"，性质本身不单独成题。
# 这里只做确定性下限：判不出好题，但能把"整张卷子都在背概念"挡在导入之前；
# 上限靠提示词（MATH 规则块，见 mixins/ai_generation.py）把模型往计算上推。

# 可算对象：LaTeX 公式 $...$ 或任意数字。都没有就是纯文字题（"下列说法正确的是"型）。
MATH_OBJECT_RE = re.compile(r"\$[^$]+\$|\d")
# 计算问法：题干要求算出一个结果（值、等于、最值、面积、个数、化简……）。
MATH_COMPUTE_RE = re.compile(
    r"(计算|求解|求得|代入|化简|等于|值|结果|面积|体积|长度|模长|个数|零点|极大|极小|"
    r"最大|最小|取值范围|比较|是（|为（|＝|=[^=]|则[^，。]{0,20}[为是])"
)
# 背诵型问法：问公式长什么样、记号表示什么、性质/说法对不对。命中即算概念题，
# 与「无计算问法」是或的关系——两条任一成立就判概念题。
MATH_RECALL_RE = re.compile(
    r"(记作|称为|指的是|的含义|表示什么|通常表示|定义是|什么意思|是什么符号|"
    r"(计算|展开|运算|求逆)?公式|法则是|法则为|条件是|"
    r"(下列|哪[一个些])[^。]{0,25}(说法|表述|命题|结论|等式|关系|性质|判断|正确|错误)|"
    r"关于[^。]{2,24}(说法|结论|命题|关系|表述)|"
    r"(正确的是|错误的是|成立的是|关系是|满足什么|如何得到|怎样得到|怎么得到))"
)
# 每套 20 题允许保留的概念题上限：数学卷以计算为主，概念只留 1 成，
# 且必须带具体对象（纯文字的在 MATH_OBJECT_RE 那关已经被判死）。
MATH_CONCEPT_MAX = 2


def is_math_object_free(stem):
    """题干没有任何可算对象（无公式、无数字）——纯文字概念题。"""
    return not MATH_OBJECT_RE.search(stem or "")


def is_math_concept(stem):
    """数学题是否属于「靠背概念就能答」：背问法命中，或压根没有计算问法。

    判定只用来设上限（MATH_CONCEPT_MAX），不单独判死一题：误判最多多留一道，
    不会放过纯文字题——那类由 is_math_object_free 硬闸门挡掉。
    """
    text = stem or ""
    if MATH_RECALL_RE.search(text):
        return True
    return not MATH_COMPUTE_RE.search(text)


def math_gate_errors(item):
    """数学专属闸门项：只判「题干无可算对象」这一条硬伤。"""
    if is_math_object_free(item["stem"]):
        return ["数学题题干无可算对象（无公式无数字，纯文字概念题）"]
    return []


def cap_math_concepts(items, limit=MATH_CONCEPT_MAX):
    """概念题超额剔除：保留计算题，概念题最多留 limit 道（按出现顺序保留）。

    只丢题不改题，返回 (保留列表, 被丢的题列表)；非数学卷不要调用它。
    """
    kept, dropped, concepts = [], [], 0
    for item in items:
        if is_math_concept(item["stem"]):
            concepts += 1
            if concepts > limit:
                dropped.append(item)
                continue
        kept.append(item)
    return kept, dropped



def extract_json_array(text):
    """从模型输出里抠出第一个完整 JSON 数组；容忍代码围栏与前后闲话。

    数组整体解析失败（截断或缺逗号）时打捞：逐个抠出完整的 {} 对象重解析，
    尽量留住已生成的题；一个完整对象都没有才报错。
    """
    t = re.sub(r"^```[a-zA-Z]*\s*", "", (text or "").strip())
    t = re.sub(r"\s*```\s*$", "", t)
    start = t.find("[")
    if start < 0:
        raise ValueError("输出里没有 JSON 数组")
    in_str = False
    escape = False
    depth = 0
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return _parse_or_salvage(t[start:i + 1])
    return _parse_or_salvage(t[start:])


def _parse_or_salvage(chunk):
    """先整体解析；失败则打捞所有平衡的 {} 对象（容缺逗号/尾部截断）。"""
    try:
        items = json.loads(chunk)
    except ValueError:
        items = None
    if isinstance(items, list):
        return items
    salvaged = []
    depth = 0
    span_start = -1
    in_str = False
    escape = False
    for i, ch in enumerate(chunk):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                span_start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and span_start >= 0:
                try:
                    item = json.loads(chunk[span_start:i + 1])
                except ValueError:
                    item = None
                if isinstance(item, dict):
                    salvaged.append(item)
                span_start = -1
    if not salvaged:
        raise ValueError("JSON 数组未闭合") from None
    return salvaged


def normalize_raw(raw):
    """把模型输出的一道题归一化成内部结构；结构非法抛 GateError。

    内部结构：{stem, options:[4 个内容字符串], correct_index, explanation,
    error_tags:[≤2 个短语], weight_hint, point}
    """
    if not isinstance(raw, dict):
        raise GateError("题目必须是对象")
    stem = str(raw.get("stem") or "").strip()
    options_raw = raw.get("options")
    options = []
    if isinstance(options_raw, list):
        for opt in options_raw:
            content = opt.get("content") if isinstance(opt, dict) else opt
            if isinstance(content, str):
                options.append(content.strip())
    if len(options) != 4:
        raise GateError(f"选项必须是4个，收到{len(options)}个")
    correct_raw = raw.get("correct_index", raw.get("answer_index"))
    correct_index = None
    if isinstance(correct_raw, int) and correct_raw in (0, 1, 2, 3):
        correct_index = correct_raw
    elif isinstance(correct_raw, str) and correct_raw.strip().upper() in CHOICES:
        correct_index = LETTERS.index(correct_raw.strip().upper())
    if correct_index is None:
        raise GateError("correct_index 缺失或非法（需要 0-3 或 A-D）")
    explanation = str(raw.get("explanation") or "").strip()
    weight_hint = raw.get("weight_hint", raw.get("weight"))
    try:
        weight_hint = int(weight_hint)
    except (TypeError, ValueError):
        weight_hint = 1
    if weight_hint not in (1, 2, 3):
        weight_hint = 1
    error_tags = raw.get("error_tags", [])
    if isinstance(error_tags, str):
        error_tags = [part.strip() for part in re.split(r"[、,，;；/]", error_tags) if part.strip()]
    if not isinstance(error_tags, list):
        error_tags = []
    error_tags = [str(tag).strip() for tag in error_tags if str(tag).strip()][:2]
    return {
        "stem": stem,
        "options": options,
        "correct_index": correct_index,
        "explanation": explanation,
        "error_tags": error_tags,
        "weight_hint": weight_hint,
        "point": str(raw.get("point") or "").strip(),
    }


# LaTeX 结构标记：\begin{vmatrix} … \end{vmatrix} 这类环境名、控制序列、花括号、
# 矩阵换行 \\ 与列分隔 &。渲染后都不占字。中文、数字、字母和普通标点照算。
_LATEX_MARKUP_RE = re.compile(
    r"\\(?:begin|end)\s*\{[^{}]*\}|\\\\|\\[a-zA-Z]+|[{}&]"
)


def _visible_len(text):
    """长度口径：按"渲染后可见字符"算，不是原始字符串长度。

    先去 `$` 定界符，再去 LaTeX 结构（\\begin{…}/\\end{…}、控制序列、花括号、矩阵里的 & 与 \\\\ 换行）：
    `$\\begin{vmatrix}1&2\\\\3&4\\end{vmatrix}$` 在纸上渲染出来是一个 2×2 行列式（4 个数字），
    原始串却有 40 多字。旧口径只去 `$`，于是题面里矩阵写得多一点的数学题会被
    "解析 4–80 字"、"选项 ≤40 字"这类长度闸门成批误杀（实测关掉模型思考后一批 5 题能杀掉 4 题）。
    """
    t = (text or "").replace("$", "")
    t = _LATEX_MARKUP_RE.sub("", t)
    return len(t)


def gate_question(item):
    """单题质量闸门；返回原因列表（空 = 通过）。只判定，不改写。"""
    errors = []
    stem = item["stem"]
    if _visible_len(stem) < 8 or _visible_len(stem) > 140:
        errors.append("题干长度须在 8–140 字")
    if TAIL_RE.search(stem):
        errors.append("题干带尾巴（题号/分值/引用材料）")
    if CATCHALL_RE.search(" ".join(item["options"])):
        errors.append("选项含兜底话术（以上都对/都不对）")
    if any(_visible_len(opt) < 1 or _visible_len(opt) > 40 for opt in item["options"]):
        errors.append("选项长度须在 1–40 字")
    if len(set(item["options"])) != 4:
        errors.append("选项内容重复")
    if not (4 <= _visible_len(item["explanation"]) <= 80):
        errors.append("解析长度须在 4–80 字")
    if len(item["error_tags"]) > 2:
        errors.append("error_tags 超过 2 个")
    return errors


def repair_weights(items):
    """把权重分布修成 12/6/2：按提示权重降序（稳定）重新指派。

    提示权重代表 LLM 对难度/重要度的意图，指派保序不换位，
    题目顺序与内容完全不变。保证任何输入都产出合法分布。
    """
    order = sorted(range(len(items)), key=lambda i: (-items[i]["weight_hint"], i))
    for pos, idx in enumerate(order):
        items[idx]["weight"] = 3 if pos < 2 else (2 if pos < 8 else 1)
    return items


def balance_letters(items, seed="practice"):
    """把正确项配平成 A–D 各 5：只交换选项内容的位置，语义不变。

    目标序列：5×A-D 按种子洗牌（同一任务内确定、跨任务不可猜）。
    返回 {index: 新字母} 的配平表。
    """
    targets = list(LETTERS * (len(items) // 4 + 1))[: len(items)]
    random.Random(seed or "practice").shuffle(targets)
    moved = {}
    for idx, (item, target) in enumerate(zip(items, targets)):
        current = item["correct_index"]
        if current == LETTERS.index(target):
            continue
        options = item["options"]
        options[current], options[LETTERS.index(target)] = (
            options[LETTERS.index(target)],
            options[current],
        )
        item["correct_index"] = LETTERS.index(target)
        moved[idx] = target
    return moved


_PUNCT_RE = None  # 惰性编译，见 _norm_for_dup


def _norm_for_dup(text):
    """查重归一：去标点/空白，只留实义字符。年份等开头套话因此不再主导相似度。"""
    global _PUNCT_RE
    if _PUNCT_RE is None:
        import re as _re
        _PUNCT_RE = _re.compile(r"[\s，。；：、！？“”‘’（）()《》【】\[\]{}·,.:;!?\-—\"']+")
    return _PUNCT_RE.sub("", text or "")


def _bigrams(text):
    return {text[i:i + 2] for i in range(len(text) - 1)} if len(text) >= 2 else ({text} if text else set())


def _numbers(text):
    """题干里的数字序列（数列、利率、比例题的实质就在这个序列上）。"""
    return re.findall(r"\d+(?:[.,]\d+)?", text or "")


def _template_stem(text):
    text = text or ""
    return any(marker in text for marker in TEMPLATE_STEM_MARKERS)


def _dice_duplicate(a, b, threshold):
    ga, gb = _bigrams(a), _bigrams(b)
    if not ga or not gb:
        return False
    overlap = len(ga & gb)
    return overlap * 2 >= threshold * (len(ga) + len(gb))


def stem_pair_dup(a, b):
    """疑似重复判定：普通题 Dice≥0.65，模板型泛化题提高到0.82；短题干完全相同则判重。

    旧的「前 10 字互含」会把"2026年上半年，我国…"这类公式化开头的不同题全判重；
    二元组重合度衡量的是整体措辞，套话开头只占小部分。
    数字例外：数理题的提法天然雷同（"数列 2，3，5，8，13，（）的下一项"），
    只要两边都给了 ≥2 个数字而序列不同，就是不同的题（换数字正是有效变式），不判重。
    """
    na, nb = _numbers(a), _numbers(b)   # 数字序列看原文：归一会吃掉分隔符
    a, b = _norm_for_dup(a), _norm_for_dup(b)
    if len(a) < 4 or len(b) < 4:
        return False
    if len(na) >= 2 and len(nb) >= 2 and sorted(na) != sorted(nb):
        return False
    if len(a) < 8 and len(b) < 8:
        return a == b
    threshold = TEMPLATE_DUPLICATE_DICE_THRESHOLD if (_template_stem(a) or _template_stem(b)) else DUPLICATE_DICE_THRESHOLD
    return _dice_duplicate(a, b, threshold)


def dedupe_items(items, existing_stems):
    """剔除与题库或批次内重复的题（保留先出现的）；返回 (保留, 剔除原因)。"""
    kept = []
    dropped = []
    seen = [s for s in existing_stems if s]
    for item in items:
        dup_with = next((old for old in seen if stem_pair_dup(item["stem"], old)), None)
        if dup_with is not None:
            dropped.append({"stem": item["stem"][:20], "reason": f"与已有题重复：{dup_with[:12]}…"})
            continue
        kept.append(item)
        seen.append(item["stem"])
    return kept, dropped


# ---------- S4.5 独立事实复核：清掉出题上下文，逐题重判正误 ----------


def _extract_json_object(text):
    """从复核输出里抠出第一个完整 JSON 对象；容忍代码围栏与前后闲话。"""
    t = re.sub(r"^```[a-zA-Z]*\s*", "", (text or "").strip())
    t = re.sub(r"\s*```\s*$", "", t)
    try:
        return json.loads(t)
    except ValueError:
        pass
    start = t.find("{")
    if start < 0:
        raise GateError("复核输出里没有 JSON 对象") from None
    in_str = escape = False
    depth = 0
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except ValueError:
                    raise GateError("复核输出 JSON 不完整") from None
    raise GateError("复核输出 JSON 未闭合")


def parse_fact_review(raw):
    """归一复核结论；除事实字段外，保留可选的 180 秒作答时限判断。

    老任务/旧复核输出没有 time_ok 字段时按未评估处理（None），不因兼容逻辑误删题。
    """
    raw_obj = raw if isinstance(raw, dict) else _extract_json_object(raw)
    if not isinstance(raw_obj, dict):
        raise GateError("复核输出必须是 JSON 对象")
    choice = str(raw_obj.get("choice") or "").strip().upper()
    if choice not in CHOICES and choice not in ("NONE", "MULTI"):
        raise GateError(f"复核 choice 非法：{choice!r}")
    premise_raw = raw_obj.get("premise")
    if isinstance(premise_raw, str):
        premise_raw = premise_raw.strip().lower() not in ("false", "0", "no", "否")
    premise = True if premise_raw is None else bool(premise_raw)
    confident = raw_obj.get("confident")
    if isinstance(confident, str):
        confident = confident.strip().lower() in ("true", "1", "yes")
    if not isinstance(confident, bool):
        confident = False

    def optional_bool(value):
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in ("true", "1", "yes", "是"):
                return True
            if normalized in ("false", "0", "no", "否"):
                return False
        return None

    return {"choice": choice, "premise": premise, "confident": confident,
            "time_assessed": "time_ok" in raw_obj or "time_confident" in raw_obj,
            "time_ok": optional_bool(raw_obj.get("time_ok")),
            "time_confident": optional_bool(raw_obj.get("time_confident")),
            "time_reason": str(raw_obj.get("time_reason") or "").strip()[:80],
            "reason": str(raw_obj.get("reason") or "").strip()[:80]}


# 复核分类：每类都能事后单独处理，不再挤成一条「none + 一句话」。
# kind 取值：premise（题干前提假）/ no_answer（无正解）/ multi（多个正解）/
# answer（复核员选出的是别的项）/ "" （通过）
REVIEW_KINDS = ("premise", "no_answer", "multi", "answer")


def summarize_quality(items, review_stats=None, dedupe_dropped=0, gate_dropped=0):
    """生成可比较的轻量质量账本摘要；不留题目原文或额外个人数据。"""
    items = items or []
    counts = {"items": len(items), "dedupe_dropped": int(dedupe_dropped),
              "gate_dropped": int(gate_dropped)}
    tags = {}
    for item in items:
        for tag in item.get("error_tags", [])[:2]:
            tags[tag] = tags.get(tag, 0) + 1
    counts["error_tags"] = dict(sorted(tags.items(), key=lambda x: (-x[1], x[0]))[:20])
    if review_stats:
        counts["review"] = {
            "checked": int(review_stats.get("checked", 0)),
            "dropped": int(review_stats.get("dropped", 0)),
            "unsure": int(review_stats.get("unsure", 0)),
            "errors": int(review_stats.get("errors", 0)),
            "drop_rate": review_stats.get("drop_rate", 0.0),
            "unsure_rate": review_stats.get("unsure_rate", 0.0),
            "error_rate": review_stats.get("error_rate", 0.0),
            "by_kind": dict(sorted((review_stats.get("by_kind") or {}).items())),
        }
    return counts


def fact_review_verdict(review, correct_index):
    """复核结论判定：返回 ("pass"|"drop"|"unsure", kind, reason)。

    除原有事实/答案复核外，只有独立复核员明确且有把握认为超过 180 秒的题才剔除；
    缺失或不确定的用时判断只标存疑，不因模型未返回新字段误删历史候选。
    """
    choice = review.get("choice", "")
    reason = review.get("reason") or "复核未给出理由"
    sure = bool(review.get("confident"))
    if not review.get("premise", True):
        return ("drop" if sure else "unsure"), ("premise" if sure else "premise_unsure"), reason
    if choice == "MULTI":
        return ("drop" if sure else "unsure"), ("multi" if sure else "multi_unsure"), reason
    if choice == "NONE":
        return ("drop" if sure else "unsure"), ("no_answer" if sure else "no_answer_unsure"), reason
    if choice != LETTERS[correct_index]:
        return ("drop" if sure else "unsure"), ("answer" if sure else "answer_unsure"), reason
    if review.get("time_ok") is False and review.get("time_confident") is True:
        return "drop", "time_limit", review.get("time_reason") or "预计作答超过 180 秒"
    if review.get("time_assessed") and (review.get("time_ok") is not True
                                         or review.get("time_confident") is not True):
        return "unsure", "time_limit_unsure", review.get("time_reason") or "作答用时判断不确定"
    return "pass", "", reason


# 前端渲染是内容驱动的：只有文本里出现成对 $...$ 才会走 KaTeX，所以格式标记必须与内容一致
def detect_format(text):
    """有成对 $...$ 标 markdown_math，否则 plain。"""
    return "markdown_math" if re.search(r"\$[^$]+\$", text or "") else "plain"


def build_payload(subject_id, topic_id, title, items):
    """组装成与手工导入一致的题集载荷（经 _validate_question_set 校验后写入）。"""
    questions = []
    for item in items:
        questions.append({
            "stem": item["stem"],
            "stem_format": detect_format(item["stem"]),
            "answer": LETTERS[item["correct_index"]],
            "weight": item["weight"],
            "options": [
                {"key": key, "content": content, "content_format": detect_format(content)}
                for key, content in zip(LETTERS, item["options"])
            ],
            "explanation": item["explanation"],
            "explanation_format": detect_format(item["explanation"]),
            "error_tags": item["error_tags"],
        })
    return {"subject_id": subject_id, "topic_id": topic_id, "title": title, "source": "ai_generated", "questions": questions}


def batch_plan():
    """20 题分 4 批，每批 ≤5 题并携带该批各槽位的提示权重。"""
    weights = [1] * 12 + [2] * 6 + [3] * 2
    return [weights[i:i + 5] for i in range(0, PLAN_COUNT, 5)]


# 考点侧面解析：把 context 字符串切成 N 个独立侧面，每批 prompt 钉一个，避免模型连续几批
# 撞同一提法（实测：4 批语法题全出"下列句子中，没有语病的一项是"导致 100 题全被查重剔除）。
# 解析规则：
#   1. 中式分隔符「、；,，;」或换行/句号切出多个非空片段；
#   2. 切不出（单段且无明显分隔）时整段作为一个侧面「综合侧面」；
#   3. 切出的侧面数 ≥1 时按出现顺序轮转分配给批次；
#   4. 长度 >120 字的「侧面」直接拒绝（context 单段过长说明不是侧面清单，保留原文原样下发）。
_ASPECT_SEP_RE = re.compile(r"[、；，,;；\n\r。]+")


def parse_aspects(context):
    """把 context 解析为考点侧面列表；解析失败时退回 ['综合侧面']。

    例子：
        '主谓搭配、成分残缺、关联词、句式杂糅' → 4 个侧面
        '重点覆盖极限计算与连续性判断'        → ['综合侧面']
        '...'（空串）                          → ['综合侧面']
    """
    text = (context or "").strip()
    if not text:
        return ["综合侧面"]
    parts = [p.strip(" 　\t:：") for p in _ASPECT_SEP_RE.split(text)]
    parts = [p for p in parts if p]
    if not parts:
        return ["综合侧面"]
    # 任一片段超长视为非侧面清单（很可能是整段补充说明），整段作一个综合侧面下发
    if any(len(p) > 120 for p in parts):
        return [text]
    return parts


def aspect_for_batch(aspects, batch_no, want):
    """按 batch_no 把侧面列表轮转分配给 want 道题；同一批内不同题可换用不同侧面。

    返回长度等于 want 的列表；侧面不足时循环复用。批号作为起点偏移保证不同批次起侧面错开。
    """
    if not aspects:
        return ["综合侧面"] * max(1, want)
    n = len(aspects)
    return [aspects[(batch_no + i) % n] for i in range(max(1, want))]


def prompt_context(existing_stems, limit=40, head=12):
    """防撞车摘要：已有题干片段 + 高频词提示，压新题与旧题撞车。"""
    lines = [f"- {s[:head]}…" for s in existing_stems[:limit]]
    if not lines:
        return "-（该考点暂无已有题目）"
    text = "\n".join(lines)
    # 高频词提示：已有题里出现 ≥3 次的关键词（≥2 字），要求避开这些角度
    from collections import Counter
    counter = Counter()
    STOP = {"下列", "各项", "属于", "不属于", "指出", "正确", "错误", "的是", "关于", "我国", "中国共产党", "中国"}
    for stem in existing_stems:
        for token in STOP:
            stem = stem.replace(token, " ")
        for i in range(len(stem) - 1):
            bigram = stem[i:i + 2]
            if "\u4e00" <= bigram[0] <= "\u9fff" and "\u4e00" <= bigram[1] <= "\u9fff":
                counter[bigram] += 1
    hot = [w for w, n in counter.most_common(12) if n >= 3]
    if hot:
        text += f"\n（以上题目的高频词：{'、'.join(hot)}——含这些词的提法大概率已被考过，请换角度）"
    return text
