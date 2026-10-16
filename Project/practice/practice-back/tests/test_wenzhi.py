"""文职知识按考点检索：避免考点标题与知识库章节不一致而漏注入。"""
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import wenzhi  # noqa: E402


class TopicKnowledgeRetrievalTest(unittest.TestCase):
    def test_math_topic_aliases_cover_official_topic_names(self):
        expected = {
            "函数、极限和连续": "极限",
            "一元函数微分学": "一元函数微分",
            "一元函数积分学": "一元函数积分",
            "多元函数微分学": "多元函数微分",
            "多元函数积分学": "多元函数积分",
            "向量代数与空间解析几何": "平面方程",
            "行列式": "行列式",
            "矩阵": "矩阵",
            "线性方程组": "线性方程组",
            "矩阵的相似化简": "特征值",
            "二次型": "二次型",
        }
        for topic, alias in expected.items():
            with self.subTest(topic=topic):
                self.assertIn(alias, wenzhi._TOPIC_SYNONYMS[topic])

    def test_math_topic_retrieval_returns_relevant_material(self):
        text = """# 数学知识
## 函数、极限与连续
### 函数
定义域、值域与复合函数。
### 极限
极限计算与等价无穷小。
## 一元函数微分学
### 导数
导数计算与中值定理。
## 一元函数积分学
### 定积分
定积分计算。
"""
        with mock.patch.object(wenzhi, "_read_cached", return_value=text):
            excerpt = wenzhi.knowledge_excerpt("高等数学", "函数、极限和连续", cap=1600)
        self.assertIn("函数、极限与连续", excerpt)
        self.assertIn("极限计算", excerpt)

    def test_no_title_hit_ranks_multiple_relevant_body_lines(self):
        text = """# 资料
这行无关。
随机变量的概率分布决定期望和方差。
线性方程组的系数矩阵秩和增广矩阵秩决定解的情况。
统计量样本均值可用于估计总体参数。
"""
        excerpt = wenzhi._best_section(text, ("线性方程组", "增广矩阵", "系数矩阵秩"), 500)
        self.assertIn("系数矩阵秩", excerpt)
        self.assertNotIn("这行无关", excerpt)


if __name__ == "__main__":
    unittest.main()
