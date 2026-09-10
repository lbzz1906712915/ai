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

MAX_BATCH_ATTEMPTS = 2       # 单批 LLM 重试上限（产量靠后续批次换角度补，不靠单批死磕）
MAX_BATCHES_PER_SET = 20     # 单套批次数上限：事实复核会剔除算错题，必须给候选池留出补题空间
LOG_LIMIT = 120              # 任务日志条数上限
LLM_CALL_WATCHDOG = 460      # 单批 LLM 调用墙钟上限（秒）：套接字超时会被代理的零星字节不断重置，必须用墙钟兜底
WAVE_MEMBER_BUDGET = 270     # 单批全部重试共享的预算（秒），超了放弃本批
TASK_TOTAL_TIMEOUT = 20 * 60 # 每套 20 分钟预算；数学题查重和事实复核需要补题空间
# 多套出题全程串行：套间串行、套内批也串行。多套/多批同时打满模型并发会被限流，
# 曾经导致整批任务失败；产量靠批间换角度补，不靠并发。

# S4.5 独立事实复核：每套题一条全新会话，只看题干与选项，与出题上下文完全隔离。
# 设 PRACTICE_FACT_REVIEW=0 可整体关闭（复核调用异常/超时时题目保留，不阻断出题）。
FACT_REVIEW_ENABLED = os.environ.get("PRACTICE_FACT_REVIEW", "1") != "0"
FACT_REVIEW_SPARE = 4        # 候选池备份；事实复核剔除后由后续批次继续补题
FACT_REVIEW_TIMEOUT = 120    # 单套复核会话墙钟（秒）
FACT_REVIEW_SYSTEM_PROMPT = (
    "你是独立审题的事实核查员。你只能依据自己确有把握的公知事实判断，"
    "看不到任何出题背景，也没有参考资料可查。题目之间互不佐证，逐题独立判断。"
    "只输出一个 JSON 数组，不输出任何其他文字。"
)
FACT_REVIEW_PROMPT_TEMPLATE = """下面 {count} 道单选题。逐题独立完成两步：先核实题干前提里的事件、时间、主体是否属实，再从该题 A–D 中选出事实层面唯一正确的选项；题干前提违背事实，或四个选项没有一个正确时该题选 none。题目之间不得互为佐证。没有把握的判断一律 confident=false，宁可存疑不可硬判。

{listing}

只输出一个 JSON 数组，按题号顺序，每个对象：{{"no":题号,"choice":"A|B|C|D|none","confident":true|false,"reason":"一句话不超过40字"}}"""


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
    "题目围绕给定考点的高频命题点，难度贴合分值，干扰项似是而非但正确项唯一。"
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
- weight_hint：难度提示 1（基础记忆）/2（理解应用）/3（综合易错）
- point：本题主考的考点短语

【命题依据（军队文职蒸馏资料，考点细节、提法、数字以这里为准，资料没有的按通行教材写）】
{knowledge}

【出题技巧（生成时逐条自查）】
{technique}
{weak_block}
【已有题目开头】（新题不得与它们相似，也不得重复它们已考查的提法或角度：下面出现过的会议、提法、数字、人物一律不要再出，改从本考点的其他侧面命题）：
{existing}

【本批难度提示】按顺序对应每题的 weight_hint：{hints}"""


class AIGenerationMixin:
    """AI 出题任务：启动（后台线程）、状态轮询、取消。"""

    # 任务在跑的注册表（类级：与实例无关，worker/recover 都看它）
    _GEN_LIVE = set()
    _GEN_LIVE_LOCK = threading.Lock()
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
            return fail("VALIDATION_ERROR", "provider 和 model 必填")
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
            "context": row["context"], "set_count": row["set_count"],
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

    def _gen_save_result(self, task_id, result):
        self._gen_update(task_id, result=json_dumps_safe(result))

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

    def _gen_call_llm(self, provider, subject_name, topic_name, context, existing_lines, hints, task_id, result, weak_block=""):
        """调一次 LLM 生成一批；返回 (normalized 题目列表, usage)。"""
        blocks = wenzhi.build_blocks(subject_name, topic_name)
        knowledge_block = f"\n【命题依据预览】{blocks['knowledge'][:160]}\n" if blocks["knowledge"] else ""
        prompt = USER_PROMPT_TEMPLATE.format(
            subject_name=subject_name, topic_name=topic_name,
            context=context or "无", count=len(hints),
            knowledge_block=knowledge_block,
            weak_block=weak_block + "\n" if weak_block else "",
            knowledge=blocks["knowledge"] or "（本考点没有命中蒸馏资料，按通行教材与大纲出题）",
            technique=blocks["technique"] or "（无附加技巧）",
            existing=existing_lines or "-（该考点暂无已有题目）",
            hints="、".join(str(h) for h in hints),
        )
        response = llm.chat(provider, [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ], max_tokens=16384, temperature=0.85, timeout=420, thinking="disabled")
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

    def _gen_generate_batch(self, provider, subject_name, topic_name, context, bank_stems, task_stems, hints, task_id, result, deadline=None, weak_block=""):
        """带重试的一批生成；返回 (items, batch_meta)。items 已过闸门、去重。
        deadline：任务总墙钟（time.monotonic 基准），成员预算据此收敛。"""
        import time as _time

        attempt = 0
        last_error = None
        started = _time.monotonic()
        while attempt < MAX_BATCH_ATTEMPTS:
            attempt += 1
            # 成员级预算：本批所有重试共享 240s，超了直接放弃，保住整波时限
            spent = _time.monotonic() - started
            if spent >= WAVE_MEMBER_BUDGET:
                raise RuntimeError(f"本批成员预算 {WAVE_MEMBER_BUDGET}s 用尽，放弃重试")
            existing_lines = gen.prompt_context(bank_stems + task_stems)
            box: dict = {}
            def _call():
                try:
                    box["res"] = self._gen_call_llm(
                        provider, subject_name, topic_name, context, existing_lines, hints, task_id, result,
                        weak_block=weak_block)
                except (llm.LLMError, ValueError) as exc:
                    box["err"] = exc
                except Exception as exc:  # 防御：任何异常都归一为批次失败
                    box["err"] = llm.LLMError(str(exc))
            t = threading.Thread(target=_call, name=f"gen-llm-{task_id}-{attempt}", daemon=True)
            t.start()
            join_cap = max(10, min(LLM_CALL_WATCHDOG, WAVE_MEMBER_BUDGET - (_time.monotonic() - started)))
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
            # 闸门：只判定不改写
            kept, gate_dropped = [], []
            for item in items:
                errors = gen.gate_question(item)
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
            }
            return deduped, meta
        raise RuntimeError(f"同一批重试 {MAX_BATCH_ATTEMPTS} 次仍失败：{last_error}")

    def _gen_fact_review_items(self, provider, items, task_id, result):
        """S4.5 独立事实复核：每套题一条全新会话，逐题重判正误，只剔除"自信且分歧"的题。

        隔离要求：不带出题上下文、命题依据、已有题干，只有题干与四个选项；看不到标注答案。
        复核调用失败/超时/单题解析失败一律保留该题（fail-open），复核不阻断出题。
        """
        stats = {"checked": 0, "dropped": 0, "unsure": 0, "errors": 0}
        if not FACT_REVIEW_ENABLED or not items:
            stats["skipped"] = True
            return items, stats
        listing = "\n".join(
            f"{no}. {item['stem']}\n"
            f"A. {item['options'][0]}\nB. {item['options'][1]}\n"
            f"C. {item['options'][2]}\nD. {item['options'][3]}"
            for no, item in enumerate(items, 1))
        prompt = FACT_REVIEW_PROMPT_TEMPLATE.format(count=len(items), listing=listing)
        verdicts = {}
        try:
            response = llm.chat(
                provider, [
                    {"role": "system", "content": FACT_REVIEW_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ], max_tokens=4096, temperature=0.0, timeout=FACT_REVIEW_TIMEOUT,
                thinking="disabled")
            review_tokens = result.get("review_tokens")
            if not isinstance(review_tokens, dict):
                review_tokens = {"prompt": 0, "completion": 0}
                result["review_tokens"] = review_tokens
            review_tokens["prompt"] += response.get("prompt_tokens") or 0
            review_tokens["completion"] += response.get("completion_tokens") or 0
            verdicts = {v.get("no"): v for v in gen.extract_json_array(response["text"])
                        if isinstance(v, dict) and isinstance(v.get("no"), int)}
        except (llm.LLMError, gen.GateError, ValueError) as exc:
            stats["errors"] += 1
            self._gen_log(task_id, result, f"事实复核整批失败，全部保留：{str(exc)[:80]}", "warn")
            stats["skipped"] = True
            return items, stats
        kept = []
        for no, item in enumerate(items, 1):
            raw = verdicts.get(no)
            if raw is None:
                stats["errors"] += 1
                self._gen_log(task_id, result, f"复核缺第 {no} 题结论，保留", "warn")
                kept.append(item)
                continue
            try:
                review = gen.parse_fact_review(raw)
            except gen.GateError as exc:
                stats["errors"] += 1
                self._gen_log(task_id, result, f"复核第 {no} 题结论非法，保留：{exc}", "warn")
                kept.append(item)
                continue
            verdict, reason = gen.fact_review_verdict(review, item["correct_index"])
            stats["checked"] += 1
            if verdict == "drop":
                stats["dropped"] += 1
                self._gen_log(task_id, result, f"事实复核剔除「{item['stem'][:16]}…」：{reason}", "warn")
                continue
            if verdict == "unsure":
                stats["unsure"] += 1
                self._gen_log(task_id, result, f"复核存疑保留「{item['stem'][:16]}…」：{reason}", "warn")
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
        with self._GEN_LIVE_LOCK:
            self._GEN_LIVE.add(task_id)
        try:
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

        try:
            provider = llm.load_provider()
        except llm.LLMError as exc:
            self._gen_log(task_id, result, f"无法启动：{exc}", "error")
            self._gen_update(task_id, status="failed", error=str(exc), finished_at=now_ts(), result=json_dumps_safe(result))
            return
        self._gen_log(task_id, result, f"模型：{provider['id']} / {provider['model']}")

        with with_db() as conn:
            subject = conn.execute("SELECT name FROM subjects WHERE id=?", (task["subject_id"],)).fetchone()
            topic = conn.execute("SELECT name FROM topics WHERE id=?", (task["topic_id"],)).fetchone()
        if not subject or not topic:
            self._gen_update(task_id, status="failed", error="科目或考点不存在", finished_at=now_ts(), result=json_dumps_safe(result))
            return
        subject_name, topic_name = subject[0], topic[0]
        blocks = wenzhi.build_blocks(subject_name, topic_name)
        if blocks["knowledge"]:
            self._gen_log(task_id, result, f"已注入 wenzhi 蒸馏 {len(blocks['knowledge'])} 字 + 命题技巧 {len(blocks['technique'])} 字")
        else:
            self._gen_log(task_id, result, "wenzhi 蒸馏未命中该考点，按通行教材出题")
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

        total_tokens = {"prompt": 0, "completion": 0}
        set_count = task["set_count"]
        task_deadline = time.monotonic() + TASK_TOTAL_TIMEOUT * set_count
        sets_result = []
        # 多套也全串行（默认 SET_CONCURRENCY=1）：并行多套会把模型并发打满触发限流，整批失败
        with with_db() as conn:
            numbers = _next_set_numbers(conn, subject_name, topic_name, set_count)
        for set_index in range(set_count):
            # 取消检查：两套之间也响应
            if self._gen_cancel_requested(task_id):
                self._gen_remove_placeholder(placeholder)
                self._gen_finalize_cancel(task_id, result)
                return
            title = f"{_subject_category(subject_name)}·{topic_name}·第{numbers[set_index]}套"
            self._gen_log(task_id, result, f"第 {set_index + 1}/{set_count} 套「{title}」开始")
            set_items, set_batches = [], []
            task_stems = []
            batch_no = 0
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
                        weak_block=weak_block)
                except Exception as exc:
                    self._gen_remove_placeholder(placeholder)
                    error = f"批 {batch_no + 1} 失败：{exc}"
                    self._gen_log(task_id, result, error, "error")
                    self._gen_update(task_id, status="failed", error=error[:500], finished_at=now_ts(), result=json_dumps_safe(result))
                    return
                batch_no += 1
                meta.update({"set_index": set_index, "batch": len(set_batches) + 1})
                set_batches.append(meta)
                self._gen_log(task_id, result,
                              f"批 {meta['batch']}：生成 {meta['generated']}，过闸门+查重 {meta['kept']}，耗时 {meta['duration_ms'] // 1000}s")
                total_tokens["prompt"] += meta["tokens"]["prompt"]
                total_tokens["completion"] += meta["tokens"]["completion"]
                set_items.extend(items)
                task_stems.extend(item["stem"] for item in items)
                result["tokens"] = total_tokens
                self._gen_update(task_id, result=json_dumps_safe(result))
            if len(set_items) < gen.PLAN_COUNT:
                error = f"{MAX_BATCHES_PER_SET} 批后仍只有 {len(set_items)} 题可用（考点库存题已饱和）"
                self._gen_remove_placeholder(placeholder)
                self._gen_log(task_id, result, error, "error")
                self._gen_update(task_id, status="failed", error=error, finished_at=now_ts(), result=json_dumps_safe(result))
                return
            # S3 配平前先做独立事实复核：剔除后按顺序截到 20 题；不够 20 判失败，不拿疑题凑数
            if FACT_REVIEW_ENABLED:
                set_items, review_stats = self._gen_fact_review_items(
                    provider, set_items, task_id, result)
                result["fact_review"] = review_stats
                if review_stats.get("skipped"):
                    self._gen_log(task_id, result, "事实复核未执行（关闭或整批失败），候选题全部保留", "warn")
                else:
                    self._gen_log(
                        task_id, result,
                        f"事实复核：查 {review_stats['checked']} 题，剔除 {review_stats['dropped']}，"
                        f"存疑保留 {review_stats['unsure']}，复核异常 {review_stats['errors']}")
                if len(set_items) < gen.PLAN_COUNT:
                    error = (f"事实复核剔除后只剩 {len(set_items)} 题（不足 {gen.PLAN_COUNT}），"
                             "候选池未能补足")
                    self._gen_remove_placeholder(placeholder)
                    self._gen_log(task_id, result, error, "error")
                    self._gen_update(task_id, status="failed", error=error, finished_at=now_ts(), result=json_dumps_safe(result))
                    return
            set_items = set_items[:gen.PLAN_COUNT]

            # S3 配平：权重 12/6/2 + 答案 A–D×5（选项内容互换，语义不变）
            gen.repair_weights(set_items)
            moved = gen.balance_letters(set_items, seed=f"{task_id}:{set_index}")
            self._gen_log(task_id, result, f"配平完成：{len(moved)} 题正确项换位，权重 12/6/2，答案 A–D×5")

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
            result["batches"] = (result.get("batches") or []) + set_batches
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
        """重启恢复：进程里没有对应线程却仍挂着 pending/running 的任务判为失败并撤占位。
        只对创建超过 3 分钟的任务生效，避免误伤刚创建、线程还没登记的任务。"""
        with self._GEN_LIVE_LOCK:
            live = set(self._GEN_LIVE)
        with with_db() as conn:
            rows = conn.execute(
                "SELECT id, result, created_at FROM generation_tasks WHERE status IN ('pending','running')").fetchall()
        now = time.time()
        for tid, result_json, created_at in rows:
            if tid in live:
                continue
            try:
                age = now - calendar.timegm(time.strptime((created_at or "")[:19], "%Y-%m-%dT%H:%M:%S"))
            except ValueError:
                age = 10**9
            if age < 180:
                continue
            result = json_loads(result_json) or {}
            self._gen_log(tid, result, "服务重启后任务中断，自动判为失败", "error")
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
                "INSERT INTO generation_tasks(id,subject_id,topic_id,title_prefix,context,set_count,allow_overwrite,dry_run,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?, 'pending', ?, ?)",
                (task_id, subject_id, topic_id, "", context, set_count,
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
        """保留原失败任务台账，创建只补缺失套数的新任务。"""
        with with_db() as conn:
            row = conn.execute("SELECT * FROM generation_tasks WHERE id=?", (task_id,)).fetchone()
            if not row:
                return fail(404, "出题任务不存在", error_code="GENERATION_TASK_NOT_FOUND")
            if row["status"] not in ("failed", "cancelled"):
                return fail(409, "只有失败或已取消任务可以重试", error_code="GENERATION_NOT_RETRYABLE")
            done = json_loads(row["result"], {}) or {}
            completed_sets = done.get("sets") or []
            remaining = max(0, int(row["set_count"]) - len(completed_sets))
            if remaining == 0:
                return fail(409, "该任务的题集已全部导入，无需重试", error_code="GENERATION_ALREADY_COMPLETE")
            running = conn.execute(
                "SELECT id FROM generation_tasks WHERE topic_id=? AND status IN ('pending','running','cancel_requested')",
                (row["topic_id"],)).fetchone()
            if running:
                return fail(409, "该考点已有出题任务在进行中", error_code="GENERATION_IN_PROGRESS", detail={"task_id": running[0]})
            new_id_value = new_id("gen")
            stamp = now_ts()
            conn.execute(
                "INSERT INTO generation_tasks(id,subject_id,topic_id,title_prefix,context,set_count,allow_overwrite,dry_run,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?, 'pending', ?, ?)",
                (new_id_value, row["subject_id"], row["topic_id"], "", row["context"], remaining,
                 row["allow_overwrite"], row["dry_run"], stamp, stamp))
            conn.commit()
        threading.Thread(target=self._gen_worker, args=(new_id_value,), name=f"gen-{new_id_value}", daemon=True).start()
        return ok({"operation": "generation_retry", "source_task_id": task_id, "task_id": new_id_value,
                   "remaining_set_count": remaining})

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
