"""Practice 出题调用无论调用方参数如何都必须开启模型思考。"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import llm  # noqa: E402


def provider(pid, model):
    return {"id": pid, "model": model, "base_url": "u", "api_key": "k"}


class ThinkingPayloadTest(unittest.TestCase):
    def test_all_supported_providers_force_thinking_enabled(self):
        cases = [
            ("bai", "glm-5.3-flash"),
            ("bai", "qwen3.8-flash"),
            ("bai", "deepseek-v4.1-flash"),
            ("deepseek", "deepseek-v4-flash"),
            ("tokenhub", "other-model"),
            ("meta", "gpt-5.6-luna"),
            ("unknown", "model"),
        ]
        for pid, model in cases:
            with self.subTest(provider=pid, model=model):
                self.assertEqual(llm._thinking_payload(provider(pid, model), "disabled"),
                                 {"type": "enabled"})

    def test_tokenhub_glm_uses_reasoning_effort(self):
        # TokenHub glm-5.3 的 enabled 对象会 400；reasoning_effort 才能启用思考。
        self.assertEqual(llm._thinking_payload(provider("tokenhub", "glm-5.3"), "disabled"),
                         {"reasoning_effort": "low"})

    def test_explicit_disabled_cannot_turn_thinking_off(self):
        self.assertEqual(llm._thinking_payload(provider("bai", "qwen3.8-flash"), "disabled"),
                         {"type": "enabled"})
        self.assertEqual(llm._thinking_payload(provider("deepseek", "deepseek-v4-flash"), "disabled"),
                         {"type": "enabled"})


if __name__ == "__main__":
    unittest.main()
