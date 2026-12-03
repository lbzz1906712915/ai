"""规则页后端测试：AGENTS.md 逐条解析与定点改写（只改点中的那一块）。

核心口径（2026-12-03 用户定）：列表一条 = 文件里一个空行分隔的段落；写回只替换那一块，
其余字节原样保留。测试用临时目录顶替 AI 资产根，不碰真文件。
"""
import pathlib
import tempfile
import unittest
from unittest import mock

from guard import config, rules


class RulesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self.patch = mock.patch.object(config, 'AI_ROOT', self.root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self._tmp.cleanup()

    def _write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def test_按空行切段_段内换行属于同一条(self):
        self._write('AGENTS.md', '# 甲\n\n## 乙\n\n一条\n  续行\n\n两条\n\n正文\n')
        data = rules.listing()
        self.assertEqual(data['count'], 3)
        self.assertEqual([r['text'] for r in data['rules']], ['一条\n  续行', '两条', '正文'])
        self.assertEqual(data['rules'][0]['section'], '乙')

    def test_代码块里的空行不断段(self):
        self._write('AGENTS.md', '规则\n```\n甲\n\n乙\n```\n\n下一条\n')
        data = rules.listing()
        self.assertEqual(data['count'], 2)
        self.assertEqual(data['rules'][0]['text'], '规则\n```\n甲\n\n乙\n```')

    def test_未改动的条目写回逐字节相同(self):
        text = '# 甲\n\n一条\n  续行\n\n两条\n'
        path = self._write('AGENTS.md', text)
        for item in rules.listing()['rules']:
            rules.edit(str(path), item['line'], item['hash'], item['text'])
            self.assertEqual(path.read_text(encoding='utf-8'), text)

    def test_删除只去掉那一块_前后原样(self):
        text = '# 甲\n\n一条\n  续行\n\n两条\n\n尾部\n'
        path = self._write('AGENTS.md', text)
        item = rules.listing()['rules'][0]
        payload = rules.remove(str(path), item['line'], item['hash'])
        self.assertTrue(payload['ok'])
        self.assertEqual(path.read_text(encoding='utf-8'), '# 甲\n\n两条\n\n尾部\n')

    def test_哈希过期拒绝写入(self):
        path = self._write('AGENTS.md', '一条\n')
        item = rules.listing()['rules'][0]
        path.write_text('一条（被外部改过）\n', encoding='utf-8')
        payload = rules.edit(str(path), item['line'], item['hash'], '新内容')
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error'], 'stale')
        self.assertEqual(path.read_text(encoding='utf-8'), '一条（被外部改过）\n')

    def test_不允许改资产根之外的文件(self):
        outside = pathlib.Path(self._tmp.name).parent / 'AGENTS.md'
        payload = rules.remove(str(outside), 1, '')
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error'], 'not-allowed')

    def test_只读根目录一份_子项目的_AGENTS_不进清单(self):
        self._write('AGENTS.md', '根上一条\n')
        self._write('Project/demo/AGENTS.md', '子项目一条\n')
        data = rules.listing()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['files'][0]['fileLabel'], 'AI 根')
        nested = self.root / 'Project' / 'demo' / 'AGENTS.md'
        payload = rules.remove(str(nested), 1, '')
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error'], 'not-allowed')

    def test_编辑保留段内换行并去掉首尾空行(self):
        path = self._write('AGENTS.md', '旧\n')
        item = rules.listing()['rules'][0]
        payload = rules.edit(str(path), item['line'], item['hash'], '\n新首行\n续行\n\n')
        self.assertTrue(payload['ok'])
        self.assertEqual(path.read_text(encoding='utf-8'), '新首行\n续行\n')


if __name__ == '__main__':
    unittest.main()
