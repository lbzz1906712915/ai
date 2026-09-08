"""AI 出题流水线纯函数：归一化 / 闸门 / 配平 / 去重 / 载荷组装。

只测确定性逻辑；LLM 调用与导入链路由 self_check 与真实任务覆盖。
"""
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import generation as gen  # noqa: E402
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
        self.assertEqual(gen.fact_review_verdict(review, 0), ("drop", "主体张冠李戴"))

    def test_verdict_unsure_mismatch_keeps(self):
        review = {"choice": "D", "confident": False, "reason": "记不准"}
        self.assertEqual(gen.fact_review_verdict(review, 0), ("unsure", "记不准"))

    def test_verdict_match_passes_even_unsure(self):
        review = {"choice": "A", "confident": False, "reason": "对"}
        self.assertEqual(gen.fact_review_verdict(review, 0)[0], "pass")

    def test_verdict_none_confident_drops(self):
        review = {"choice": "NONE", "confident": True, "reason": "四项全错"}
        self.assertEqual(gen.fact_review_verdict(review, 2)[0], "drop")
