"""golden 快照自身的体检：不连守护，只查「录的清单和契约对不对得上」。

真正的形状比对要打活守护（scripts/golden.py check）。这里守的是另一半：
契约里加了路由却忘了重录、或者录完又把路由删了，快照就会悄悄变成过期地图。
"""
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import golden  # noqa: E402


class GoldenCoverageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.want = {f"{r['face']} {r['path']}" for r in golden.routes()}
        cls.data = json.loads(golden.GOLDEN.read_text(encoding='utf-8'))

    def test_契约里的每条可录路由都进了快照(self):
        missing = sorted(self.want - set(self.data))
        self.assertEqual(missing, [], f'这些路由没进 golden，跑 scripts/golden.py record：{missing}')

    def test_快照里没有契约之外的路由(self):
        stale = sorted(set(self.data) - self.want)
        self.assertEqual(stale, [], f'契约里已没有这些路由，重录一次：{stale}')

    def test_每条记录都带状态与形状(self):
        for key, item in self.data.items():
            with self.subTest(route=key):
                if 'skipped' in item:
                    continue
                self.assertIn(item['status'], (200, 400, 401, 403, 404, 405, 409, 429, 500, 503))
                self.assertIn(item['kind'], ('json', 'text'))
                self.assertIn(item['intent'], ('success', 'error'))
                self.assertIn('shape', item)

    def test_形状里不残留易变键(self):
        """易变键没摘干净的话，快照每录一次都不一样，比对就成了掷骰子。"""

        def walk(node, key=None):
            if isinstance(node, dict):
                for k, v in node.items():
                    self.assertNotIn(k, golden.VOLATILE, f'{key} 下残留易变键 {k}')
                    walk(v, k)
            elif isinstance(node, list):
                for v in node:
                    walk(v, key)

        for route, item in self.data.items():
            with self.subTest(route=route):
                walk(item.get('shape'), route)


class GoldenShapeRulesTest(unittest.TestCase):
    """形状规则本身的自测：闸门要是自己认不出改动，那它不是闸门。"""

    def test_易变键连同子树一起摘掉(self):
        got = golden.strip({'pid': 42, 'ok': True, 'nested': {'at': 'x', 'keep': 1}})
        self.assertEqual(got, {'ok': True, 'nested': {'keep': 1}})

    def test_家目录换成占位符(self):
        got = golden.strip({'path': str(pathlib.Path.home()) + '/AI/x'})
        self.assertEqual(got, {'path': '~/AI/x'})

    def test_数组只留首元素形状(self):
        self.assertEqual(golden.shape([{'a': 1}, {'a': 2, 'b': 3}]), [{'a': 'number'}])
        self.assertEqual(golden.shape([]), [])

    def test_大字典按映射录(self):
        big = {f'session-{i}': {'ok': True} for i in range(golden.MAP_KEYS + 1)}
        self.assertEqual(golden.shape(big), {'*': {'ok': 'bool'}})

    def test_活键名字段按映射录(self):
        node = {'python-8897': {'state': 'ok'}, 'node-18893': {'state': 'busy'}}
        self.assertEqual(golden.shape(node, 'temporary_services'), {'*': {'state': 'string'}})

    def test_普通字典保留键名(self):
        self.assertEqual(golden.shape({'ok': True, 'n': 1}), {'n': 'number', 'ok': 'bool'})

    def test_比对能抓到字段增删与类型变化(self):
        want = {'ok': 'bool', 'data': {'n': 'number'}, 'gone': 'string'}
        got = {'ok': 'string', 'data': {'n': 'number'}, 'new': 'number'}
        reasons = dict(golden.diff(want, got))
        self.assertIn('字段消失', reasons['/gone'])
        self.assertIn('新增字段', reasons['/new'])
        self.assertIn('bool → string', reasons['/ok'])
        self.assertNotIn('/data/n', reasons)


if __name__ == '__main__':
    unittest.main()