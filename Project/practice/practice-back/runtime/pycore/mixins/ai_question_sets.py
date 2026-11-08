"""Atomic AI question-set import: validate first, then write on success."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path

from ..util import fail, json_encode, json_loads, new_id, now_ts, ok, ratio, with_db
from .. import config

# 导入前快照只保留最近 5 份：它是回滚保险，不是归档。堆在临时目录里没人读，
# 只会把磁盘吃满（2026-09-14 审计时在旧临时根里堆了 43 份 / 1.3GB）。
IMPORT_BACKUP_KEEP = 5


def is_import_snapshot(name, db_name):
    """只认 <db>.YYYYMMDDTHHMMSSZ.bak 这种导入快照，别的 .bak 一律不碰。"""
    if not name.startswith(db_name + ".") or not name.endswith(".bak"):
        return False
    stamp = name[len(db_name) + 1:-len(".bak")]
    return (len(stamp) == 16 and stamp[8] == "T" and stamp.endswith("Z")
            and stamp[:8].isdigit() and stamp[9:15].isdigit())


def prune_import_backups(backup_dir, db_name, keep=IMPORT_BACKUP_KEEP):
    """删除超出 keep 份的导入快照，返回留下的快照名。"""
    def mtime(path):
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    snapshots = sorted((p for p in Path(backup_dir).iterdir()
                        if p.is_file() and is_import_snapshot(p.name, db_name)),
                       key=mtime, reverse=True)
    for stale in snapshots[keep:]:
        try:
            stale.unlink()
        except OSError:
            pass
    return [p.name for p in snapshots[:keep]]


class AIQuestionSetsMixin:
    """One-call question-set workflow for AI callers."""

    def _stable_id(self, prefix, key):
        return f"{prefix}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:24]}"

    def _validate_question_set(self, conn, body):
        errors = []
        warnings = []
        subject_id = body.get("subject_id")
        topic_id = body.get("topic_id")
        title = body.get("title")
        questions = body.get("questions")
        # 联合套题（source=ai_generated_unified）：每题自带 topic_id，题目数是 20/50/100。
        is_unified = body.get("source") == "ai_generated_unified"
        if not isinstance(subject_id, str) or not subject_id.strip():
            errors.append({"field": "subject_id", "code": "REQUIRED", "message": "subject_id 必填"})
        # 联合模式允许顶层 topic_id 为空字符串占位（每题自带 topic_id）；其它情况必填
        if is_unified:
            if not isinstance(topic_id, str):
                errors.append({"field": "topic_id", "code": "TYPE", "message": "联合套题 topic_id 必须是字符串（可为占位空串）"})
        elif not isinstance(topic_id, str) or not topic_id.strip():
            errors.append({"field": "topic_id", "code": "REQUIRED", "message": "topic_id 必填"})
        if not isinstance(title, str) or not title.strip():
            errors.append({"field": "title", "code": "REQUIRED", "message": "title 必填"})
        if not isinstance(questions, list):
            errors.append({"field": "questions", "code": "REQUIRED", "message": "questions 必须是数组"})
            return errors, warnings, {"question_count": 0}
        # 联合套题允许 20/50/100/110；真题导入按考试整卷规格放行：公共科目110题、数学1历年真题60题。
        # 普通练习题集仍固定20题，避免把个人练习数量误当成考试题量。
        is_true_exam = body.get("source") == "true_exam_import"
        # 时政月度题集（source=current_affairs_import）：题量随原资料，1-120 题，
        # 每题必须自带属于该科目的 topic_id（考点归类），逐题校验见下。
        is_monthly = body.get("source") == "current_affairs_import"
        # 专项精编（source=ai_special_import）：按用户指定考点收口固定 10 题
        # （错题后针对同考点补练的场景），不再借道时政月度分档；防归档豁免与
        # 错题本口径与 true_exam/current_affairs 一致。
        is_special = body.get("source") == "ai_special_import"
        if is_special:
            if len(questions) != 10:
                errors.append({"field": "questions", "code": "QUESTION_COUNT",
                               "message": f"专项精编题集固定为10题，当前为{len(questions)}"})
        elif is_unified:
            if len(questions) not in (20, 50, 100, 110):
                errors.append({"field": "questions", "code": "QUESTION_COUNT", "message": f"联合套题题目数必须是20/50/100/110，当前为{len(questions)}"})
        elif is_true_exam:
            # 真题整卷按各年份原卷实际规格：2015公共110、2014公共100、2018数学1为69题等；
            # 用50-120区间卡住“截断半卷”，具体题量由导入前逐题闸门对照原卷核实。
            if not (50 <= len(questions) <= 120):
                errors.append({"field": "questions", "code": "QUESTION_COUNT", "message": f"真题整卷题数须按原卷规格落在50-120题区间，当前为{len(questions)}"})
        elif is_monthly:
            if not (1 <= len(questions) <= 120):
                errors.append({"field": "questions", "code": "QUESTION_COUNT", "message": f"时政月度题集题数须落在1-120题区间，当前为{len(questions)}"})
        elif len(questions) != 20:
            errors.append({"field": "questions", "code": "QUESTION_COUNT", "message": f"题目数量必须是20，当前为{len(questions)}"})
        if isinstance(subject_id, str) and conn.execute("SELECT 1 FROM subjects WHERE id=?", (subject_id,)).fetchone() is None:
            errors.append({"field": "subject_id", "code": "NOT_FOUND", "message": f"科目不存在：{subject_id}"})
        # 联合模式跳过顶层 topic_id 校验；普通题集必查
        if not is_unified and isinstance(topic_id, str) and topic_id.strip() and conn.execute("SELECT 1 FROM topics WHERE id=? AND subject_id=?", (topic_id, subject_id)).fetchone() is None:
            errors.append({"field": "topic_id", "code": "NOT_FOUND", "message": f"考点不存在或不属于该科目：{topic_id}"})

        weights = []
        answers = []
        stems = []
        for index, item in enumerate(questions, 1):
            prefix = f"questions[{index - 1}]"
            if not isinstance(item, dict):
                errors.append({"question_index": index, "field": prefix, "code": "TYPE", "message": "每道题必须是对象"})
                continue
            if is_monthly:
                # 时政月度题集逐题带考点：topic_id 缺失或不属于该科目直接拦下，考点统计才有数据
                q_topic = item.get("topic_id")
                if not (isinstance(q_topic, str) and q_topic.strip()
                        and conn.execute("SELECT 1 FROM topics WHERE id=? AND subject_id=?",
                                         (q_topic, subject_id)).fetchone() is not None):
                    errors.append({"question_index": index, "field": f"{prefix}.topic_id", "code": "NOT_FOUND",
                                   "message": "每题必须带属于该科目的考点 topic_id"})
            stem = item.get("stem")
            explanation = item.get("explanation")
            answer = item.get("answer")
            options = item.get("options")
            if not isinstance(stem, str) or not stem.strip():
                errors.append({"question_index": index, "field": "stem", "code": "REQUIRED", "message": "题干不能为空"})
            else:
                stems.append((index, stem.strip()))
            if not isinstance(explanation, str) or not explanation.strip():
                errors.append({"question_index": index, "field": "explanation", "code": "REQUIRED", "message": "解析不能为空"})
            question_type = item.get("question_type", "single_choice")
            if question_type not in ("single_choice", "multiple_choice"):
                errors.append({"question_index": index, "field": "question_type", "code": "UNSUPPORTED", "message": "question_type 只支持 single_choice 或 multiple_choice"})
            weight = item.get("weight")
            if weight not in (1, 2, 3):
                errors.append({"question_index": index, "field": "weight", "code": "INVALID", "message": "weight 必须是 1、2 或 3"})
            else:
                weights.append(weight)
            is_multi = question_type == "multiple_choice"
            max_opts = 5 if is_multi else 4
            # 判断题按原卷只设 A/B（正确、错误）两个选项，放行；其余单选仍须正好4个
            is_judge = False
            if not is_multi and isinstance(options, list) and len(options) == 2:
                is_judge = all(
                    isinstance(o, dict) and isinstance(o.get("content"), str)
                    and ("正确" in o["content"] or "错误" in o["content"]
                         or "<img" in o["content"])
                    for o in options
                )
            if not isinstance(options, list) or not (4 <= len(options) <= max_opts):
                if not is_judge:
                    errors.append({"question_index": index, "field": "options", "code": "OPTION_COUNT",
                                   "message": "多选题必须有4-5个选项；判断题须为 A/B 两选项；其余单选必须正好4个选项"})
                    continue
            keys = [o.get("key") if isinstance(o, dict) else None for o in options]
            expected_keys = ["A", "B", "C", "D", "E"][:len(options)]
            if keys != expected_keys:
                errors.append({"question_index": index, "field": "options", "code": "OPTION_ORDER",
                               "message": "多选题选项必须按 A 起连续顺序提供" if is_multi else "选项必须按 A、B、C、D 顺序提供"})
            if len({o.get("content") for o in options if isinstance(o, dict)}) != len(options):
                errors.append({"question_index": index, "field": "options", "code": "DUPLICATE_OPTION", "message": "选项内容不能重复"})
            if not isinstance(answer, str) or not answer.strip():
                errors.append({"question_index": index, "field": "answer", "code": "ANSWER_NOT_FOUND",
                               "message": f"答案必须是选项字母，当前为 {answer!r}"})
            else:
                ans = answer.upper()
                if is_multi:
                    ok_answer = all(c in keys for c in ans) and len(set(ans)) == len(ans) and len(ans) >= 2
                    if not ok_answer:
                        errors.append({"question_index": index, "field": "answer", "code": "ANSWER_NOT_FOUND",
                                       "message": f"多选答案必须是2个及以上不重复的选项字母，当前为 {answer!r}"})
                else:
                    if len(ans) != 1 or ans not in keys:
                        errors.append({"question_index": index, "field": "answer", "code": "ANSWER_NOT_FOUND",
                                       "message": f"答案必须是该题选项中的 A-D，当前为 {answer!r}"})
                    else:
                        # 答案分布只统计单选，避免多选组合字母污染 A-D 各5题的口径
                        answers.append(ans)
            for opt in options:
                if not isinstance(opt, dict) or not isinstance(opt.get("content"), str) or not opt["content"].strip():
                    errors.append({"question_index": index, "field": "options", "code": "REQUIRED", "message": "每个选项都必须有非空 content"})
                    break

        # 答案/权重配平是 AI 出题的质量闸门，只约束出题侧；
        # 真题整卷与时政月度题集按原卷答案分布导入，不人为改配平；
        # 专项精编 10 题不走 12/6/2 配比，但答案也要大致均衡（A-D 每字母 2-3 题）。
        is_material_import = is_true_exam or is_monthly
        if is_special and len(answers) == 10 and any(not 2 <= Counter(answers)[key] <= 3 for key in "ABCD"):
            errors.append({"field": "questions.answer", "code": "ANSWER_DISTRIBUTION",
                           "message": f"专项精编10题答案 A-D 每字母须在2-3题之间，当前为{dict(Counter(answers))}"})
        if not is_material_import and len(weights) == 20 and Counter(weights) != Counter({1: 12, 2: 6, 3: 2}):
            errors.append({"field": "questions.weight", "code": "WEIGHT_DISTRIBUTION", "message": f"权重分布必须为1×12、2×6、3×2，当前为{dict(Counter(weights))}"})
        if not is_material_import and len(answers) == 20 and any(Counter(answers)[key] != 5 for key in "ABCD"):
            errors.append({"field": "questions.answer", "code": "ANSWER_DISTRIBUTION", "message": f"答案 A-D 必须各5题，当前为{dict(Counter(answers))}"})

        # 覆盖题目/题集会改变历史快照或统计，必须显式声明允许覆盖。
        if isinstance(title, str) and isinstance(subject_id, str) and isinstance(topic_id, str):
            stable_set = self._stable_id("set", f"{subject_id}:{topic_id}:{title.strip()}")
            set_exists = conn.execute("SELECT 1 FROM question_sets WHERE id=?", (body.get("set_id") or stable_set,)).fetchone() is not None
            # 题集 id 是「科目:考点:标题」的哈希：题集改过名之后 id 与标题脱钩，
            # 只按 id 查会漏判「本卷已导入过」，同一份卷子换个标题再导一次就重复入库。
            # 同科目同名即同一份卷子（导入脚本的口径也是「同名题集已在 Practice 中」），按标题一并认。
            if not set_exists:
                set_exists = conn.execute(
                    "SELECT 1 FROM question_sets WHERE subject_id=? AND title=?", (subject_id, title.strip())
                ).fetchone() is not None
            question_exists = False
            for index, item in enumerate(questions, 1):
                if isinstance(item, dict):
                    qid = item.get("id") or self._stable_id("question", f"{title.strip()}:{index}:{item.get('stem', '')}")
                    if conn.execute("SELECT 1 FROM questions WHERE id=?", (qid,)).fetchone():
                        question_exists = True
                        break
            if set_exists or question_exists:
                if body.get("allow_overwrite") is not True:
                    errors.append({"field": "allow_overwrite", "code": "OVERWRITE_REQUIRED", "message": "题集或题目已存在；覆盖必须提供 allow_overwrite=true"})
        duplicate_policy = body.get("duplicate_policy", "warning")
        if duplicate_policy not in ("warning", "error"):
            errors.append({"field": "duplicate_policy", "code": "INVALID", "message": "duplicate_policy 只能是 warning 或 error"})

        existing = []
        if isinstance(topic_id, str):
            existing = [r[0] for r in conn.execute("SELECT stem FROM questions WHERE topic_id=? AND deleted_at IS NULL", (topic_id,)).fetchall() if r[0]]
        for index, stem in stems:
            if any(old[:10] in stem or stem[:10] in old for old in existing):
                item = {"question_index": index, "code": "POSSIBLE_DUPLICATE", "message": "与该考点已有题目疑似重复"}
                (errors if body.get("duplicate_policy", "warning") == "error" else warnings).append(item)
        return errors, warnings, {"question_count": len(questions), "answer_distribution": dict(Counter(answers)), "weight_distribution": dict(Counter(weights))}

    def _backup_before_import(self):
        db_path = Path(config.DB)
        # 备份统一进 DSH 兜底临时目录（ai/.tmp，守护进程每天清理），不落在项目里
        backup_dir = config.TMP_DIR
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f"{db_path.name}.{now_ts().replace(':', '').replace('-', '')}.bak"
        source = sqlite3.connect(str(db_path))
        try:
            target_conn = sqlite3.connect(str(target))
            try:
                source.backup(target_conn)
            finally:
                target_conn.close()
        finally:
            source.close()
        prune_import_backups(backup_dir, db_path.name)
        return str(target)

    def _ai_validate_question_set(self):
        """Read-only preflight; import runs the same validator again."""
        body = self._body()
        with with_db() as conn:
            errors, warnings, summary = self._validate_question_set(conn, body)
            payload = {
                "operation": "question_set_validate",
                "valid": not errors,
                "written": False,
                "errors": errors,
                "warnings": warnings,
                "summary": summary,
            }
            if errors:
                return fail(400, "题集校验未通过", error_code="VALIDATION_FAILED", **payload)
            return 200, {"ok": True, **payload}

    _PLAN_COUNT = 20
    _PLAN_WEIGHTS = {1: 12, 2: 6, 3: 2}

    def _ai_validate_question_plan(self):
        """Read-only plan preflight: 20 items, answers A-D x5, weights 12/6/2.

        Accepts ``plan`` as a list of 20 "字母:权重" strings (e.g. "B:1") or
        objects ``{key|letter, weight[, point]}``. Replaces the former
        tools/workspace-scripts/plan_check.py so the layout check happens
        before writing question bodies.
        """
        import re

        raw = self._body().get("plan")
        items = []
        if not isinstance(raw, list) or not raw:
            return fail(400, "请求体需含 plan 数组：20 项，'字母:权重' 字符串或 {key, weight[, point]} 对象", error_code="PLAN_MISSING")
        if all(isinstance(x, str) for x in raw):
            if len(raw) != self._PLAN_COUNT:
                return fail(400, f"需要 {self._PLAN_COUNT} 个 '字母:权重'，收到 {len(raw)}", error_code="PLAN_COUNT_MISMATCH")
            for tok in raw:
                m = re.fullmatch(r"\s*([A-Da-d])\s*[:：]\s*([123])\s*", str(tok))
                if not m:
                    return fail(400, f"无法解析计划项 {tok!r}（格式 '字母:权重'，如 B:1）", error_code="PLAN_FORMAT_INVALID")
                items.append({"key": m.group(1).upper(), "weight": int(m.group(2)), "point": ""})
        else:
            for it in raw:
                if not isinstance(it, dict) or ("key" not in it and "letter" not in it) or "weight" not in it:
                    return fail(400, "计划项需含 {key|letter, weight[, point]}", error_code="PLAN_FORMAT_INVALID")
                key = str(it.get("key", it.get("letter"))).upper()
                if key not in ("A", "B", "C", "D"):
                    return fail(400, f"答案字母 {key!r} 只能是 A-D", error_code="PLAN_FORMAT_INVALID")
                if it["weight"] not in (1, 2, 3):
                    return fail(400, f"权重 {it['weight']!r} 只能是 1/2/3", error_code="PLAN_FORMAT_INVALID")
                items.append({"key": key, "weight": int(it["weight"]), "point": str(it.get("point", ""))})

        errors = []
        if len(items) != self._PLAN_COUNT:
            errors.append(f"题数 {len(items)} ≠ {self._PLAN_COUNT}")
        letters = [it["key"] for it in items]
        weights = [it["weight"] for it in items]
        acount = Counter(letters)
        if any(acount.get(k, 0) != 5 for k in "ABCD"):
            errors.append(f"答案字母 {dict(acount)} ≠ 各5")
        wcount = Counter(weights)
        expected = self._PLAN_WEIGHTS
        if (wcount.get(1, 0), wcount.get(2, 0), wcount.get(3, 0)) != (expected[1], expected[2], expected[3]):
            errors.append(f"权重 {dict(wcount)} ≠ {expected[1]}/{expected[2]}/{expected[3]}")

        summary = {
            "count": len(items),
            "by_weight": {f"w{w}": [i + 1 for i, x in enumerate(weights) if x == w] for w in (1, 2, 3)},
            "by_answer": {k: [i + 1 for i, x in enumerate(letters) if x == k] for k in "ABCD"},
            "items": [
                {"n": i + 1, "key": it["key"], "weight": it["weight"], "point": it["point"]}
                for i, it in enumerate(items)
            ],
        }
        payload = {
            "operation": "question_plan_validate",
            "valid": not errors,
            "written": False,
            "errors": errors,
            "summary": summary,
        }
        if errors:
            return fail(400, "出题计划校验未通过", error_code="PLAN_VALIDATION_FAILED", **payload)
        return 200, {"ok": True, **payload}

    def _ai_import_question_set(self):
        return self._import_question_set_core(self._body())

    def _import_question_set_core(self, body):
        """题集原子导入核心；body 为完整题集载荷，validate → 备份 → 事务写入 → 回读。"""
        with with_db() as conn:
            errors, warnings, summary = self._validate_question_set(conn, body)
            if errors:
                return fail(400, "题集校验未通过", error_code="VALIDATION_FAILED",
                            written=False, errors=errors, warnings=warnings, summary=summary)
            stamp = now_ts()
            backup = None
            try:
                # 备份发生在事务写入前；若备份失败，不会进入数据库写事务。
                backup = self._backup_before_import()
                conn.execute("BEGIN IMMEDIATE")
                # 锁定后再次校验，防止校验与写入之间出现并发覆盖。
                locked_errors, locked_warnings, locked_summary = self._validate_question_set(conn, body)
                if locked_errors:
                    raise ValueError("导入前二次校验未通过")
                subject_id = body["subject_id"]
                title = body["title"].strip()
                # 未显式指定 set_id 时，优先认库里同科目同名的题集：题集 id 由标题派生，
                # 题集改名后 id 与新标题对不上，只按标题哈希会另起一套重复题集。
                set_id = body.get("set_id")
                if not set_id:
                    row = conn.execute(
                        "SELECT id FROM question_sets WHERE subject_id=? AND title=? "
                        "ORDER BY updated_at DESC LIMIT 1", (subject_id, title)
                    ).fetchone()
                    set_id = row[0] if row else self._stable_id("set", f"{subject_id}:{body['topic_id']}:{title}")
                # 覆盖已有题集时沿用集内原题 id：题干没变的题保持身份，作答记录与统计继续指向同一道题。
                existing_qids = {}
                for qid, stem in conn.execute(
                    "SELECT q.id,q.stem FROM question_set_items qsi JOIN questions q ON q.id=qsi.question_id "
                    "WHERE qsi.question_set_id=? AND q.deleted_at IS NULL", (set_id,)
                ).fetchall():
                    existing_qids.setdefault(stem, qid)
                question_ids = []
                for index, item in enumerate(body["questions"], 1):
                    qid = item.get("id") or existing_qids.pop(item["stem"], None) or self._stable_id("question", f"{title}:{index}:{item['stem']}")
                    question_ids.append(qid)
                    # 联合套题 payload 的每题自带 topic_id；普通题集统一从 body["topic_id"] 拿
                    item_topic_id = item.get("topic_id") or body["topic_id"]
                    item_subject_id = item.get("subject_id") or subject_id
                    conn.execute(
                        "INSERT INTO questions(id,subject_id,topic_id,question_type,stem,stem_format,explanation,explanation_format,weight,revision,created_at,updated_at,error_tags,plot_expressions) "
                        "VALUES(?,?,?,?,?,?,?,?,?,1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET subject_id=excluded.subject_id,topic_id=excluded.topic_id,question_type=excluded.question_type,stem=excluded.stem,stem_format=excluded.stem_format,explanation=excluded.explanation,explanation_format=excluded.explanation_format,weight=excluded.weight,revision=questions.revision+1,updated_at=excluded.updated_at,error_tags=excluded.error_tags,plot_expressions=excluded.plot_expressions,deleted_at=NULL",
                        (qid, item_subject_id, item_topic_id, item.get("question_type", "single_choice"), item["stem"], item.get("stem_format", "plain"), item["explanation"], item.get("explanation_format", "plain"), item["weight"], stamp, stamp, json_encode(item.get("error_tags", [])), json_encode(item.get("plot_expressions", []))),
                    )
                    conn.execute("DELETE FROM question_options WHERE question_id=?", (qid,))
                    answer_keys = item["answer"].upper()
                    for order, opt in enumerate(item["options"]):
                        conn.execute("INSERT INTO question_options(id,question_id,option_key,content,content_format,is_correct,sort_order) VALUES(?,?,?,?,?,?,?)", (opt.get("id") or new_id("option"), qid, opt["key"], opt["content"], opt.get("content_format", "plain"), 1 if opt["key"].upper() in answer_keys else 0, order))
                    conn.execute("DELETE FROM question_assets WHERE question_id=?", (qid,))
                    for order, asset in enumerate(item.get("assets", [])):
                        conn.execute("INSERT INTO question_assets(id,question_id,option_key,role,path,mime,sort_order,alt) VALUES(?,?,?,?,?,?,?,?)", (asset.get("id") or new_id("asset"), qid, asset.get("option_key"), asset["role"], asset["path"], asset.get("mime", ""), asset.get("sort_order", order), asset.get("alt", "")))
                conn.execute("INSERT INTO question_sets(id,subject_id,title,source,status,created_at,updated_at,difficulty) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET subject_id=excluded.subject_id,title=excluded.title,source=excluded.source,status=excluded.status,updated_at=excluded.updated_at,difficulty=COALESCE(excluded.difficulty,question_sets.difficulty)", (set_id, subject_id, title, body.get("source", "ai_generated"), "ready", stamp, stamp, body.get("difficulty")))
                conn.execute("DELETE FROM question_set_items WHERE question_set_id=?", (set_id,))
                for order, qid in enumerate(question_ids):
                    conn.execute("INSERT INTO question_set_items(question_set_id,question_id,sort_order) VALUES(?,?,?)", (set_id, qid, order))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            # 题库写入后做最小回读验证，验证失败不能宣称成功。
            set_row = conn.execute("SELECT COUNT(*) FROM question_set_items WHERE question_set_id=?", (set_id,)).fetchone()
            if not set_row or set_row[0] != len(question_ids):
                raise RuntimeError("导入后题集关联数量校验失败")
            return ok({"operation": "question_set_import", "message": "题集校验通过，已成功导入 Practice", "set_id": set_id, "question_count": len(question_ids), "created_or_updated_questions": len(question_ids), "warnings": warnings, "backup": backup, "verified": True})

    def _ai_question_set_detail(self, set_id):
        with with_db() as conn:
            row = conn.execute(
                "SELECT qs.id,qs.subject_id,s.name,qs.title,qs.source,qs.status,qs.created_at,qs.updated_at "
                "FROM question_sets qs LEFT JOIN subjects s ON s.id=qs.subject_id WHERE qs.id=?",
                (set_id,),
            ).fetchone()
            if not row:
                return fail(404, "题集不存在", error_code="QUESTION_SET_NOT_FOUND")
            rows = conn.execute(
                "SELECT q.id,q.stem,q.stem_format,q.question_type,q.weight,q.explanation,q.explanation_format,q.error_tags,"
                "qsi.sort_order FROM question_set_items qsi JOIN questions q ON q.id=qsi.question_id "
                "WHERE qsi.question_set_id=? AND q.deleted_at IS NULL ORDER BY qsi.sort_order",
                (set_id,),
            ).fetchall()
            questions = []
            for q in rows:
                options = conn.execute(
                    "SELECT option_key,content,content_format,is_correct FROM question_options WHERE question_id=? ORDER BY sort_order",
                    (q[0],),
                ).fetchall()
                correct_keys = [o[0] for o in options if o[3]]
                assets = conn.execute(
                    "SELECT role,option_key,path,mime,sort_order,alt FROM question_assets WHERE question_id=? ORDER BY sort_order",
                    (q[0],),
                ).fetchall()
                questions.append({
                    "question_number": q[8] + 1, "question_id": q[0], "stem": q[1],
                    "stem_format": q[2], "question_type": q[3], "weight": q[4],
                    "explanation": q[5], "explanation_format": q[6],
                    "error_tags": json_loads(q[7], []),
                    "correct_answer": ",".join(correct_keys),
                    "multi_select_count": len(correct_keys) if q[3] == "multiple_choice" else 0,
                    "options": [{"key": o[0], "content": o[1], "content_format": o[2], "is_correct": bool(o[3])} for o in options],
                    "assets": [{"role": a[0], "option_key": a[1], "path": a[2], "mime": a[3], "sort_order": a[4], "alt": a[5]} for a in assets],
                })
            return ok({
                "operation": "question_set_detail",
                "question_set": {"id": row[0], "subject_id": row[1], "subject_name": row[2],
                                 "title": row[3], "source": row[4], "status": row[5],
                                 "created_at": row[6], "updated_at": row[7],
                                 "question_count": len(questions), "questions": questions},
            })

    def _ai_latest_session_detail(self):
        with with_db() as conn:
            row = conn.execute(
                "SELECT id FROM practice_sessions WHERE status='submitted' AND submitted_at IS NOT NULL "
                "AND archived_at IS NULL "
                "ORDER BY submitted_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                return fail(404, "没有已提交的练习记录", error_code="NO_SUBMITTED_SESSION")
        return self._record_detail(row[0])

    def _ai_weak_points_summary(self, query):
        subject_id = query.get("subject_id", [None])[0]
        result = self._weak_points(subject_id)
        if isinstance(result, tuple):
            return result
        return ok({"operation": "weak_points_summary", "summary": result.get("summary", []), "items": result.get("items", [])})

    def _ai_topic_summary(self, topic_id):
        with with_db() as conn:
            topic = conn.execute("SELECT t.id,t.name,s.id,s.name FROM topics t JOIN subjects s ON s.id=t.subject_id WHERE t.id=?", (topic_id,)).fetchone()
            if not topic:
                return fail(404, "考点不存在", error_code="TOPIC_NOT_FOUND")
            rows = conn.execute("SELECT q.id,q.stem,q.weight,q.error_tags,COUNT(pa.id),COALESCE(SUM(pa.result='correct'),0),COALESCE(SUM(pa.result='wrong'),0) FROM questions q LEFT JOIN practice_session_items si ON si.question_id=q.id LEFT JOIN practice_answers pa ON pa.session_item_id=si.id LEFT JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted' WHERE q.topic_id=? AND q.deleted_at IS NULL GROUP BY q.id ORDER BY q.created_at,q.id", (topic_id,)).fetchall()
            questions = [{"question_id": r[0], "stem": r[1], "weight": r[2], "error_tags": json_loads(r[3], []), "answered_count": r[4], "correct_count": r[5], "wrong_count": r[6], "accuracy": ratio(r[5], r[4])} for r in rows]
            return ok({"operation": "topic_question_summary", "topic": {"topic_id": topic[0], "topic_name": topic[1], "subject_id": topic[2], "subject_name": topic[3]}, "question_count": len(questions), "questions": questions})

    def _ai_progress_summary(self):
        result = self._progress()
        if isinstance(result, tuple):
            return result
        return ok({"operation": "progress_summary", "summary": result.get("subjects", [])})

    def _ai_latest_wrong(self, query):
        try:
            limit = min(max(int(query.get("limit", [50])[0]), 1), 200)
        except (TypeError, ValueError):
            return fail(400, "limit 必须是整数", error_code="INVALID_LIMIT")
        with with_db() as conn:
            # 最近错题是考点口径：归档（生成题时代）的作答不展示。
            rows = conn.execute("SELECT ps.id,ps.question_set_title,ps.submitted_at,si.sort_order,si.topic_id,si.question_snapshot,pa.selected_answer,si.correct_answer FROM practice_answers pa JOIN practice_sessions ps ON ps.id=pa.session_id AND ps.status='submitted' AND ps.archived_at IS NULL JOIN practice_session_items si ON si.id=pa.session_item_id WHERE pa.result='wrong' ORDER BY ps.submitted_at DESC,si.sort_order LIMIT ?", (limit,)).fetchall()
            items = []
            for r in rows:
                snap = json_loads(r[5], {})
                items.append({"session_id": r[0], "question_set_title": r[1], "submitted_at": r[2], "question_number": r[3] + 1, "topic_id": r[4], "stem": snap.get("stem", ""), "selected_answer": r[6], "correct_answer": r[7], "error_tags": snap.get("error_tags", [])})
            return ok({"operation": "latest_wrong_review", "count": len(items), "items": items})
