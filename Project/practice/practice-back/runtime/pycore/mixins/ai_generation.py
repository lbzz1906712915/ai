"""系统主导的 AI 出题：批量生成 → 归一化 → 配平 → 闸门 → 导入。

流水线分工（见 docs/AI_GENERATION_PIPELINE.md）：
- AI 只做内容生成（每批 ≤5 题、带难度提示权重），LLM 调用在后台线程；
- 答案分布 A–D×5、权重 12/6/2、题干禁尾、选项互异、去重全部由系统确定性保证；
- 导入复用题集原子导入（validate → 备份 → 事务写入 → 回读验证），
  只有 ok=true 且 verified=true 才记为导入成功。

任务台账持久化在 generation_tasks 表；前端通过 status 轮询拿进度与日志。
"""
from __future__ import annotations

import calendar
import os
import re
import threading
import time
import traceback

from .. import generation as gen
from .. import llm
from .. import wenzhi
from ..util import fail, json_loads, new_id, now_ts, ok, with_db

_GEN_PROCESS_STARTED_AT = time.time()

MAX_BATCH_ATTEMPTS = 2       # 单批 LLM 重试上限（产量靠后续批次换角度补，不靠单批死磕）
MAX_BATCHES_PER_SET = 20     # 单套批次数上限：事实复核会剔除算错题，必须给候选池留出补题空间
LOG_LIMIT = 120              # 任务日志条数上限
_GEN_PROCESS_STARTED_AT = time.time()  # stale recovery must not race fresh work dispatched by this process
LLM_CALL_WATCHDOG = 300      # 单次 LLM 调用墙钟上限（秒）：套接字超时会被代理的零星字节不断重置，必须用墙钟兜底
                             # 实测 5 题一批正常 100–226s，300s 已留三成余量；再慢的多半是卡死的连接
WAVE_MEMBER_BUDGET = 620     # 单批（含重试）共享预算（秒）：必须够跑两次 300s 的尝试。
                             # 之前是 270s，实测一批常常就要 220s+，结果是第一次尝试把正在返回的调用掐掉，
                             # 第二次只剩几十秒必然超时——整批白烧，任务还被判死。
TASK_TOTAL_TIMEOUT = 30 * 60 # 每套 30 分钟预算：6 批候选（每批实测 100–226s）+ 4 条复核会话，
                             # 再算上单批失败换角度补一次，20 分钟会在一批慢调用上把整套判死
# 多套出题全程串行：套间串行、套内批也串行。多套/多批同时打满模型并发会被限流，
# 曾经导致整批任务失败；产量靠批间换角度补，不靠并发。

# S4.5 独立事实复核：每套题分几条全新小会话，只看题干与选项，与出题上下文完全隔离。
# 设 PRACTICE_FACT_REVIEW=0 可整体关闭（复核调用异常/超时时题目保留，不阻断出题）。
FACT_REVIEW_ENABLED = os.environ.get("PRACTICE_FACT_REVIEW", "1") != "0"
FACT_REVIEW_SPARE = 4        # 候选池备份；事实复核剔除后由后续批次继续补题
FACT_REVIEW_TIMEOUT = 120    # 单条复核会话墙钟（秒）
# 每条会话复核几题：一次塞 24 题时「逐题独立」只是提示词里的一句话，题与题互为线索，
# 且长输出有被 max_tokens 截断的风险。默认 6 题/会话（20+4 候选 = 4 条会话）。
FACT_REVIEW_CHUNK = max(1, int(os.environ.get("PRACTICE_FACT_REVIEW_CHUNK", "6") or 6))
# 复核模型可与出题模型不同（同一个模型判自己的题，等于自己给自己打分）。
# 留空表示沿用出题模型；填了但服务商不认这个模型时，复核整条会话失败并按 fail-open 保留。
FACT_REVIEW_MODEL = os.environ.get("PRACTICE_FACT_REVIEW_MODEL", "").strip()
FACT_REVIEW_SYSTEM_PROMPT = (
    "你是独立审题员。你只能依据自己确有把握的公知事实判断，看不到出题背景，也没有参考资料可查。"
    "题目之间互不佐证，逐题独立判断事实和唯一答案。时间评估只用常规、最短解法作保守判断；"
    "不确定就标时间存疑，绝不能把猜测当作淘汰依据。只输出 JSON 数组，不输出任何其他文字。"
)
FACT_REVIEW_PROMPT_TEMPLATE = """下面 {count} 道单选题。逐题独立完成四方面判断，题与题之间不得互为佐证：
1. premise：题干陈述的前提（事件、时间、主体、条件、数据）是否属实——有一处不属实就是 false。
2. choice：四个选项里有几项在事实层面成立——恰好一项成立给该字母；一项都不成立给 none；两项及以上同时成立给 multi（这是题目失败，不是你看漏）。
3. confident：事实与答案判断有没有把握。没有把握就填 false，宁可存疑不可硬判。
4. time_ok：普通考生熟悉考点后，能否在180秒内从读题到选出答案；明确超时填false。只用你有把握的常规计算步骤估时，不能凭直觉淘汰。
5. time_confident：你对时间判断是否有把握。没把握填false，此题只标时间存疑并保留，不按超时淘汰。事实正确且明确超时的题才应淘汰。

{math_note}
{listing}

只输出一个 JSON 数组，按题号顺序，每个对象：{{"no":题号,"premise":true|false,"choice":"A|B|C|D|none|multi","confident":true|false,"time_ok":true|false,"time_confident":true|false,"time_reason":"用时判断原因，不超过40字","reason":"事实/答案复核理由，不超过40字"}}"""

# 数学题的复核必须落到演算上：不真算一遍就没资格判 choice（复核员迁就标注，
# 和出题模型自己判自己的题是同一类失效）。
MATH_REVIEW_NOTE = (
    "\n【数学题必须真算，但题量必须短】用常规、最简步骤独立计算，优先小整数/整洁数据；"
    "记录实际必要步骤，不做无关展开。判断一般熟悉的考生能否在180秒内完成读题、计算和作答。"
    "算出结果后再与四个选项核对：唯一匹配给该字母，无匹配给 none，多项匹配给 multi。"
    "没亲自算出结果则 confident=false；对用时没把握则 time_confident=false，不能估计超时就淘汰。"
    "不要因为「这看着像教材里的性质」就判定题目成立。\n"
)


def _subject_category(subject_name):
    """题集标题前缀用「科目类别」而非科目名：数学1专业科目含高等数学/线性代数/概率论与数理统计
    三科，题库既有题集统一以「数学1」开头（如「数学1·向量代数与空间解析几何·第2套」）；
    其余科目类别就是科目名本身（如「公共基础知识·时事政治·第4套」）。"""
    return "数学1" if subject_name in ("高等数学", "线性代数", "概率论与数理统计") else (subject_name or "")


def _next_set_numbers(conn, subject_name, topic_name, count):
    """本任务各套该用的「第N套」序号：接着该考点已有最大序号连续递增（对齐题库既有命名惯例
    「{科目类别}·{考点}·第N套」）。占位集标题带 ·AI生成中 后缀，不参与计数。"""
    prefix = f"{_subject_category(subject_name)}·{topic_name}·第"
    rows = conn.execute("SELECT title FROM question_sets WHERE title LIKE ?", (prefix + "%",)).fetchall()
    used = []
    for (title,) in rows:
        m = re.match(r"^" + re.escape(prefix) + r"(\d+)套$", title or "")
        if m:
            used.append(int(m.group(1)))
    start = (max(used) if used else 0) + 1
    return list(range(start, start + max(1, count)))


SYSTEM_PROMPT = (
    "你是军队文职考试的单选题出题专家。只输出 JSON，不输出任何解释、注释或代码围栏外的文字。"
    "所有考点、史实、法条、数据必须真实准确，没有依据的考点直接跳过，绝不编造。"
    "优先考高频、明确、可辨认的核心知识，不出偏门细点或故意绕弯题；每题只围绕一个主要考点，"
    "普通考生熟悉考点后应能在180秒内读题、推理/计算并选出答案。数学计算以简单短步骤为主，"
    "难度来自核心知识辨析，不靠冗长题干、繁琐计算或多条件套叠。干扰项似是而非但正确项唯一。"
)

DIFFICULTY_HINTS = {
    "low": "基础档：直接识别一个高频核心知识，或做一次简单应用；题干短，判断路径清楚。",
    "medium": "常规档：围绕一个核心知识点做常见应用或相邻概念辨析，最多一层关键推理；不得堆多个考点。",
    "high": "提升档：仍只考一个高频核心知识，可加一个常见条件或易错变式；不得用冷门知识、多重条件、长推理或复杂计算拔高，整体仍须在180秒内完成。",
}

# 数学1 各档仍以真实计算承载知识点，但把复杂度封顶：知识辨析为主，计算只作简短验证。
MATH_DIFFICULTY_HINTS = {
    "low": "基础档：一个高频核心知识配一次代入、一步基本求导/积分或一个二阶行列式的短计算；数据小而整齐，通常1步。",
    "medium": "常规档：一个核心知识点配至多两步常规计算，最多用一次熟悉性质化简；不扩成综合题。",
    "high": "提升档：考一个核心知识的常见易错变式，计算仍控制在三步内；不出繁琐展开、长方程组、多重分类讨论、多性质串联或偏门结论，保证180秒内可完成。",
}

# 数学命题方式的兜底：技能 references 缺失（或那段被删）时仍然把硬要求写进提示词，
# 与 generation.py 的确定性闸门同一口径。正常情况下这段被文件里的完整版替换。
MATH_RULES_FALLBACK = (
    "数学1主要考高频核心知识，知识点要明确、不绕。概念、性质和公式仍须放进真实计算，不能改成纯背诵；"
    "但计算以简单短算为主：通常一步，最多两三步，数据小且整齐，只用一个核心性质。"
    "避免繁琐展开、复杂分数/大数字、多重分类讨论、多个性质串联、长方程组和偏门定理；"
    "按普通考生熟悉考点后从读题到选出答案不超过180秒设计。"
    "题干给出可算对象，四个选项至少三项为计算结果或表达式，错项对应常见计算错误。"
)

USER_PROMPT_TEMPLATE = """科目：{subject_name}
考点：{topic_name}
命题补充要点：{context}
{knowledge_block}
【任务】出 {count} 道单选题，覆盖考点的不同侧面，互不重复。只输出一个 JSON 数组，每个对象字段：
- stem：题干，单一完整问句或判断句，8–140 字；不带题号、不带"（N分）"括号、不写"根据上述/本题"这类引用词
- options：恰好 4 个字符串（按 A/B/C/D 顺序的内容）；互不相同，各 1–40 字，不用"以上都对/都不对"
- correct_index：正确项下标 0–3
- explanation：解析，一句话 4–80 字，点破考点并说明错误项为何错
- error_tags：0–2 个易错标签短语，如 ["时间混淆"]
- weight_hint：难度提示 1（基础直接）/2（常规应用）/3（核心易错变式）；数学科目按下面的「数学命题方式」控制短计算，权重不得变成冷门或绕题理由
- point：本题主考的考点短语
- 公式写法（stem / options / explanation 三个字段一律适用）：凡出现公式、函数、指数下标、区间集合、比较号、根号、分数、复合函数等数学表达式，一律用 LaTeX 并用单个 $...$ 包住（如 $x^{{2}}$、$a \\leq b$、$\\sqrt{{x+1}}$），公式与中文之间留一个空格；复合函数必须写成 $(g\\circ f)(x)$ 这种形式，禁止写裸 Unicode 数学字符（² ³ ∘ √ ≤ ≥ ≠ ∈ ∉ ∪ ∩ ⊆ ∅ ± ∞ π －）；纯数字、纯中文不要包 $。长度均按渲染后可见字符计，$ 符号本身不计入上面各字段的字数。

【命题依据（军队文职蒸馏资料，考点细节、提法、数字以这里为准，资料没有的按通行教材写）】
{knowledge}

【出题技巧（生成时逐条自查）】
{technique}
{math_rules}{weak_block}
【已有题目开头】（新题不得与它们相似，也不得重复它们已考查的提法或角度：下面出现过的会议、提法、数字、人物一律不要再出，改从本考点的其他侧面命题）：
{existing}

【本批难度提示】按顺序对应每题的 weight_hint：{hints}
【整套难度档位】{difficulty_hint}
【时间预算】单题按180秒以内可完成设计：将读题、理解考点、必要推理/计算和选择答案都计入；不能仅因模型能算出答案就视为合格。优先简洁题干和一个清晰判定点。"""


class AIGenerationMixin:
    """AI 出题任务：启动（后台线程）、状态轮询、取消。"""

    # 任务在跑的注册表（类级：与实例无关，worker/recover 都看它）
    _GEN_LIVE = set()
    _GEN_LIVE_LOCK = threading.Lock()
    # 全局串行闸门：不同考点/科目的任务也必须排队，避免同时占用模型通道触发限流。
    # worker 线程可先注册为 live，再在此处等待；取消请求仍可由轮询处理。
    _GEN_SERIAL_LOCK = threading.Lock()
    # result 字典的写入锁：并行波次里多个线程会同时打日志
    _GEN_RESULT_LOCK = threading.Lock()

    # ---------- 模型配置 ----------

    def _ai_llm_config(self):
        """GET /ai/llm/config：工具服务下发的模型清单（脱敏）+ 当前出题模型。"""
        try:
            providers, source = llm.available_providers()
        except llm.LLMError as exc:
            return fail(503, str(exc), error_code="LLM_CONFIG_UNAVAILABLE")
        current = llm.load_selection()
        return ok({
            "source": source,
            "providers": [
                {"id": p["id"], "name": p["name"], "models": p["models"]}
                for p in providers
            ],
            "current": current,
        })

    def _ai_llm_select(self):
        """POST /ai/llm/config：切换出题模型 {provider, model}；写盘供流水线读取。"""
        body = self._body() if hasattr(self, "_body") else {}
        provider = str((body or {}).get("provider") or "").strip()
        model = str((body or {}).get("model") or "").strip()
        if not provider or not model:
            return fail(400, "provider 和 model 必填", error_code="VALIDATION_ERROR")
        try:
            selection = llm.save_selection(provider, model)
        except llm.LLMError as exc:
            return fail(422, str(exc), error_code="LLM_SELECT_FAILED")
        return ok({"selection": selection})

    # ---------- 任务台账 ----------

    def _gen_task_dict(self, row):
        try:
            result = json_loads(row["result"], {})
        except Exception:
            result = {}
        if not isinstance(result, dict):
            result = {}
        return {
            "task_id": row["id"], "subject_id": row["subject_id"], "topic_id": row["topic_id"],
            "model": result.get("model") or {},
            "context": row["context"], "set_count": row["set_count"],
            "difficulty": row["difficulty"] if "difficulty" in row.keys() else "medium",
            "dry_run": bool(row["dry_run"]), "allow_overwrite": bool(row["allow_overwrite"]),
            "status": row["status"], "error": row["error"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "finished_at": row["finished_at"], "result": result,
        }

    def _gen_get_task(self, task_id):
        with with_db() as conn:
            row = conn.execute("SELECT * FROM generation_tasks WHERE id=?", (task_id,)).fetchone()
        return self._gen_task_dict(row) if row else None

    def _gen_update(self, task_id, conn=None, **fields):
        fields["updated_at"] = now_ts()
        sets = ", ".join(f"{key}=?" for key in fields)
        args = list(fields.values()) + [task_id]
        if conn is not None:
            conn.execute(f"UPDATE generation_tasks SET {sets} WHERE id=?", args)
            return
        with with_db() as conn:
            conn.execute(f"UPDATE generation_tasks SET {sets} WHERE id=?", args)
            conn.commit()

    def _gen_log(self, task_id, result, message, level="info"):
        with self._GEN_RESULT_LOCK:
            logs = result.get("logs") if isinstance(result.get("logs"), list) else []
            logs.append({"ts": now_ts(), "level": level, "message": str(message)[:300]})
            result["logs"] = logs[-LOG_LIMIT:]

    # ---------- LLM 批次 ----------

    def _gen_weak_hints(self, topic_id):
        """取该考点答错记录（weak_points，即进度弹窗「待加强细点」同一数据源），
        拼成提示词注入块；没有错题记录时返回空串。"""
        with with_db() as conn:
            rows = conn.execute(
                "SELECT tag, wrong_count, correct_streak FROM weak_points "
                "WHERE topic_id=? AND wrong_count>0 ORDER BY wrong_count DESC LIMIT 8",
                (topic_id,)).fetchall()
        if not rows:
            return ""
        parts = []
        for tag, wrong, streak in rows:
            state = "尚未开始纠正" if not streak else f"已连续答对 {streak} 次"
            parts.append(f"{tag}（错 {wrong} 次，{state}）")
        return ("【练习者易错点（进度页「待加强细点」同源）】本考点练习者曾多次答错以下细点，"
                "请优先围绕它们出变式题，干扰项针对这些易错处设计：\n" + "\n".join(f"- {p}" for p in parts))

    def _gen_call_llm(self, provider, subject_name, topic_name, context, existing_lines, hints, task_id, result, weak_block="", difficulty="medium"):
        """调一次 LLM 生成一批；返回 (normalized 题目列表, usage)。"""
        blocks = wenzhi.build_blocks(subject_name, topic_name)
        knowledge_block = f"\n【命题依据预览】{blocks['knowledge'][:160]}\n" if blocks["knowledge"] else ""
        math_mode = wenzhi.is_math_subject(subject_name)
        # 数学卷单独挂核心知识+短计算规则：技能 references 有就用它，缺失时用内置兜底；
        # 仍要求真实计算，但不以繁琐运算拔高难度。
        math_rules = ""
        if math_mode:
            math_rules = ("\n【数学命题方式（本批逐条遵守：违反的题会被闸门剔除，整套会因此多补几批）】\n"
                          + (blocks.get("math") or MATH_RULES_FALLBACK) + "\n")
        difficulty_hints = MATH_DIFFICULTY_HINTS if math_mode else DIFFICULTY_HINTS
        prompt = USER_PROMPT_TEMPLATE.format(
            subject_name=subject_name, topic_name=topic_name,
            context=context or "无", count=len(hints),
            knowledge_block=knowledge_block,
            weak_block=weak_block + "\n" if weak_block else "",
            knowledge=blocks["knowledge"] or "（本考点没有命中蒸馏资料，按通行教材与大纲出题）",
            technique=blocks["technique"] or "（无附加技巧）",
            math_rules=math_rules,
            existing=existing_lines or "-（该考点暂无已有题目）",
            hints="、".join(str(h) for h in hints),
             difficulty_hint=difficulty_hints.get(difficulty, difficulty_hints["medium"]),
        )
        response = llm.chat(provider, [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ], max_tokens=16384, temperature=0.85, timeout=420, thinking="enabled")
        usage = {"prompt": response["prompt_tokens"], "completion": response["completion_tokens"]}
        raws = gen.extract_json_array(response["text"])
        if not isinstance(raws, list) or not raws:
            raise ValueError("LLM 输出不是非空 JSON 数组")
        items = []
        for pos, raw in enumerate(raws, 1):
            try:
                items.append(gen.normalize_raw(raw))
            except gen.GateError as exc:
                self._gen_log(task_id, result, f"第{pos}条输出丢弃：{exc}", "warn")
        if not items:
            raise ValueError("本批没有可用的题目")
        return items, usage

    def _gen_generate_batch(self, provider, subject_name, topic_name, context, bank_stems, task_stems, hints, task_id, result, deadline=None, weak_block="", difficulty="medium"): 
        """带重试的一批生成；返回 (items, batch_meta)。items 已过闸门、去重。
        deadline：任务总墙钟（time.monotonic 基准），成员预算据此收敛。"""
        import time as _time

        attempt = 0
        last_error = None
        started = _time.monotonic()
        while attempt < MAX_BATCH_ATTEMPTS:
            attempt += 1
            # 成员级预算：本批所有重试共享 WAVE_MEMBER_BUDGET，并且不得越过任务总时限，
            # 否则一次慢调用就能把整套拖到强制终止。
            spent = _time.monotonic() - started
            left = WAVE_MEMBER_BUDGET - spent
            if deadline:
                left = min(left, deadline - _time.monotonic())
            if left <= 10:
                raise RuntimeError(f"本批剩余预算 {int(max(0.0, left))}s（成员预算 {WAVE_MEMBER_BUDGET}s 或任务时限）不足，放弃重试")
            existing_lines = gen.prompt_context(bank_stems + task_stems)
            box: dict = {}
            def _call():
                try:
                    box["res"] = self._gen_call_llm(
                        provider, subject_name, topic_name, context, existing_lines, hints, task_id, result,
                        weak_block=weak_block, difficulty=difficulty)
                except (llm.LLMError, ValueError) as exc:
                    box["err"] = exc
                except Exception as exc:  # 防御：任何异常都归一为批次失败
                    box["err"] = llm.LLMError(str(exc))
            t = threading.Thread(target=_call, name=f"gen-llm-{task_id}-{attempt}", daemon=True)
            t.start()
            now_left = WAVE_MEMBER_BUDGET - (_time.monotonic() - started)
            if deadline:
                now_left = min(now_left, deadline - _time.monotonic())
            join_cap = max(10, min(LLM_CALL_WATCHDOG, now_left))
            t.join(timeout=join_cap)
            if t.is_alive():
                last_error = f"LLM 调用超过 {join_cap}s 未返回（墙钟超时）"
                self._gen_log(task_id, result, f"第 {attempt}/{MAX_BATCH_ATTEMPTS} 次尝试失败：{last_error}", "warn")
                continue
            if "err" in box:
                last_error = str(box["err"])
                self._gen_log(task_id, result, f"第 {attempt}/{MAX_BATCH_ATTEMPTS} 次尝试失败：{last_error}", "warn")
                continue
            items, usage = box["res"]
            # 闸门：只判定不改写。数学科目多加一条硬判：题干没有可算对象的纯文字概念题不进池。
            math_mode = wenzhi.is_math_subject(subject_name)
            kept, gate_dropped = [], []
            for item in items:
                errors = gen.gate_question(item)
                if math_mode:
                    errors = errors + gen.math_gate_errors(item)
                if errors:
                    gate_dropped.append({"stem": item["stem"][:20], "reasons": errors})
                else:
                    kept.append(item)
            # 去重：对题库、本任务已收题、本批内部
            deduped, dup_dropped = gen.dedupe_items(kept, bank_stems + task_stems)
            for d in gate_dropped:
                self._gen_log(task_id, result, f"闸门剔除「{d['stem']}…」：{'；'.join(d['reasons'])}", "warn")
            for d in dup_dropped:
                self._gen_log(task_id, result, f"查重剔除「{d['stem']}…」：{d['reason']}", "warn")
            meta = {
                "attempt": attempt, "requested": len(hints), "generated": len(items),
                "kept": len(deduped),
                "gate_dropped": len(gate_dropped), "dup_dropped": len(dup_dropped),
                "tokens": usage,
                "duration_ms": int((_time.monotonic() - started) * 1000),
                "items": deduped,
            }
            return deduped, meta
        raise RuntimeError(f"同一批重试 {MAX_BATCH_ATTEMPTS} 次仍失败：{last_error}")

    def _review_provider(self, provider, task_id, result):
        """复核模型：默认沿用出题模型；设了 PRACTICE_FACT_REVIEW_MODEL 就用另一个。"""
        if not FACT_REVIEW_MODEL or FACT_REVIEW_MODEL == provider.get("model"):
            return provider
        swapped = dict(provider)
        swapped["model"] = FACT_REVIEW_MODEL
        self._gen_log(task_id, result, f"事实复核改用独立模型：{FACT_REVIEW_MODEL}")
        return swapped

    def _review_listing(self, group, offset):
        return "\n".join(
            f"{offset + no}. {item['stem']}\n"
            f"A. {item['options'][0]}\nB. {item['options'][1]}\n"
            f"C. {item['options'][2]}\nD. {item['options'][3]}"
            for no, item in enumerate(group, 1))

    def _gen_fact_review_items(self, provider, items, task_id, result, deadline=None, math_mode=False):
        """S4.5 独立事实复核：候选题按 FACT_REVIEW_CHUNK 分几批，每批一条全新会话。

        隔离要求：不带出题上下文、命题依据、已有题干，只有题干与四个选项；看不到标注答案。
        判定分四类分开落账：题干前提假（premise）/ 无正解（no_answer）/ 多项正解（multi）/
        正解与标注不一致（answer）；只有复核员"自信"才剔除，不自信记存疑保留。
        单条会话失败或超时只让该批全部保留（fail-open），复核不阻断出题。
        台账（stats["items"]）记下每题结论，事后能区分"复核通过"和"没复核上"。
        """
        stats = {"checked": 0, "dropped": 0, "unsure": 0, "errors": 0,
                 "chunks": 0, "by_kind": {}, "items": []}
        if not FACT_REVIEW_ENABLED or not items:
            stats["skipped"] = True
            return items, stats
        reviewer = self._review_provider(provider, task_id, result)
        kept = []
        chunk = FACT_REVIEW_CHUNK
        for start in range(0, len(items), chunk):
            group = items[start:start + chunk]
            if deadline is not None and time.monotonic() > deadline:
                stats["halted"] = True
                self._gen_log(task_id, result, "任务时限将到，剩余候选题未经复核直接保留", "warn")
                for offset, item in enumerate(items[start:], start + 1):
                    stats["by_kind"]["unchecked"] = stats["by_kind"].get("unchecked", 0) + 1
                    stats["items"].append({"no": offset, "stem": item["stem"][:28],
                                           "verdict": "keep", "kind": "unchecked", "reason": ""})
                kept.extend(items[start:])
                break
            stats["chunks"] += 1
            prompt = FACT_REVIEW_PROMPT_TEMPLATE.format(count=len(group),
                                                        math_note=MATH_REVIEW_NOTE if math_mode else "",
                                                        listing=self._review_listing(group, start))
            try:
                response = llm.chat(
                    reviewer, [
                        {"role": "system", "content": FACT_REVIEW_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ], max_tokens=2048, temperature=0.0, timeout=FACT_REVIEW_TIMEOUT,
                    thinking="enabled")
                with self._GEN_RESULT_LOCK:
                    review_tokens = result.get("review_tokens")
                    if not isinstance(review_tokens, dict):
                        review_tokens = {"prompt": 0, "completion": 0}
                        result["review_tokens"] = review_tokens
                    review_tokens["prompt"] += response.get("prompt_tokens") or 0
                    review_tokens["completion"] += response.get("completion_tokens") or 0
                verdicts = {v.get("no"): v for v in gen.extract_json_array(response["text"])
                            if isinstance(v, dict) and isinstance(v.get("no"), int)}
            except (llm.LLMError, gen.GateError, ValueError) as exc:
                stats["errors"] += len(group)
                self._gen_log(task_id, result,
                              f"复核会话 {stats['chunks']} 整批失败，{len(group)} 题保留：{str(exc)[:80]}", "warn")
                kept.extend(group)
                continue
            for offset, item in enumerate(group, 1):
                no = start + offset
                raw = verdicts.get(no)
                if raw is None:
                    stats["errors"] += 1
                    stats["by_kind"]["missing"] = stats["by_kind"].get("missing", 0) + 1
                    stats["items"].append({"no": no, "stem": item["stem"][:28], "verdict": "keep",
                                           "kind": "missing", "reason": "复核未给出该题结论"})
                    kept.append(item)
                    continue
                try:
                    review = gen.parse_fact_review(raw)
                except gen.GateError as exc:
                    stats["errors"] += 1
                    stats["by_kind"]["invalid"] = stats["by_kind"].get("invalid", 0) + 1
                    stats["items"].append({"no": no, "stem": item["stem"][:28], "verdict": "keep",
                                           "kind": "invalid", "reason": str(exc)[:60]})
                    kept.append(item)
                    continue
                verdict, kind, reason = gen.fact_review_verdict(review, item["correct_index"])
                stats["checked"] += 1
                stats["by_kind"][kind or "pass"] = stats["by_kind"].get(kind or "pass", 0) + 1
                time_kind = isinstance(kind, str) and kind.startswith("time_limit")
                stats["items"].append({"no": no, "stem": item["stem"][:28], "verdict": verdict,
                                       "kind": kind, "choice": review["choice"],
                                       "reason": (review.get("time_reason") if time_kind else review["reason"]) or reason})
                if verdict == "drop":
                    stats["dropped"] += 1
                    self._gen_log(task_id, result, f"事实复核剔除「{item['stem'][:16]}…」（{kind}）：{reason}", "warn")
                    continue
                if verdict == "unsure":
                    stats["unsure"] += 1
                    self._gen_log(task_id, result, f"复核存疑保留「{item['stem'][:16]}…」（{kind}）：{reason}", "warn")
                kept.append(item)
        return kept, stats

    def _gen_batch_hints(self, batch_no, short):
        """第 batch_no 批的提示权重：前两批固定 5 题/批拉产量，之后按缺口收；批间错开起点防撞车。"""
        want = 5 if batch_no < 2 else min(5, max(1, short))
        flat = [h for grp in gen.batch_plan() for h in grp]
        start = (batch_no * want) % len(flat)
        return [flat[(start + j) % len(flat)] for j in range(want)]

    # ---------- 主流程（后台线程） ----------

    def _gen_worker(self, task_id):
        # Claim liveness before opening/reading task state. Status polling can invoke
        # stale recovery concurrently as soon as the thread is scheduled.
        # 实际模型调用由下方全局串行闸门保护，多个任务只排队不并发。
        with self._GEN_LIVE_LOCK:
            self._GEN_LIVE.add(task_id)
        try:
            # 全局串行：同一时刻只允许一个出题任务实际调用模型，避免多个任务触发通道限流。
            with self._GEN_SERIAL_LOCK:
                self._gen_run(task_id)
        except Exception as exc:  # 线程内任何异常都要落到任务状态上
            try:
                traceback.print_exc()
                result = self._gen_get_task(task_id)["result"]
                self._gen_log(task_id, result, f"任务失败：{exc}", "error")
                self._gen_update(task_id, status="failed", error=str(exc)[:500],
                                 finished_at=now_ts(), result=json_dumps_safe(result))
            except Exception:
                traceback.print_exc()
        finally:
            try:
                with self._GEN_LIVE_LOCK:
                    self._GEN_LIVE.discard(task_id)
            except Exception:
                pass
            # 兜底：无论哪条路径终结，占位题集都要撤下
            try:
                task = self._gen_get_task(task_id)
                if task and task["status"] in ("completed", "failed", "cancelled"):
                    self._gen_remove_placeholder((task["result"] or {}).get("placeholder"))
            except Exception:
                traceback.print_exc()

    def _gen_run(self, task_id):
        task = self._gen_get_task(task_id)
        if not task or task["status"] not in ("pending", "running"):
            return
        result = task["result"]
        self._gen_update(task_id, status="running")
        # A status poll may race between the DB transition above and this worker's
        # LIVE registration. Stamp progress immediately so recovery cannot mistake
        # freshly dispatched work for a stale task during model/config loading.
        self._gen_update(task_id)

        try:
            provider = llm.load_provider()
        except llm.LLMError as exc:
            self._gen_log(task_id, result, f"无法启动：{exc}", "error")
            self._gen_update(task_id, status="failed", error=str(exc), finished_at=now_ts(), result=json_dumps_safe(result))
            return
        result["model"] = result.get("model") or {"provider": provider["id"], "model": provider["model"]}
        self._gen_log(task_id, result, f"模型：{provider['id']} / {provider['model']}")
        self._gen_update(task_id, result=json_dumps_safe(result))

        with with_db() as conn:
            subject = conn.execute("SELECT name FROM subjects WHERE id=?", (task["subject_id"],)).fetchone()
            topic = conn.execute("SELECT name FROM topics WHERE id=?", (task["topic_id"],)).fetchone()
        if not subject or not topic:
            self._gen_update(task_id, status="failed", error="科目或考点不存在", finished_at=now_ts(), result=json_dumps_safe(result))
            return
        subject_name, topic_name = subject[0], topic[0]
        # 数学科目走单独的命题口径：概念只能在计算中考查（提示词 + 闸门 + 配额三处同时生效）。
        math_mode = wenzhi.is_math_subject(subject_name)
        blocks = wenzhi.build_blocks(subject_name, topic_name)
        if blocks["knowledge"]:
            self._gen_log(task_id, result, f"已注入 wenzhi 蒸馏 {len(blocks['knowledge'])} 字 + 命题技巧 {len(blocks['technique'])} 字")
        else:
            self._gen_log(task_id, result, "wenzhi 蒸馏未命中该考点，按通行教材出题")
        if math_mode:
            self._gen_log(task_id, result,
                          f"数学科目：启用计算命题口径（提示词 {len(blocks.get('math') or MATH_RULES_FALLBACK)} 字 + "
                          f"无可算对象闸门 + 纯概念题每套上限 {gen.MATH_CONCEPT_MAX} 道）")
        weak_block = self._gen_weak_hints(task["topic_id"])
        if weak_block:
            self._gen_log(task_id, result, "已注入练习者易错点（进度页「待加强细点」同源），本批将侧重出变式题")
        else:
            self._gen_log(task_id, result, "该考点暂无错题记录，按常规命题")

        # 占位题集：先挂到题库（不可练习），任务终结时移除；标题用独立名，避免与真实题集撞 set_id
        placeholder = None
        try:
            placeholder = self._gen_import_placeholder(
                task["subject_id"], task["topic_id"], topic_name,
                f"{topic_name}·AI生成中")
        except Exception as exc:
            self._gen_log(task_id, result, f"占位题集创建失败（不影响出题）：{exc}", "warn")
        if placeholder:
            result["placeholder"] = {"set_id": placeholder["set_id"], "title": placeholder["title"],
                                     "question_ids": placeholder["question_ids"]}
            self._gen_update(task_id, result=json_dumps_safe(result))
            self._gen_log(task_id, result, f"题库已挂出占位题集：{placeholder['title']}")

        total_tokens = result.get("tokens") if isinstance(result.get("tokens"), dict) else {"prompt": 0, "completion": 0}
        set_count = task["set_count"]
        # 同一条任务原地重试时，上一轮已成功导入的套不再重做，只补第一个未完成的套往后的部分。
        sets_result = [s for s in (result.get("sets") or []) if s.get("imported")]
        start_index = len(sets_result)
        todo = max(0, set_count - start_index)
        task_deadline = time.monotonic() + TASK_TOTAL_TIMEOUT * max(1, todo)
        if todo == 0:
            self._gen_log(task_id, result, "该任务的题集已全部导入，无需再生成")
            self._gen_update(task_id, status="completed", finished_at=now_ts(), result=json_dumps_safe(result))
            return
        # Keep lifetime attempt rows as history; live batch counters are per-set attempt,
        # so failed rows from legacy retries cannot exhaust this attempt's fresh allowance.
        all_batches = list(result.get("batches") or [])
        # 多套也全串行（默认 SET_CONCURRENCY=1）：并行多套会把模型并发打满触发限流，整批失败
        with with_db() as conn:
            numbers = _next_set_numbers(conn, subject_name, topic_name, todo)
        for offset in range(todo):
            set_index = start_index + offset
            # 取消检查：两套之间也响应
            if self._gen_cancel_requested(task_id):
                self._gen_remove_placeholder(placeholder)
                self._gen_finalize_cancel(task_id, result)
                return
            title = f"{_subject_category(subject_name)}·{topic_name}·第{numbers[offset]}套"
            self._gen_log(task_id, result, f"第 {set_index + 1}/{set_count} 套「{title}」开始")
            checkpoint = result.get("resume") or {}
            set_items = list(checkpoint.get("items", [])) if checkpoint.get("set_index") == set_index else []
            # Legacy attempt(s) may have consumed the stored batch slots without saving
            # candidate bodies. They are irrecoverable; start a fresh 20-batch allowance
            # while keeping old rows as audit history, or retry would fail immediately.
            set_batches = [b for b in all_batches if b.get("set_index") == set_index]
            task_stems = [item.get("stem", "") for item in set_items if item.get("stem")]
            last_dup_signal = checkpoint.get("last_dup_signal", "")
            batch_no = 0
            batch_history_offset = len(set_batches)
            failed_batches = 0
            concept_dropped = int(checkpoint.get("concept_dropped", 0)) if set_items else 0  # 数学卷：被配额剔除的纯概念题累计
            if checkpoint.get("review_pending") and set_items:
                set_items, review_stats = self._gen_fact_review_items(
                    provider, set_items, task_id, result, task_deadline, math_mode=math_mode)
                result["fact_review"] = review_stats
                result["resume"] = {"set_index": set_index, "items": set_items,
                                    "concept_dropped": concept_dropped,
                                    "review_pending": False, "review_done": True}
                self._gen_update(task_id, result=json_dumps_safe(result))
                # 复核可能剔除大量候选；不要在这里把任务判死。
                # 回到补题循环继续收集新候选，补足后再对新增候选统一复核。
                # 旧逻辑在此直接失败，导致「复核后 15/20」的任务无法继续，
                # 也使原地重试保存的候选池失去意义。
            # 复核启用时候选池多收 2 题备份：剔除后仍够 20 才能导入
            pool_target = gen.PLAN_COUNT + (FACT_REVIEW_SPARE if FACT_REVIEW_ENABLED else 0)
            while len(set_items) < pool_target and batch_no < MAX_BATCHES_PER_SET:
                if self._gen_cancel_requested(task_id):
                    self._gen_remove_placeholder(placeholder)
                    self._gen_finalize_cancel(task_id, result)
                    return
                if time.monotonic() > task_deadline:
                    error = f"任务总时长超过 {TASK_TOTAL_TIMEOUT * set_count // 60} 分钟，强制终止"
                    self._gen_remove_placeholder(placeholder)
                    self._gen_log(task_id, result, error, "error")
                    self._gen_update(task_id, status="failed", error=error, finished_at=now_ts(), result=json_dumps_safe(result))
                    return
                short = max(0, pool_target - len(set_items))
                with with_db() as conn:
                    bank_stems = [r[0] for r in conn.execute(
                        "SELECT stem FROM questions WHERE topic_id=? AND deleted_at IS NULL AND stem IS NOT NULL",
                        (task["topic_id"],)).fetchall()]
                # 串行批：一次只发一个 LLM 调用，从根上避开模型限流
                hints = self._gen_batch_hints(batch_no, short)
                try:
                    items, meta = self._gen_generate_batch(
                        provider, subject_name, topic_name, task["context"],
                        bank_stems, task_stems, hints, task_id, result, task_deadline,
                        weak_block=weak_block, difficulty=task.get("difficulty", "medium"))
                except Exception as exc:
                    # 单批失败只算这一批的损失：换角度再补一批，够数就走。
                    # 以前这里直接把整套乃至整个任务判死，前面几批已到手的好题一起作废。
                    batch_no += 1
                    failed_batches += 1
                    failed_meta = {"batch": batch_history_offset + batch_no, "attempt_batch": batch_no, "set_index": set_index, "requested": len(hints),
                                   "generated": 0, "kept": 0, "gate_dropped": 0, "dup_dropped": 0,
                                   "tokens": {"prompt": 0, "completion": 0}, "failed": True}
                    set_batches.append(failed_meta)
                    all_batches.append(failed_meta)
                    result["batches"] = all_batches
                    result["resume"] = {"set_index": set_index, "items": set_items,
                                        "concept_dropped": concept_dropped,
                                        "last_dup_signal": last_dup_signal}
                    self._gen_log(task_id, result,
                                  f"批 {batch_no} 失败：{exc}（已收 {len(set_items)} 题，换角度补批继续）", "warn")
                    self._gen_update(task_id, result=json_dumps_safe(result))
                    continue
                batch_no += 1
                meta.update({"set_index": set_index, "attempt_batch": batch_no,
                             "batch": batch_history_offset + batch_no})
                if meta.get("items"):
                    last_dup_signal = meta["items"][-1].get("stem", last_dup_signal)[:120]
                set_batches.append(meta)
                all_batches.append(meta)
                result["batches"] = all_batches
                result["resume"] = {"set_index": set_index, "items": set_items + items,
                                    "concept_dropped": concept_dropped}
                self._gen_log(task_id, result,
                              f"批 {meta['batch']}：生成 {meta['generated']}，过闸门+查重 {meta['kept']}，耗时 {meta['duration_ms'] // 1000}s")
                total_tokens["prompt"] += meta["tokens"]["prompt"]
                total_tokens["completion"] += meta["tokens"]["completion"]
                set_items.extend(items)
                task_stems.extend(item["stem"] for item in items)
                # 数学卷按配额剔除超额概念题（每套最多 MATH_CONCEPT_MAX 道）：从候选池拿掉后
                # while 条件不满足，会自动换角度补批直到计算题填满——缺口由流水线补，不靠模型自觉。
                if math_mode:
                    kept_pool, over_concept = gen.cap_math_concepts(set_items)
                    if over_concept:
                        set_items = kept_pool
                        concept_dropped += len(over_concept)
                        for d in over_concept:
                            self._gen_log(task_id, result,
                                          f"概念超额剔除「{d['stem'][:18]}…」（纯概念题每套上限 "
                                          f"{gen.MATH_CONCEPT_MAX} 道，改为出计算题）", "warn")
                result["tokens"] = total_tokens
                result["resume"] = {"set_index": set_index, "items": set_items,
                                    "concept_dropped": concept_dropped,
                                    "last_dup_signal": last_dup_signal,
                                    "review_pending": False, "review_done": False}
                self._gen_update(task_id, result=json_dumps_safe(result))
            if len(set_items) < gen.PLAN_COUNT:
                error = f"{MAX_BATCHES_PER_SET} 批后仍只有 {len(set_items)} 题可用（考点库存题已饱和）"
                if math_mode and concept_dropped:
                    # 数学卷补满 20 题失败时，最常见的原因不是库存饱和，而是模型连着出概念题被配额剔除：
                    # 报同一个原因会把人引向错误的修法（去加题，而不是改提示词/换模型）。
                    error = (f"{MAX_BATCHES_PER_SET} 批后仍只有 {len(set_items)} 题可用："
                             f"计算题不足（候选里 {concept_dropped} 道纯概念题被配额剔除）")
                self._gen_remove_placeholder(placeholder)
                self._gen_log(task_id, result, error, "error")
                self._gen_update(task_id, status="failed", error=error, finished_at=now_ts(), result=json_dumps_safe(result))
                return
            # S3 配平前先做独立事实复核：剔除后按顺序截到 20 题；不够 20 判失败，不拿疑题凑数
            if FACT_REVIEW_ENABLED and not (checkpoint.get("review_done") and checkpoint.get("set_index") == set_index):
                result["resume"] = {"set_index": set_index, "items": set_items,
                                    "concept_dropped": concept_dropped,
                                    "last_dup_signal": last_dup_signal,
                                    "review_pending": True, "review_done": False}
                self._gen_update(task_id, result=json_dumps_safe(result))
                set_items, review_stats = self._gen_fact_review_items(
                    provider, set_items, task_id, result, task_deadline, math_mode=math_mode)
                result["fact_review"] = review_stats
                result["resume"] = {"set_index": set_index, "items": set_items,
                                    "concept_dropped": concept_dropped,
                                    "last_dup_signal": last_dup_signal,
                                    "review_pending": False, "review_done": True}
                self._gen_update(task_id, result=json_dumps_safe(result))
                if review_stats.get("skipped"):
                    self._gen_log(task_id, result, "事实复核未执行（关闭或整批失败），候选题全部保留", "warn")
                else:
                    kinds = review_stats.get("by_kind") or {}
                    detail = "/".join(f"{k}{v}" for k, v in sorted(kinds.items())
                                      if k not in ("pass",)) or "全部通过"
                    self._gen_log(
                        task_id, result,
                        f"事实复核：{review_stats.get('chunks', 0)} 条会话查 {review_stats['checked']} 题，"
                        f"剔除 {review_stats['dropped']}，存疑保留 {review_stats['unsure']}，"
                        f"复核异常 {review_stats['errors']}；分类：{detail}")
                # 复核剔除后不足 20 题时继续走下方补题循环，不能提前终止任务。
            # 复核后若候选不足 20，继续生成并逐批复核；不能把“复核剔除”误当成终止条件。
            # 新增候选也必须经过同一独立复核，只有确认通过/存疑保留的题才能进入配平。
            while len(set_items) < gen.PLAN_COUNT and batch_no < MAX_BATCHES_PER_SET:
                if self._gen_cancel_requested(task_id):
                    self._gen_remove_placeholder(placeholder)
                    self._gen_finalize_cancel(task_id, result)
                    return
                if time.monotonic() > task_deadline:
                    break
                short = gen.PLAN_COUNT - len(set_items)
                with with_db() as conn:
                    bank_stems = [r[0] for r in conn.execute(
                        "SELECT stem FROM questions WHERE topic_id=? AND deleted_at IS NULL AND stem IS NOT NULL",
                        (task["topic_id"],)).fetchall()]
                hints = self._gen_batch_hints(batch_no, short)
                try:
                    fresh, meta = self._gen_generate_batch(
                        provider, subject_name, topic_name, task["context"],
                        bank_stems, task_stems, hints, task_id, result, task_deadline,
                        weak_block=weak_block, difficulty=task.get("difficulty", "medium"))
                except Exception as exc:
                    batch_no += 1
                    failed_batches += 1
                    failed_meta = {"batch": batch_history_offset + batch_no, "attempt_batch": batch_no,
                                    "set_index": set_index, "requested": len(hints), "generated": 0,
                                    "kept": 0, "gate_dropped": 0, "dup_dropped": 0,
                                    "tokens": {"prompt": 0, "completion": 0}, "failed": True}
                    set_batches.append(failed_meta)
                    all_batches.append(failed_meta)
                    result["batches"] = all_batches
                    self._gen_log(task_id, result, f"补题批 {batch_no} 失败：{exc}（复核后已收 {len(set_items)} 题，继续换角度）", "warn")
                    self._gen_update(task_id, result=json_dumps_safe(result))
                    continue
                batch_no += 1
                meta.update({"set_index": set_index, "attempt_batch": batch_no,
                             "batch": batch_history_offset + batch_no})
                set_batches.append(meta)
                all_batches.append(meta)
                result["batches"] = all_batches
                task_stems.extend(item["stem"] for item in fresh)
                total_tokens["prompt"] += meta["tokens"]["prompt"]
                total_tokens["completion"] += meta["tokens"]["completion"]
                reviewed, review_stats = self._gen_fact_review_items(
                    provider, fresh, task_id, result, task_deadline, math_mode=math_mode)
                set_items.extend(reviewed)
                prior = result.get("fact_review") if isinstance(result.get("fact_review"), dict) else {}
                for key in ("checked", "dropped", "unsure", "errors", "chunks"):
                    prior[key] = int(prior.get(key, 0)) + int(review_stats.get(key, 0))
                prior["by_kind"] = dict(prior.get("by_kind") or {})
                for key, value in (review_stats.get("by_kind") or {}).items():
                    prior["by_kind"][key] = prior["by_kind"].get(key, 0) + value
                prior["items"] = list(prior.get("items") or []) + list(review_stats.get("items") or [])
                result["fact_review"] = prior
                result["tokens"] = total_tokens
                result["resume"] = {"set_index": set_index, "items": set_items,
                                     "concept_dropped": concept_dropped,
                                     "review_pending": False, "review_done": True}
                self._gen_log(task_id, result,
                              f"补题批 {meta['batch']}：生成 {meta['generated']}，复核后保留 {len(reviewed)}，累计 {len(set_items)} 题")
                self._gen_update(task_id, result=json_dumps_safe(result))
            if len(set_items) < gen.PLAN_COUNT:
                error = (f"复核后仍只有 {len(set_items)} 题（不足 {gen.PLAN_COUNT}），"
                         f"已用 {batch_no}/{MAX_BATCHES_PER_SET} 批，候选池未能补足")
                self._gen_remove_placeholder(placeholder)
                self._gen_log(task_id, result, error, "error")
                self._gen_update(task_id, status="failed", error=error,
                                 finished_at=now_ts(), result=json_dumps_safe(result))
                return
            set_items = set_items[:gen.PLAN_COUNT]

            # S3 配平：权重 12/6/2 + 答案 A–D×5（选项内容互换，语义不变）
            gen.repair_weights(set_items)
            moved = gen.balance_letters(set_items, seed=f"{task_id}:{set_index}")
            self._gen_log(task_id, result, f"配平完成：{len(moved)} 题正确项换位，权重 12/6/2，答案 A–D×5")
            if math_mode:
                concepts = sum(1 for it in set_items if gen.is_math_concept(it["stem"]))
                self._gen_log(task_id, result,
                              f"数学计算占比：本套 {len(set_items) - concepts} 题需算出结果、{concepts} 题为概念题"
                              f"（配额上限 {gen.MATH_CONCEPT_MAX}），候选阶段另剔除纯概念题 {concept_dropped} 道")
                result["math_ratio"] = {"computed": len(set_items) - concepts,
                                        "concept": concepts,
                                        "concept_dropped_in_pool": concept_dropped}

            # S5 校验 + 导入（dry_run 只校验不写）
            payload = gen.build_payload(task["subject_id"], task["topic_id"], title, set_items)
            if task["dry_run"]:
                with with_db() as conn:
                    errors, warnings, summary = self._validate_question_set(conn, payload)
                imported = not errors
                set_id = None
                self._gen_log(task_id, result,
                              f"dry_run 校验{'通过' if imported else '未通过'}：{len(payload['questions'])} 题，warnings={len(warnings)}",
                              "info" if imported else "warn")
                if not imported:
                    self._gen_update(task_id, status="failed", error="dry_run 校验未通过",
                                     finished_at=now_ts(), result=json_dumps_safe({**result, "validate_errors": errors}))
                    return
            else:
                outcome = self._import_question_set_core(payload)
                # _import_question_set_core 成功返回 ok() 纯 dict，失败返回 (code, payload) 元组
                if isinstance(outcome, tuple):
                    _code, response = outcome
                else:
                    response = outcome
                imported = bool(response.get("ok")) and bool(response.get("verified"))
                set_id = response.get("set_id")
                warnings = response.get("warnings", [])
                if not imported:
                    error = response.get("error") or response.get("message") or "导入失败"
                    self._gen_remove_placeholder(placeholder)
                    self._gen_log(task_id, result, f"导入失败：{error}", "error")
                    self._gen_update(task_id, status="failed", error=str(error)[:500],
                                     finished_at=now_ts(), result=json_dumps_safe(result))
                    return
                self._gen_log(task_id, result, f"导入成功：set_id={set_id}，{len(payload['questions'])} 题，verified=true")
            sets_result.append({
                "title": title, "set_id": set_id, "imported": imported,
                "question_count": len(payload["questions"]), "warnings": warnings,
                "dry_run": bool(task["dry_run"]),
            })
            result["sets"] = sets_result
            result["batches"] = all_batches  # 每批已实时落台账，这里只是套末再确认一次
            result["tokens"] = total_tokens
            self._gen_update(task_id, result=json_dumps_safe(result))

        self._gen_log(task_id, result,
                      f"全部完成：{len(sets_result)} 套，token 用量 prompt={total_tokens['prompt']} completion={total_tokens['completion']}")
        self._gen_remove_placeholder(placeholder)
        self._gen_update(task_id, status="completed", finished_at=now_ts(), result=json_dumps_safe(result))

    def _gen_cancel_requested(self, task_id):
        with with_db() as conn:
            row = conn.execute("SELECT status FROM generation_tasks WHERE id=?", (task_id,)).fetchone()
        return bool(row) and row[0] == "cancel_requested"

    def _gen_finalize_cancel(self, task_id, result):
        self._gen_log(task_id, result, "已取消", "warn")
        self._gen_update(task_id, status="cancelled", error="用户取消", finished_at=now_ts(), result=json_dumps_safe(result))

    # ---------- 占位题集（生成期间题库可见、不可练习） ----------

    def _gen_import_placeholder(self, subject_id, topic_id, topic_name, title):
        """挂一套占位题集（status='generating'）：生成期间在题库可见、不可进入。
        同考点重复出题覆盖同一占位集；任务终结时由 _gen_remove_placeholder 移除。"""
        questions = []
        for i in range(gen.PLAN_COUNT):
            questions.append({
                "stem": f"【AI 出题中】考点「{topic_name}」的新题集正在生成，这是第 {i + 1} 题占位，校验完成后自动替换。",
                "options": ["占位甲", "占位乙", "占位丙", "占位丁"],
                "correct_index": i % 4,
                "explanation": "占位题：该题集正在由 AI 生成，完成校验后本题会被真实题目替换。",
                "error_tags": [],
                "weight": 1 if i < 12 else (2 if i < 18 else 3),
            })
        payload = gen.build_payload(subject_id, topic_id, title, questions)
        # 占位集的 set_id 与导入核心用同一稳定 ID 公式，重复出题自然覆盖
        payload["allow_overwrite"] = True
        outcome = self._import_question_set_core(payload)
        response = outcome[1] if isinstance(outcome, tuple) else outcome
        set_id = response.get("set_id")
        if not response.get("ok"):
            return None
        question_ids = [
            self._stable_id("question", f"{title}:{index}:{item['stem']}")
            for index, item in enumerate(payload["questions"], 1)
        ]
        with with_db() as conn:
            conn.execute("UPDATE question_sets SET status='generating', updated_at=? WHERE id=?", (now_ts(), set_id))
            conn.commit()
        return {"set_id": set_id, "title": title, "question_ids": question_ids}

    def _gen_remove_placeholder(self, placeholder):
        """任务终结后移除占位题集；幂等，可安全重复调用。"""
        if not isinstance(placeholder, dict) or not placeholder.get("set_id"):
            return
        set_id = placeholder["set_id"]
        with with_db() as conn:
            conn.execute("DELETE FROM question_set_items WHERE question_set_id=?", (set_id,))
            for qid in placeholder.get("question_ids") or []:
                conn.execute("DELETE FROM question_options WHERE question_id=?", (qid,))
                conn.execute("DELETE FROM question_assets WHERE question_id=?", (qid,))
                conn.execute("DELETE FROM questions WHERE id=? AND stem LIKE '【AI 出题中】%'", (qid,))
            conn.execute("DELETE FROM question_sets WHERE id=? AND status='generating'", (set_id,))
            conn.commit()

    def _gen_recover_stale(self):
        """重启恢复：本进程没有对应线程、且超过 3 分钟无进展写入的 pending/running 任务判为失败并撤占位。

        计时基准必须是 updated_at（每批都会刷新）而不是 created_at：
        原地重试会把老任务退回 pending，按创建时间它一出生就"超时"，刚排队的重试会被误杀。
        活着的任务由 _GEN_LIVE 兜住，慢调用期间不依赖时间判据。
        """
        with self._GEN_LIVE_LOCK:
            live = set(self._GEN_LIVE)
        with with_db() as conn:
            rows = conn.execute(
                "SELECT id, result, updated_at, created_at, status FROM generation_tasks WHERE status IN ('pending','running','cancel_requested')").fetchall()
        now = time.time()
        for tid, result_json, updated_at, created_at, status in rows:
            if tid in live:
                continue
            # A task created/retried after this process started belongs to an active
            # worker on this instance (thread registration has a tiny start-up window).
            # Never stale-collect that window; only recover work predating this process.
            try:
                created_at_epoch = calendar.timegm(time.strptime((created_at or "")[:19], "%Y-%m-%dT%H:%M:%S"))
            except ValueError:
                created_at_epoch = 0
            if created_at_epoch >= _GEN_PROCESS_STARTED_AT:
                continue
            try:
                age = now - calendar.timegm(time.strptime((updated_at or created_at or "")[:19], "%Y-%m-%dT%H:%M:%S"))
            except ValueError:
                age = 10**9
            if age < 180:
                continue
            result = json_loads(result_json) or {}
            checkpoint = result.get("resume") or {}
            if not checkpoint.get("items"):
                accepted = [item for batch in result.get("batches", [])
                            if batch.get("set_index") == len([s for s in (result.get("sets") or []) if s.get("imported")])
                            for item in (batch.get("items") or [])]
                if accepted:
                    checkpoint = {"set_index": len([s for s in (result.get("sets") or []) if s.get("imported")]),
                                  "items": accepted}
                    result["resume"] = checkpoint
            self._gen_log(tid, result, f"{int(age // 60)} 分钟无进展且本进程无对应线程（多为服务重启），自动判为失败", "error")
            self._gen_remove_placeholder((result or {}).get("placeholder"))
            self._gen_update(tid, status="failed", error="任务中断（服务重启）", finished_at=now_ts(), result=json_dumps_safe(result))

    # ---------- HTTP 端点 ----------

    def _ai_generation_start(self):
        body = self._body()
        subject_id = body.get("subject_id")
        topic_id = body.get("topic_id")
        if not isinstance(subject_id, str) or not isinstance(topic_id, str) or not subject_id or not topic_id:
            return fail(400, "subject_id 与 topic_id 必填", error_code="GENERATION_PARAM_MISSING")
        try:
            set_count = int(body.get("set_count", 1))
        except (TypeError, ValueError):
            return fail(400, "set_count 必须是整数", error_code="GENERATION_PARAM_INVALID")
        set_count = max(1, min(set_count, 5))
        context = str(body.get("context") or "").strip()[:500]
        difficulty = str(body.get("difficulty") or "medium").strip().lower()
        if difficulty not in DIFFICULTY_HINTS:
            return fail(400, "difficulty 必须是 low、medium 或 high", error_code="GENERATION_PARAM_INVALID")
        dry_run = body.get("dry_run") is True
        allow_overwrite = body.get("allow_overwrite") is True

        with with_db() as conn:
            topic = conn.execute(
                "SELECT t.name, s.name FROM topics t JOIN subjects s ON s.id=t.subject_id WHERE t.id=? AND t.subject_id=?",
                (topic_id, subject_id)).fetchone()
            if not topic:
                return fail(404, "考点不存在或不属于该科目", error_code="TOPIC_NOT_FOUND")
            running = conn.execute(
                "SELECT id FROM generation_tasks WHERE topic_id=? AND status IN ('pending','running','cancel_requested')",
                (topic_id,)).fetchone()
            if running:
                return fail(409, "该考点已有出题任务在进行中", error_code="GENERATION_IN_PROGRESS", detail={"task_id": running[0]})
            task_id = new_id("gen")
            stamp = now_ts()
            # title_prefix 是历史数据库列，保留空值兼容旧 schema；不再读取或暴露。
            conn.execute(
                "INSERT INTO generation_tasks(id,subject_id,topic_id,title_prefix,context,set_count,difficulty,allow_overwrite,dry_run,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?, 'pending', ?, ?)",
                (task_id, subject_id, topic_id, "", context, set_count, difficulty,
                 1 if allow_overwrite else 0, 1 if dry_run else 0, stamp, stamp))
            conn.commit()
        task = self._gen_get_task(task_id)
        threading.Thread(target=self._gen_worker, args=(task_id,), name=f"gen-{task_id}", daemon=True).start()
        return ok({"operation": "generation_start", "task": task})

    def _ai_generation_tasks(self):
        self._gen_recover_stale()
        with with_db() as conn:
            rows = conn.execute("SELECT * FROM generation_tasks ORDER BY created_at DESC, id DESC LIMIT 20").fetchall()
        return ok({"operation": "generation_tasks", "tasks": [self._gen_task_dict(row) for row in rows]})

    def _ai_generation_status(self, task_id):
        self._gen_recover_stale()
        task = self._gen_get_task(task_id)
        if not task:
            return fail(404, "出题任务不存在", error_code="GENERATION_TASK_NOT_FOUND")
        result = task["result"]
        batches = result.get("batches") or []
        expected_batches = task["set_count"] * MAX_BATCHES_PER_SET
        progress = 100 if task["status"] in ("completed", "failed", "cancelled") else min(99, round(len(batches) / expected_batches * 100))
        return ok({"operation": "generation_status", "progress": progress, "task": task})

    def _ai_generation_retry(self, task_id):
        """失败/已取消的任务原地重跑：同一条记录退回第一个流程重新排队，不新开一条台账。

        已经成功导入的套数保留在 result.sets 里，未完成套的合格候选和批次保留并从上次进度继续。历史日志保留并在末尾追加一条续跑说明。
        """
        with with_db() as conn:
            row = conn.execute("SELECT * FROM generation_tasks WHERE id=?", (task_id,)).fetchone()
            if not row:
                return fail(404, "出题任务不存在", error_code="GENERATION_TASK_NOT_FOUND")
            if row["status"] not in ("failed", "cancelled"):
                return fail(409, "只有失败或已取消任务可以重试", error_code="GENERATION_NOT_RETRYABLE")
            done = json_loads(row["result"], {}) or {}
            completed_sets = [s for s in (done.get("sets") or []) if s.get("imported")]
            remaining = max(0, int(row["set_count"]) - len(completed_sets))
            if remaining == 0:
                return fail(409, "该任务的题集已全部导入，无需重试", error_code="GENERATION_ALREADY_COMPLETE")
            running = conn.execute(
                "SELECT id FROM generation_tasks WHERE topic_id=? AND status IN ('pending','running','cancel_requested')",
                (row["topic_id"],)).fetchone()
            if running:
                return fail(409, "该考点已有出题任务在进行中", error_code="GENERATION_IN_PROGRESS", detail={"task_id": running[0]})
            stamp = now_ts()
            logs = (done.get("logs") or [])[-(LOG_LIMIT - 2):]
            resume = done.get("resume") or {}
            logs.append({"ts": stamp, "level": "info",
                         "message": f"重试：保留 {len(resume.get('items') or [])} 道已生成候选题与批次，继续第 {len(completed_sets) + 1} 套"})
            fresh = {"logs": logs, "sets": completed_sets,
                     "batches": list(done.get("batches") or []),
                     "resume": done.get("resume") or {},
                     "tokens": done.get("tokens") or {"prompt": 0, "completion": 0},
                     "model": done.get("model") or {},
                     "retry": {"count": int((done.get("retry") or {}).get("count") or 0) + 1}}
            conn.execute("UPDATE generation_tasks SET status='pending', error=NULL, finished_at=NULL, result=?, updated_at=? WHERE id=?",
                         (json_dumps_safe(fresh), stamp, task_id))
            conn.commit()
        threading.Thread(target=self._gen_worker, args=(task_id,), name=f"gen-{task_id}", daemon=True).start()
        return ok({"operation": "generation_retry", "task_id": task_id,
                   "remaining_set_count": remaining, "task": self._gen_get_task(task_id)})

    def _ai_generation_delete(self, task_id):
        with with_db() as conn:
            row = conn.execute("SELECT status FROM generation_tasks WHERE id=?", (task_id,)).fetchone()
            if not row:
                return fail(404, "出题任务不存在", error_code="GENERATION_TASK_NOT_FOUND")
            if row[0] not in ("failed", "cancelled"):
                return fail(409, "只有失败或已取消任务可以删除", error_code="GENERATION_NOT_DELETABLE")
            conn.execute("DELETE FROM generation_tasks WHERE id=?", (task_id,))
            conn.commit()
        return ok({"operation": "generation_delete", "task_id": task_id})

    def _ai_generation_cancel(self, task_id):
        with with_db() as conn:
            row = conn.execute("SELECT status FROM generation_tasks WHERE id=?", (task_id,)).fetchone()
            if not row:
                return fail(404, "出题任务不存在", error_code="GENERATION_TASK_NOT_FOUND")
            if row[0] not in ("pending", "running"):
                return fail(409, f"任务当前状态 {row[0]}，无法取消", error_code="GENERATION_NOT_CANCELLABLE")
            conn.execute("UPDATE generation_tasks SET status='cancel_requested', updated_at=? WHERE id=?", (now_ts(), task_id))
            conn.commit()
        return ok({"operation": "generation_cancel", "task_id": task_id, "status": "cancel_requested"})


def json_dumps_safe(value):
    """result 字段入库前的 JSON 序列化；不可序列化时降级，不炸任务线程。"""
    import json as _json
    try:
        return _json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return _json.dumps({"_unserializable": str(value)[:500]}, ensure_ascii=False)
