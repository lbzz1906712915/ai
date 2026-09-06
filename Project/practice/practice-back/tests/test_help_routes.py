"""接口自述表测试：HELP_ROUTES 与 AI_API.md 不能各说一套。

路由表是调用方唯一的机器可读入口，文档是给人看的补充；
两边对不上时，这里会指出具体是哪条路由缺说明。
"""
import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore.handler import HELP_ROUTES  # noqa: E402

DOC = pathlib.Path(__file__).resolve().parents[1] / "docs" / "AI_API.md"
METHODS = {"GET", "POST", "PUT", "DELETE"}
MUST_ADVERTISE = [
    ("GET", "/help"), ("GET", "/health"), ("GET", "/plot/function"),
    ("POST", "/ai/question-sets/validate"), ("POST", "/ai/question-sets/import"),
    ("POST", "/ai/question-plans/validate"),
]


class RouteTableShapeTest(unittest.TestCase):
    def test_entries_are_three_non_empty_strings(self):
        for entry in HELP_ROUTES:
            with self.subTest(entry=str(entry)):
                self.assertIsInstance(entry, tuple)
                self.assertEqual(len(entry), 3)
                self.assertTrue(all(isinstance(part, str) and part.strip() for part in entry))

    def test_methods_are_known_verbs(self):
        for method, path, _ in HELP_ROUTES:
            with self.subTest(path=path):
                self.assertIn(method, METHODS)

    def test_paths_start_with_slash_and_have_balanced_placeholders(self):
        for _, path, _ in HELP_ROUTES:
            with self.subTest(path=path):
                self.assertTrue(path.startswith("/"), path)
                self.assertEqual(path.count("{"), path.count("}"), path)
                self.assertNotIn("//", path, path)

    def test_no_duplicate_route(self):
        seen = [(m, p) for m, p, _ in HELP_ROUTES]
        dupes = {item for item in seen if seen.count(item) > 1}
        self.assertFalse(dupes, f"路由表重复：{sorted(dupes)}")

    def test_purpose_reads_like_human_language(self):
        for _, path, purpose in HELP_ROUTES:
            with self.subTest(path=path):
                self.assertGreaterEqual(len(purpose), 4, "自述太短，调用方看不懂")
                self.assertNotIn("TODO", purpose)


class RouteCoverageTest(unittest.TestCase):
    def test_key_routes_are_advertised(self):
        advertised = {(m, p) for m, p, _ in HELP_ROUTES}
        for required in MUST_ADVERTISE:
            self.assertIn(required, advertised, f"自述表缺少关键路由 {required[0]} {required[1]}")

    def test_every_route_is_documented_in_ai_api(self):
        doc = DOC.read_text(encoding="utf-8")
        # 文档里路径可能写成 /subjects/{id} 或带前缀的完整形式，统一去掉占位符再比对。
        haystack = re.sub(r"\{[^}]*\}", "", doc)
        missing = []
        for _, path, _ in HELP_ROUTES:
            if re.sub(r"\{[^}]*\}", "", path) not in haystack:
                missing.append(path)
        self.assertFalse(missing, f"AI_API.md 缺说明的路由：{missing}")


if __name__ == "__main__":
    unittest.main()
