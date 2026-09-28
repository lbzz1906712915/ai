"""thinking 载荷按「服务商 + 模型」决定：bai 不能按服务商一刀切。

钉住 2026-09-25 实测：bai/GLM 传 disabled 会 400（只能显式 enabled）；
bai/qwen3.8-flash 支持 disabled，强制 enabled 会让出题一批 5 题烧到 265–539s
（reasoning token 挤爆 max_tokens），撞墙钟重试后把整套任务的 30 分钟预算烧光。
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import llm  # noqa: E402


def provider(pid, model):
    return {"id": pid, "model": model, "base_url": "u", "api_key": "k"}


class ThinkingPayloadTest(unittest.TestCase):
    def test_bai_glm_must_stay_enabled(self):
        # GLM 关思考直接 400，必须替它显式 enabled
        self.assertEqual(llm._thinking_payload(provider("bai", "glm-5.3-flash"), "disabled"),
                         {"type": "enabled"})
        self.assertEqual(llm._thinking_payload(provider("bai", "GLM-5.3"), "disabled"),
                         {"type": "enabled"})

    def test_bai_qwen_honours_disabled(self):
        # 一刀切 enabled 的旧写法会把这道题变成 400→重试→超预算
        self.assertEqual(llm._thinking_payload(provider("bai", "qwen3.8-flash"), "disabled"),
                         {"type": "disabled"})

    def test_bai_explicit_enabled_still_sent(self):
        self.assertEqual(llm._thinking_payload(provider("bai", "qwen3.8-flash"), "enabled"),
                         {"type": "enabled"})

    def test_deepseek_forces_disabled(self):
        self.assertEqual(llm._thinking_payload(provider("deepseek", "deepseek-v4-flash"), "enabled"),
                         {"type": "disabled"})

    def test_other_providers_omit_field_when_disabled(self):
        self.assertIsNone(llm._thinking_payload(provider("tokenhub", "glm-5.3"), "disabled"))
        self.assertEqual(llm._thinking_payload(provider("tokenhub", "glm-5.3"), "enabled"),
                         {"type": "enabled"})


if __name__ == "__main__":
    unittest.main()
