"""AI 出题流水线纯函数：归一化 / 闸门 / 配平 / 去重 / 载荷组装。

只测确定性逻辑；LLM 调用与导入链路由 self_check 与真实任务覆盖。
"""
import json
import pathlib
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import generation as gen  # noqa: E402
from pycore.mixins import ai_generation as ai_gen  # noqa: E402
from pycore import llm  # noqa: E402
from collections import Counter  # noqa: E402


def make_item(i=0, **overrides):
    item = {
        "stem": f"关于测试考点{i}的下列表述，正确的是哪一项？",
        "options": [f"选项{i}{k}" for k in "WXYZ"],
        "correct_index": 0,
        "explanation": "解析一句话说明正确项依据。",
        "error_tags": ["概念混淆"],
        "weight_hint": 1,
        "point": "测试考点",
    }
    item.update(overrides)
    return item


class DynamicModelSelectionTest(unittest.TestCase):
    def test_missing_selection_is_empty_not_hardcoded(self):
        with mock.patch.object(llm, "SELECTION_PATH", pathlib.Path("/tmp/practice-no-selection.json")):
            self.assertEqual(llm.load_selection(), {"provider": "", "model": ""})

    def test_provider_falls_back_to_dynamic_first_entry(self):
        providers = [{"id": "runtime-provider", "name": "Runtime", "models": ["runtime-model"], "base_url": "http://x", "api_key": "k"}]
        with mock.patch.object(llm, "_providers_from_tool_service", return_value=providers), mock.patch.object(llm, "_providers_from_vault", return_value=None), mock.patch.object(llm, "SELECTION_PATH", pathlib.Path("/tmp/practice-no-selection.json")):
            selected = llm.load_provider()
        self.assertEqual((selected["id"], selected["model"]), ("runtime-provider", "runtime-model"))


class NormalizeTest(unittest.TestCase):
    def test_accepts_dict_options_and_letter_correct(self):
        item = gen.normalize_raw({
            "stem": "题干", "options": [{"content": "a"}, {"content": "b"}, {"content": "c"}, {"content": "d"}],
            "answer_index": "C", "explanation": "解析", "error_tags": "时间混淆、主体混淆",
        })
        self.assertEqual(item["correct_index"], 2)
        self.assertEqual(item["options"], ["a", "b", "c", "d"])
        self.assertEqual(item["error_tags"], ["时间混淆", "主体混淆"])

    def test_rejects_bad_option_count_and_missing_correct(self):
        with self.assertRaises(gen.GateError):
            gen.normalize_raw({"stem": "题干", "options": ["a", "b", "c"], "answer_index": 0, "explanation": "x"})
        with self.assertRaises(gen.GateError):
            gen.normalize_raw({"stem": "题干", "options": ["a", "b", "c", "d"], "explanation": "x"})

    def test_weight_hint_clamped(self):
        self.assertEqual(gen.normalize_raw(make_item(weight_hint=9))["weight_hint"], 1)
        self.assertEqual(gen.normalize_raw(make_item(weight_hint="2"))["weight_hint"], 2)


class GateTest(unittest.TestCase):
    def test_tail_and_catchall_rejected(self):
        self.assertTrue(any("尾巴" in e for e in gen.gate_question(make_item(stem="建军节是哪一天（5分）"))))
        item = make_item(options=["以上都对", "b", "c", "d"])
        self.assertTrue(any("兜底" in e for e in gen.gate_question(item)))

    def test_duplicate_options_and_lengths(self):
        self.assertTrue(any("重复" in e for e in gen.gate_question(make_item(options=["同一", "同一", "c", "d"]))))
        self.assertTrue(any("长度" in e for e in gen.gate_question(make_item(options=["", "b", "c", "d"]))))
        self.assertTrue(any("解析" in e for e in gen.gate_question(make_item(explanation="太短"))))

    def test_dollar_delimiters_not_counted_in_length_gate(self):
        """长度闸门按渲染后可见长度算：成对 $ 撑长的题干不得被闸门剔除（阈值本身不放宽）。"""
        stem = "函数 " + "$x^{2}$" * 20 + " 的最小值是多少，正确的是哪一项？"
        self.assertGreater(len(stem), 140)                      # 原文长度超限
        self.assertLessEqual(len(stem.replace("$", "")), 140)   # 可视长度未超
        self.assertEqual([e for e in gen.gate_question(make_item(stem=stem)) if "长度" in e], [])

    def test_latex_markup_not_counted_in_length_gate(self):
        """LaTeX 结构（环境名、控制序列、{}、矩阵的 & 与 \\\\）渲染后不占字：
        数学题的解析爱写 $\begin{vmatrix}…$，旧口径按原始串计数会把好题成批判死。"""
        expl = ("利用公式 $D=\\sum a_{ij}A_{ij}$，注意 $A_{ij}=(-1)^{i+j}M_{ij}$，"
                "计算 $1(2)-(-1)(1)+2(0)+3(-4)=-11$。")
        self.assertGreater(len(expl), 80)                       # 原始串超 80（旧口径直接判死）
        self.assertLessEqual(gen._visible_len(expl), 80)        # 渲染后没超
        item = make_item(stem="设 $D=\\begin{vmatrix}1&2&3\\\\4&5&6\\\\7&8&9\\end{vmatrix}$，则元素 $a_{23}$ 的代数余子式 $A_{23}$ 等于多少？",
                         explanation=expl,
                         options=["$3$", "$-3$", "$-1$", "$1$"])
        self.assertEqual(gen.gate_question(item), [])
        # 中文题干该长的仍然要长：闸门阈值本身没放宽
        self.assertIn("题干长度须在 8–140 字", gen.gate_question(make_item(stem="短")))

    def test_catchall_regex_does_not_kill_normal_options(self):
        """兜底话术必须整句指代全体；含「不」的正常选项不能被误杀（旧正则的实证误杀）。"""
        for options in (["并不必然导致", "b", "c", "d"],
                        ["与主要矛盾不矛盾", "b", "c", "d"],
                        ["永不放弃", "b", "c", "d"],
                        ["绝对正确", "b", "c", "d"]):
            self.assertEqual([], [e for e in gen.gate_question(make_item(options=options)) if "兜底" in e],
                             options[0])
        for options in (["以上都对", "b", "c", "d"], ["以上都不对", "b", "c", "d"],
                        ["以上三项均正确", "b", "c", "d"], ["全都错误", "b", "c", "d"]):
            self.assertTrue(any("兜底" in e for e in gen.gate_question(make_item(options=options))),
                            options[0])


class RepairWeightsTest(unittest.TestCase):
    def test_always_lands_12_6_2(self):
        items = [make_item(i, weight_hint=[3, 1, 2][i % 3]) for i in range(20)]
        gen.repair_weights(items)
        self.assertEqual(Counter(i["weight"] for i in items), Counter({1: 12, 2: 6, 3: 2}))

    def test_heaviest_hints_get_weight_3(self):
        items = [make_item(i, weight_hint=1) for i in range(20)]
        items[3]["weight_hint"] = 3
        items[7]["weight_hint"] = 3
        gen.repair_weights(items)
        self.assertEqual(items[3]["weight"], 3)
        self.assertEqual(items[7]["weight"], 3)


class BalanceTest(unittest.TestCase):
    def test_balanced_and_content_preserved(self):
        items = [make_item(i) for i in range(20)]
        before = [sorted(i["options"]) for i in items]
        gen.balance_letters(items, seed="unit")
        letters = Counter("ABCD"[i["correct_index"]] for i in items)
        self.assertEqual(letters, Counter({"A": 5, "B": 5, "C": 5, "D": 5}))
        self.assertEqual(before, [sorted(i["options"]) for i in items])
        for i, item in enumerate(items):
            self.assertEqual(item["options"][item["correct_index"]], f"选项{i}W")


class DedupeTest(unittest.TestCase):
    def test_drops_bank_and_intra_batch_dupes(self):
        bank = ["中华人民共和国成立于一九四九年十月一日，题干开头很长的示例题"]
        items = [make_item(0, stem="中华人民共和国成立于一九四九年十月一日，另一道换汤不换药"),
                 make_item(1, stem="全新的第一道题干内容完全独立"),
                 make_item(2, stem="全新的第一道题干内容完全独立的复制版")]
        kept, dropped = gen.dedupe_items(items, bank)
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(dropped), 2)

    def test_formulaic_openings_not_flagged(self):
        """公式化开头但内容不同的题不得误判重复（旧 10 字前缀互含的误杀场景）。"""
        a = "2026年上半年，我国在探月工程领域计划实施第二次无人月球采样返回任务"
        b = "2026年上半年，我国全国居民人均可支配收入实际增长4.2%"
        kept, dropped = gen.dedupe_items([make_item(0, stem=a), make_item(1, stem=b)], [])
        self.assertEqual(len(kept), 2)
        self.assertEqual(dropped, [])

    def test_reworded_same_question_still_flagged(self):
        a = "我国首个深空探测实验室在安徽合肥正式揭牌成立"
        b = "我国首个深空探测实验室在安徽合肥正式揭牌成立！"
        kept, dropped = gen.dedupe_items([make_item(0, stem=a), make_item(1, stem=b)], [])
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(dropped), 1)

    def test_different_number_sequence_is_not_a_dupe(self):
        """数理题提法天然雷同，数字序列不同就是另一道题（实证误杀：两行数列）。"""
        a = "数列 2，3，5，8，13，（）的下一项是多少"
        b = "数列 2，5，8，11，（）的下一项是多少"
        self.assertFalse(gen.stem_pair_dup(a, b))
        self.assertTrue(gen.stem_pair_dup(a, "数列 2，3，5，8，13，（）的下一项是几"))


class ExtractJsonTest(unittest.TestCase):
    def test_strips_fences_and_prose(self):
        text = "好的，以下是题目：\n```json\n[{\"stem\":\"题干\",\"options\":[\"a]\",\"b\",\"c\",\"d\"],\"answer_index\":1}]\n```"
        arr = gen.extract_json_array(text)
        self.assertEqual(arr[0]["options"][0], "a]")

    def test_unclosed_raises(self):
        with self.assertRaises(ValueError):
            gen.extract_json_array("没有数组")


class PayloadTest(unittest.TestCase):
    def test_payload_shape(self):
        items = [make_item(i) for i in range(20)]
        gen.repair_weights(items)
        gen.balance_letters(items, seed="p")
        payload = gen.build_payload("s1", "t1", "标题", items)
        self.assertEqual(len(payload["questions"]), 20)
        answers = Counter(q["answer"] for q in payload["questions"])
        self.assertEqual(answers, Counter({"A": 5, "B": 5, "C": 5, "D": 5}))
        weights = Counter(q["weight"] for q in payload["questions"])
        self.assertEqual(weights, Counter({1: 12, 2: 6, 3: 2}))
        for q in payload["questions"]:
            self.assertEqual([o["key"] for o in q["options"]], ["A", "B", "C", "D"])
            self.assertIn(q["answer"], "ABCD")

    def test_formula_items_get_markdown_math_format(self):
        """含成对 $...$ 的字段标 markdown_math，不含 $ 的字段仍是 plain（前端内容驱动渲染）。"""
        items = [make_item(0, stem="若 $x^{2}=4$，则下列正确的是哪一项？",
                           options=["$x=2$ 或 $x=-2$", "选项W", "选项X", "选项Y"],
                           explanation="解方程得 $x=\\pm 2$。")]
        gen.repair_weights(items)
        payload = gen.build_payload("s1", "t1", "标题", items)
        q = payload["questions"][0]
        self.assertEqual(q["stem_format"], "markdown_math")
        self.assertEqual([o["content_format"] for o in q["options"]],
                         ["markdown_math", "plain", "plain", "plain"])
        self.assertEqual(q["explanation_format"], "markdown_math")
        plain_items = [make_item(1)]
        gen.repair_weights(plain_items)
        plain_q = gen.build_payload("s1", "t1", "标题", plain_items)["questions"][0]
        self.assertEqual(plain_q["stem_format"], "plain")
        self.assertEqual(plain_q["explanation_format"], "plain")
        self.assertTrue(all(o["content_format"] == "plain" for o in plain_q["options"]))


class BatchPlanTest(unittest.TestCase):
    def test_four_batches_of_five(self):
        plan = gen.batch_plan()
        self.assertEqual(len(plan), 4)
        self.assertTrue(all(len(b) <= 5 for b in plan))
        self.assertEqual([w for b in plan for w in b], [1] * 12 + [2] * 6 + [3] * 2)


if __name__ == "__main__":
    unittest.main()


class FactReviewTest(unittest.TestCase):
    """S4.5 独立事实复核：输出解析 + 判定规则。"""

    def test_parse_accepts_dict_and_text(self):
        as_dict = gen.parse_fact_review({"choice": "B", "confident": True, "reason": "时间不符"})
        self.assertEqual(as_dict["choice"], "B")
        self.assertTrue(as_dict["confident"])
        fenced = gen.parse_fact_review('```json\n{"choice":"c","confident":"true","reason":"r"}\n```')
        self.assertEqual(fenced["choice"], "C")
        self.assertTrue(fenced["confident"])

    def test_parse_defaults_confident_false_and_rejects_bad_choice(self):
        self.assertFalse(gen.parse_fact_review({"choice": "A"})["confident"])
        with self.assertRaises(gen.GateError):
            gen.parse_fact_review({"choice": "E"})
        with self.assertRaises(gen.GateError):
            gen.parse_fact_review("完全不是 JSON")

    def test_verdict_confident_mismatch_drops(self):
        review = {"choice": "C", "confident": True, "reason": "主体张冠李戴"}
        self.assertEqual(gen.fact_review_verdict(review, 0), ("drop", "answer", "主体张冠李戴"))

    def test_verdict_unsure_mismatch_keeps(self):
        review = {"choice": "D", "confident": False, "reason": "记不准"}
        self.assertEqual(gen.fact_review_verdict(review, 0), ("unsure", "answer_unsure", "记不准"))

    def test_verdict_match_passes_even_unsure(self):
        review = {"choice": "A", "confident": False, "reason": "对"}
        self.assertEqual(gen.fact_review_verdict(review, 0), ("pass", "", "对"))

    def test_verdict_none_confident_drops(self):
        review = {"choice": "NONE", "confident": True, "reason": "四项全错"}
        self.assertEqual(gen.fact_review_verdict(review, 2), ("drop", "no_answer", "四项全错"))

    def test_explicit_confident_time_over_limit_drops(self):
        review = gen.parse_fact_review({"choice": "A", "confident": True,
                                        "time_ok": False, "time_confident": True,
                                        "time_reason": "需三轮分类讨论", "reason": "事实无误"})
        self.assertEqual(gen.fact_review_verdict(review, 0),
                         ("drop", "time_limit", "需三轮分类讨论"))
        self.assertEqual(gen.fact_review_verdict(review, 0)[1], "time_limit")

    def test_uncertain_time_does_not_drop_candidate(self):
        review = gen.parse_fact_review({"choice": "A", "confident": True,
                                        "time_ok": False, "time_confident": False})
        self.assertEqual(gen.fact_review_verdict(review, 0)[0:2],
                         ("unsure", "time_limit_unsure"))

    def test_legacy_review_without_time_fields_remains_compatible(self):
        review = gen.parse_fact_review({"choice": "A", "confident": True})
        self.assertIsNone(review["time_ok"])
        self.assertFalse(review["time_assessed"])
        self.assertEqual(gen.fact_review_verdict(review, 0)[0], "pass")

    def test_time_review_requires_both_fields(self):
        review = gen.parse_fact_review({"choice": "A", "confident": True,
                                        "time_confident": False})
        self.assertEqual(gen.fact_review_verdict(review, 0)[0:2],
                         ("unsure", "time_limit_unsure"))


class FactReview出口Test(unittest.TestCase):
    """前提假 / 无正解 / 多项正解 三类各自分开落账，不再挤成一个 none。"""

    def test_parse_accepts_multi_and_premise(self):
        parsed = gen.parse_fact_review({"no": 1, "premise": False, "choice": "multi",
                                        "confident": True, "reason": "两项都成立"})
        self.assertEqual(parsed["choice"], "MULTI")
        self.assertFalse(parsed["premise"])
        self.assertEqual(gen.parse_fact_review({"choice": "b"})["premise"], True)

    def test_rejects_unknown_choice(self):
        with self.assertRaises(gen.GateError):
            gen.parse_fact_review({"choice": "AB"})

    def test_multi_confident_drops_as_multi(self):
        review = gen.parse_fact_review({"choice": "A", "confident": True})
        self.assertEqual(gen.fact_review_verdict(review, 0)[0], "pass")
        review["choice"] = "MULTI"
        verdict, kind, _ = gen.fact_review_verdict(review, 0)
        self.assertEqual((verdict, kind), ("drop", "multi"))

    def test_premise_false_drops_even_when_choice_matches(self):
        review = {"choice": "B", "premise": False, "confident": True, "reason": "时间错"}
        self.assertEqual(gen.fact_review_verdict(review, 1), ("drop", "premise", "时间错"))

    def test_premise_unsure_only_flags_unsure(self):
        review = {"choice": "B", "premise": False, "confident": False, "reason": "记不清年份"}
        self.assertEqual(gen.fact_review_verdict(review, 1)[:2], ("unsure", "premise_unsure"))


class _ReviewRunner(ai_gen.AIGenerationMixin):
    """只借用复核编排方法，日志收集到内存。"""

    def __init__(self):
        self.logs = []

    def _gen_log(self, task_id, result, message, level="info"):
        self.logs.append((level, message))


class FactReviewOrchestrationTest(unittest.TestCase):
    """复核编排：分批独立会话、输入隔离、分类台账、单批失败只保留该批。"""

    PROVIDER = {"id": "test", "name": "Test", "base_url": "http://x", "api_key": "k",
                "model": "gen-model"}

    def setUp(self):
        self.runner = _ReviewRunner()
        self.items = [make_item(i, stem=f"第{i}道题干内容各不相同，请判断正确项") for i in range(14)]
        for it in self.items:
            it["correct_index"] = 0

    def _run(self, reply_for_chunk, chunk=6):
        calls = []

        def fake_chat(provider, messages, **kwargs):
            calls.append((provider, messages[1]["content"], kwargs))
            text = reply_for_chunk(len(calls))
            return {"text": text, "prompt_tokens": 10, "completion_tokens": 5}

        with mock.patch.object(ai_gen.llm, "chat", side_effect=fake_chat), \
                mock.patch.object(ai_gen, "FACT_REVIEW_CHUNK", chunk):
            kept, stats = self.runner._gen_fact_review_items(
                self.PROVIDER, self.items, "t1", {})
        return kept, stats, calls

    def test_splits_into_independent_context_free_sessions(self):
        def reply(n):
            return "[]"
        kept, stats, calls = self._run(reply)
        self.assertEqual(len(calls), 3)                      # 14 题 / 每会话 6 题
        self.assertEqual(stats["chunks"], 3)
        self.assertEqual(kept, self.items)                   # 没有结论时全部保留
        self.assertEqual(stats["errors"], 14)
        for _, prompt, kwargs in calls:
            self.assertNotIn("命题依据", prompt)
            self.assertNotIn("已有题目", prompt)
            self.assertNotIn("易错点", prompt)
            self.assertNotIn("correct_index", prompt)
            self.assertEqual(kwargs["temperature"], 0.0)
        self.assertIn("下面 6 道单选题", calls[0][1])       # 每批一条会话，只有 6 题
        self.assertIn("下面 2 道单选题", calls[2][1])       # 末批只有 2 题
        self.assertIn("multi", calls[0][1])                # 出口里写了多项正解
        self.assertIn("180秒", calls[0][1])
        self.assertIn("time_confident", calls[0][1])

    def test_reviewer_can_use_a_different_model(self):
        with mock.patch.object(ai_gen, "FACT_REVIEW_MODEL", "judge-model"):
            kept, stats, calls = self._run(lambda n: "[]")
        self.assertEqual(calls[0][0]["model"], "judge-model")
        self.assertEqual(self.PROVIDER["model"], "gen-model")

    def test_multi_correct_drops_and_is_ledgered(self):
        def reply(n):
            if n != 2:
                return json.dumps([{"no": i, "premise": True, "choice": "A", "confident": True,
                                    "reason": "对"} for i in range(1, 15)])
            return json.dumps([{"no": i, "premise": True, "choice": "A" if i != 9 else "multi",
                                "confident": True, "reason": "两项都成立" if i == 9 else "对"}
                               for i in range(7, 13)])
        kept, stats, _ = self._run(reply)
        self.assertEqual(stats["dropped"], 1)
        self.assertEqual(stats["by_kind"]["multi"], 1)
        self.assertEqual(len(kept), 13)
        row = [r for r in stats["items"] if r["kind"] == "multi"]
        self.assertEqual(row[0]["no"], 9)
        self.assertTrue(any("multi" in m for _, m in self.runner.logs))

    def test_premise_false_and_unsure_are_separate_kinds(self):
        def reply(n):
            out = []
            for i in range(1, 15):
                if i == 3:
                    out.append({"no": i, "premise": False, "choice": "A", "confident": True,
                                "reason": "时间不符"})
                elif i == 5:
                    out.append({"no": i, "premise": True, "choice": "B", "confident": False,
                                "reason": "记不准"})
                else:
                    out.append({"no": i, "premise": True, "choice": "A", "confident": True,
                                "reason": "对"})
            return json.dumps(out)
        kept, stats, _ = self._run(reply)
        self.assertEqual(stats["dropped"], 1)
        self.assertEqual(stats["unsure"], 1)
        self.assertEqual(stats["by_kind"]["premise"], 1)
        self.assertEqual(stats["by_kind"]["answer_unsure"], 1)
        self.assertEqual(len(kept), 13)

    def test_one_chunk_failure_keeps_only_that_chunk(self):
        def reply(n):
            if n == 2:
                raise ai_gen.llm.LLMError("超时")
            return json.dumps([{"no": i, "premise": True, "choice": "A", "confident": True,
                                "reason": "对"} for i in list(range(1, 7)) + list(range(13, 15))])
        kept, stats, _ = self._run(reply)
        self.assertEqual(len(kept), 14)
        self.assertEqual(stats["errors"], 6)
        self.assertEqual(stats["by_kind"].get("multi"), None)
        self.assertTrue(any("整批失败" in m for _, m in self.runner.logs))

    def test_deadline_skips_rest_and_marks_unchecked(self):
        def reply(n):
            return json.dumps([{"no": i, "premise": True, "choice": "A", "confident": True,
                                "reason": "对"} for i in range(1, 7)])
        kept, stats, calls = self._run(reply)
        self.assertEqual(len(calls), 3)
        kept2, stats2, calls2 = self._run_with_deadline(reply, time.monotonic() - 1)
        self.assertEqual(len(calls2), 0)
        self.assertEqual(len(kept2), 14)
        self.assertTrue(stats2["halted"])
        self.assertEqual(stats2["by_kind"]["unchecked"], 14)

    def _run_with_deadline(self, reply, deadline):
        calls = []

        def fake_chat(provider, messages, **kwargs):
            calls.append(1)
            return {"text": reply(len(calls)), "prompt_tokens": 1, "completion_tokens": 1}

        with mock.patch.object(ai_gen.llm, "chat", side_effect=fake_chat), \
                mock.patch.object(ai_gen, "FACT_REVIEW_CHUNK", 6):
            kept, stats = self.runner._gen_fact_review_items(
                self.PROVIDER, self.items, "t1", {}, deadline)
        return kept, stats, calls


class _GenRunner(ai_gen.AIGenerationMixin):
    """只跑控制面的最小 runner：不起线程、不碰模型。"""

    def __init__(self):
        self.started = []
        self.logs = []

    def _gen_worker(self, task_id):
        self.started.append(task_id)

    def _gen_get_task(self, task_id):
        return {"task_id": task_id, "status": "pending", "result": {}}

    def _gen_log(self, task_id, result, message, level="info"):
        result.setdefault("logs", []).append({"ts": "now", "level": level, "message": str(message)})


class RetryInPlaceTest(unittest.TestCase):
    """失败/取消的任务原地重跑：同一条记录退回第一个流程，不新开台账。"""

    CREATE = ("CREATE TABLE generation_tasks ("
              "id TEXT PRIMARY KEY,subject_id TEXT NOT NULL,topic_id TEXT NOT NULL,"
              "title_prefix TEXT NOT NULL,context TEXT NOT NULL DEFAULT '',"
              "set_count INTEGER NOT NULL DEFAULT 1,allow_overwrite INTEGER NOT NULL DEFAULT 0,"
              "dry_run INTEGER NOT NULL DEFAULT 0,status TEXT NOT NULL DEFAULT 'pending',"
              "error TEXT,result TEXT NOT NULL DEFAULT '{}',created_at TEXT NOT NULL,"
              "updated_at TEXT NOT NULL,finished_at TEXT)")

    def setUp(self):
        import contextlib
        import sqlite3
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(self.CREATE)
        conn.commit()
        self.conn = conn

        @contextlib.contextmanager
        def fake_with_db():
            yield conn

        patcher = mock.patch.object(ai_gen, "with_db", fake_with_db)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.runner = _GenRunner()

    def _insert(self, task_id, status, result, set_count=2, topic_id="tp1"):
        self.conn.execute(
            "INSERT INTO generation_tasks(id,subject_id,topic_id,title_prefix,context,set_count,"
            "allow_overwrite,dry_run,status,error,result,created_at,updated_at,finished_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, "sub1", topic_id, "", "", set_count, 0, 0, status,
             "批 3 失败：预算用尽" if status == "failed" else None,
             json.dumps(result, ensure_ascii=False),
             "2026-09-13T06:14:25Z", "2026-09-13T06:24:19Z", "2026-09-13T06:24:19Z"))
        self.conn.commit()

    def _row(self, task_id="gen-a"):
        return self.conn.execute("SELECT * FROM generation_tasks WHERE id=?", (task_id,)).fetchone()

    def test_重跑复用同一条记录(self):
        self._insert("gen-a", "failed", {
            "logs": [{"ts": "t", "level": "info", "message": "第 1/2 套开始"}],
            "sets": [{"title": "数学1·多元函数微分学·第4套", "imported": True, "question_count": 20}],
            "batches": [{"batch": 1}], "placeholder": {"set_id": "set-x"}, "retried_to": "gen-old"})
        resp = self.runner._ai_generation_retry("gen-a")
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["task_id"], "gen-a")
        self.assertEqual(resp["remaining_set_count"], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM generation_tasks").fetchone()[0], 1)
        self.assertEqual(self.runner.started, ["gen-a"])
        row = self._row()
        self.assertEqual(row["status"], "pending")
        self.assertIsNone(row["error"])
        self.assertIsNone(row["finished_at"])
        self.assertEqual(row["created_at"], "2026-09-13T06:14:25Z")  # 同一身份，列表位置不变
        result = json.loads(row["result"])
        self.assertEqual(len(result["sets"]), 1)                      # 已导入的套保留
        self.assertEqual(result["batches"], [{"batch": 1}])          # 保留批次台账供续跑续号
        self.assertNotIn("placeholder", result)
        self.assertNotIn("retried_to", result)
        self.assertEqual(result["retry"]["count"], 1)
        self.assertIn("重试", result["logs"][-1]["message"])

    def test_二次重跑累加次数并保留历史(self):
        self._insert("gen-a", "failed", {"logs": [{"message": "第一次"}], "sets": []})
        self.runner._ai_generation_retry("gen-a")
        self.conn.execute("UPDATE generation_tasks SET status='failed' WHERE id='gen-a'")
        self.conn.commit()
        self.runner._ai_generation_retry("gen-a")
        result = json.loads(self._row()["result"])
        self.assertEqual(result["retry"]["count"], 2)
        self.assertEqual(len([l for l in result["logs"] if "重试" in l["message"]]), 2)

    def test_已完成的套数全导入时拒绝(self):
        self._insert("gen-a", "failed", {"sets": [{"imported": True}, {"imported": True}]}, set_count=2)
        code, payload = self.runner._ai_generation_retry("gen-a")
        self.assertEqual((code, payload["error_code"]), (409, "GENERATION_ALREADY_COMPLETE"))

    def test_成功任务不可重跑(self):
        self._insert("gen-a", "completed", {"sets": []})
        code, payload = self.runner._ai_generation_retry("gen-a")
        self.assertEqual((code, payload["error_code"]), (409, "GENERATION_NOT_RETRYABLE"))

    def test_同考点已有进行中任务时拒绝(self):
        self._insert("gen-a", "failed", {"sets": []})
        self._insert("gen-b", "running", {}, topic_id="sub1-topic")
        self.conn.execute("UPDATE generation_tasks SET topic_id='tp1' WHERE id='gen-b'")
        self.conn.commit()
        code, payload = self.runner._ai_generation_retry("gen-a")
        self.assertEqual((code, payload["error_code"]), (409, "GENERATION_IN_PROGRESS"))
        self.assertEqual(self.runner.started, [])
        self.assertEqual(self._row()["status"], "failed")


class BatchBudgetTest(unittest.TestCase):
    """整批失败的根因回归：预算要容得下完整重试，且不得越过任务总时限。"""

    PROVIDER = {"id": "bai", "model": "m", "base_url": "u", "api_key": "k"}

    def test_成员预算容得下两次完整尝试(self):
        # 270s 预算 < 两次 300s 尝试：第一次掐死正在返回的调用，第二次必然超时，整批白烧
        self.assertGreaterEqual(ai_gen.WAVE_MEMBER_BUDGET, 2 * ai_gen.LLM_CALL_WATCHDOG)

    def test_任务时限耗尽时一次调用都不发(self):
        with mock.patch.object(ai_gen.llm, "chat", side_effect=AssertionError("不应再调用模型")):
            with self.assertRaises(RuntimeError) as cm:
                self._runner()._gen_generate_batch(
                    self.PROVIDER, "数学1", "数列", "", [], [], [{}], "t", {},
                    deadline=time.monotonic() - 1)
        self.assertIn("预算", str(cm.exception))

    def _runner(self):
        class R(_GenRunner):
            def _gen_call_llm(self, *a, **kw):  # pragma: no cover - 不该被调用
                raise AssertionError("不应发起模型调用")
        return R()


# 2026-09-25 从线上题库（数学1·行列式·第1套）摘的真实题干：当时的分类结果就是
# 用户投诉"数学题净是背概念"的原始证据，拿它钉住判定口径，改判定必须连带改这里。
MATH_CONCEPT_STEMS = [
    "二阶行列式 $\\begin{vmatrix}a&b\\\\c&d\\end{vmatrix}$ 的正确计算公式是哪个？",
    "若 $A$ 是一个方阵，则符号 $|A|$ 通常表示（）。",
    "三阶行列式 $D$ 按第一行展开时，正确的表达式是哪个？",
    "设 $A$ 为方阵，关于 $A$ 与其转置矩阵的行列式，下列等式正确的是哪个？",
    "设 $A$ 和 $B$ 是同阶方阵，关于乘积矩阵 $AB$ 的行列式，下列关系正确的是哪个？",
    "设 $A$ 为 $n$ 阶方阵，关于 $A$ 与 $|A|$ 的说法正确的是",
    "设 $A$ 为方阵，则转置矩阵的行列式与原矩阵的行列式满足",
    "设 $A$ 与 $B$ 为同阶方阵，则乘积矩阵的行列式满足",
    "一个行列式的某一行乘以 $2$ 后，所得行列式与原行列式 $D$ 的关系是",
    "在行列式中，元素 $a_{ij}$ 的余子式 $M_{ij}$ 是如何得到的",
]
MATH_COMPUTE_STEMS = [
    "设 $A=\\begin{pmatrix}1&2&0\\\\0&3&4\\\\5&6&7\\end{pmatrix}$，则元素 $a_{23}$ 的代数余子式 $A_{23}$ 等于多少？",
    "范德蒙德行列式 $D=\\begin{vmatrix}1&1&1\\\\1&2&4\\\\1&4&16\\end{vmatrix}$ 的值是多少？",
    "计算三阶行列式 $\\begin{vmatrix}1&2&3\\\\0&1&4\\\\2&0&1\\end{vmatrix}$ 的值为（）。",
    "若某行列式第 $i$ 行的元素分别为向量 $u+v$，其余各行不变，且对应行列式分别记为 $D_u$ 和 $D_v$，则原行列式为多少？",
    "若将行列式 $D$ 的一行所有元素同乘常数 $k$，所得新行列式的值为",
    "用克莱姆法则解方程组 $Ax=b$ 时，若 $|A|\\ne 0$，将 $A$ 的第 $i$ 列替换为 $b$ 得 $D_i$，则未知数 $x_i$ 等于",
]
MATH_BARE_STEMS = [
    "若交换行列式中的两行，所得新行列式与原行列式的关系是（）。",
    "若一个行列式的两行成比例，则该行列式的值必然是哪个？",
    "若一个行列式含有一行全为零，则该行列式的值是",
]


class MathComputationRulesTest(unittest.TestCase):
    """数学题必须把概念装进计算里：硬闸门 + 概念题配额 + 提示词三处口径。"""

    def _item(self, stem):
        return {"stem": stem, "options": ["$1$", "$-1$", "$2$", "$-2$"], "correct_index": 0,
                "explanation": "按定义展开算得。", "error_tags": [], "weight_hint": 1, "point": "行列式"}

    def test_纯文字题被硬闸门判死(self):
        for stem in MATH_BARE_STEMS:
            with self.subTest(stem=stem[:18]):
                self.assertTrue(gen.is_math_object_free(stem))
                self.assertTrue(gen.math_gate_errors(self._item(stem)))

    def test_有可算对象的题不判死(self):
        for stem in MATH_CONCEPT_STEMS + MATH_COMPUTE_STEMS:
            with self.subTest(stem=stem[:18]):
                self.assertFalse(gen.is_math_object_free(stem))
                self.assertEqual(gen.math_gate_errors(self._item(stem)), [])

    def test_背诵型问法判概念题(self):
        for stem in MATH_CONCEPT_STEMS:
            with self.subTest(stem=stem[:18]):
                self.assertTrue(gen.is_math_concept(stem))

    def test_计算型问法判计算题(self):
        for stem in MATH_COMPUTE_STEMS:
            with self.subTest(stem=stem[:18]):
                self.assertFalse(gen.is_math_concept(stem))

    def test_概念题超额只留配额内的道数(self):
        items = [self._item(s) for s in MATH_COMPUTE_STEMS] \
            + [self._item(s) for s in MATH_CONCEPT_STEMS]
        kept, dropped = gen.cap_math_concepts(items, limit=2)
        self.assertEqual(len(dropped), len(MATH_CONCEPT_STEMS) - 2)
        # 计算题一道不能少，且保留顺序不变
        self.assertEqual([it["stem"] for it in kept][:len(MATH_COMPUTE_STEMS)], MATH_COMPUTE_STEMS)
        self.assertEqual(sum(1 for it in kept if gen.is_math_concept(it["stem"])), 2)

    def test_全是概念题时也只留两道的空间(self):
        items = [self._item(s) for s in MATH_CONCEPT_STEMS]
        kept, dropped = gen.cap_math_concepts(items, limit=2)
        self.assertEqual(len(kept), 2)
        self.assertEqual(len(dropped), len(MATH_CONCEPT_STEMS) - 2)


class MathPromptWiringTest(unittest.TestCase):
    """提示词接线：数学卷注入计算口径与计算档位，公共科目一律不带这段。"""

    PROVIDER = {"id": "test", "model": "m", "base_url": "u", "api_key": "k"}
    REPLY = json.dumps([{
        "stem": "计算三阶行列式 $\\begin{vmatrix}1&2\\\\3&5\\end{vmatrix}$ 的值",
        "options": ["$-1$", "$1$", "$0$", "$2$"], "correct_index": 0,
        "explanation": "按 $ad-bc$ 算得 $-1$。", "error_tags": [], "weight_hint": 1,
        "point": "二阶行列式",
    }])

    def _prompt(self, subject_name, blocks):
        captured = {}

        def fake_chat(provider, messages, **kwargs):
            captured["messages"] = messages
            return {"text": self.REPLY, "prompt_tokens": 1, "completion_tokens": 1}

        with mock.patch.object(ai_gen.wenzhi, "build_blocks", return_value=blocks), \
                mock.patch.object(ai_gen.llm, "chat", side_effect=fake_chat):
            _ReviewRunner()._gen_call_llm(self.PROVIDER, subject_name, "行列式", "", "", [1],
                                          "t1", {}, difficulty="low")
        return captured["messages"][1]["content"]

    def test_数学卷带命题方式与计算档位(self):
        prompt = self._prompt("线性代数", {"knowledge": "K", "technique": "T",
                                          "math": "## 数学命题方式\n1. 题干必须给出可算对象"})
        self.assertIn("【数学命题方式", prompt)
        self.assertIn("题干必须给出可算对象", prompt)
        self.assertIn("一次代入", prompt)                 # 数学短算档位
        self.assertIn("180秒", prompt)                   # 明确总作答时间边界
        self.assertNotIn("以基础记忆、概念辨析和直接判断为主", prompt)

    def test_数学卷在技能文件缺失时用内置兜底(self):
        prompt = self._prompt("高等数学", {"knowledge": "K", "technique": "T", "math": ""})
        self.assertIn("【数学命题方式", prompt)
        self.assertIn("一步" , prompt)
        self.assertIn("180秒", prompt)

    def test_公共科目不带数学段也不改档位(self):
        prompt = self._prompt("公共基础知识", {"knowledge": "K", "technique": "T",
                                              "math": "不该出现的一段"})
        self.assertNotIn("【数学命题方式", prompt)
        self.assertIn("直接识别一个高频核心知识", prompt)


class MathReviewNoteTest(unittest.TestCase):
    """数学卷的独立复核必须真演算一遍，不再"看着像性质就放行"。"""

    PROVIDER = {"id": "test", "name": "T", "base_url": "http://x", "api_key": "k", "model": "m"}

    def _prompts(self, math_mode):
        calls = []

        def fake_chat(provider, messages, **kwargs):
            calls.append(messages[1]["content"])
            return {"text": "[]", "prompt_tokens": 1, "completion_tokens": 1}

        items = [make_item(i, stem=f"计算行列式 $D_{i}$ 的值是多少？") for i in range(3)]
        with mock.patch.object(ai_gen.llm, "chat", side_effect=fake_chat), \
                mock.patch.object(ai_gen, "FACT_REVIEW_CHUNK", 3):
            _ReviewRunner()._gen_fact_review_items(self.PROVIDER, items, "t1", {},
                                                  math_mode=math_mode)
        return calls

    def test_数学题复核要求短算并估计时限(self):
        prompt = self._prompts(True)[0]
        self.assertIn("数学题必须真算", prompt)
        self.assertIn("180秒", prompt)
        self.assertIn("time_confident", prompt)

    def test_非数学题不注入(self):
        self.assertNotIn("数学题必须真算", self._prompts(False)[0])
