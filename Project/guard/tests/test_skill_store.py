"""技能库 CRUD（skill_store）：按名寻址、frontmatter 校验、删除兜底、输出不泄露路径。"""
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from guard import skill_store, tools

GOOD = '---\nname: "demo-skill"\ndescription: "演示技能"\n---\n\n# demo\n正文。\n'


def _skill_md(root, name, text=GOOD):
    d = pathlib.Path(root) / name
    d.mkdir(parents=True, exist_ok=True)
    (d / 'SKILL.md').write_text(text, encoding='utf-8')
    return d


class SkillStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_list_empty_and_skips_non_skills(self):
        self.assertEqual(skill_store.list_skills(self.root), {'count': 0, 'skills': []})
        _skill_md(self.root, 'demo-skill')
        (self.root / 'not-a-skill').mkdir()          # 无 SKILL.md 的目录不算技能
        _up = self.root / '_upstream'
        _skill_md(_up, 'inner')                       # 下划线前缀整棵跳过
        out = skill_store.list_skills(self.root)
        self.assertEqual([s['name'] for s in out['skills']], ['demo-skill'])
        self.assertEqual(out['skills'][0]['description'], '演示技能')

    def test_set_create_update_get_roundtrip(self):
        res = skill_store.set_skill('demo-skill', GOOD, self.root)
        self.assertTrue(res['created'])
        doc = skill_store.get_skill('demo-skill', self.root)
        self.assertEqual(doc['content'], GOOD)
        self.assertEqual(doc['files'], [])
        res2 = skill_store.set_skill('demo-skill', GOOD + '追加\n', self.root)
        self.assertFalse(res2['created'])
        self.assertEqual(skill_store.get_skill('demo-skill', self.root)['content'], GOOD + '追加\n')

    def test_get_lists_relative_extras_only(self):
        d = _skill_md(self.root, 'demo-skill')
        (d / 'references').mkdir()
        (d / 'references' / 'a.md').write_text('x', encoding='utf-8')
        doc = skill_store.get_skill('demo-skill', self.root)
        self.assertEqual(doc['files'], ['references/a.md'])
        self.assertNotIn(str(self.root), json.dumps(doc, ensure_ascii=False))

    def test_set_rejects_bad_content(self):
        cases = [
            ('正文无 frontmatter', 'demo-skill', '# 只有正文\n'),
            ('缺 description', 'demo-skill', '---\nname: demo-skill\n---\n正文\n'),
            ('name 与寻址名不一致', 'demo-skill', '---\nname: other\ndescription: d\n---\n正文\n'),
            ('空内容', 'demo-skill', '   '),
            ('超长', 'demo-skill', GOOD + 'x' * (256 * 1024)),
        ]
        for label, name, content in cases:
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    skill_store.set_skill(name, content, self.root)
        self.assertEqual(skill_store.list_skills(self.root)['count'], 0)

    def test_name_validation_rejects_traversal(self):
        for bad in ('../evil', 'a/b', '', 'Demo', '中文', '.' * 2):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    skill_store.get_skill(bad, self.root)
                with self.assertRaises(ValueError):
                    skill_store.set_skill(bad, GOOD, self.root)
                with self.assertRaises(ValueError):
                    skill_store.delete_skill(bad, bad, self.root)

    def test_delete_requires_confirm_and_removes_dir(self):
        d = _skill_md(self.root, 'demo-skill')
        (d / 'extra.txt').write_text('x', encoding='utf-8')
        with self.assertRaises(ValueError):
            skill_store.delete_skill('demo-skill', 'wrong', self.root)
        self.assertTrue(d.is_dir())
        res = skill_store.delete_skill('demo-skill', 'demo-skill', self.root)
        self.assertEqual(res['files'], 2)
        self.assertFalse(d.exists())
        with self.assertRaises(FileNotFoundError):
            skill_store.delete_skill('demo-skill', 'demo-skill', self.root)

    def test_outputs_never_leak_storage_location(self):
        skill_store.set_skill('demo-skill', GOOD, self.root)
        blobs = [json.dumps(skill_store.list_skills(self.root), ensure_ascii=False),
                 json.dumps(skill_store.get_skill('demo-skill', self.root), ensure_ascii=False)]
        for blob in blobs:
            self.assertNotIn(str(self.root), blob)
            self.assertNotIn('/Users/', blob)

    def test_dispatch_routes(self):
        q = {}
        op, payload, _ = tools.dispatch('GET', '/v1/skill', q, {})
        self.assertEqual(op, 'skill.list')
        with self.assertRaises(tools.ToolError) as ctx:
            tools.dispatch('GET', '/v1/skill/missing-skill', q, {})
        self.assertEqual(ctx.exception.code, 'NOT_FOUND')

    def test_capabilities_registered(self):
        caps = {c['id']: c for c in tools.capabilities()}
        self.assertEqual(set(k for k in caps if k.startswith('skill.')),
                         {'skill.list', 'skill.get', 'skill.set', 'skill.delete'})
        self.assertEqual([caps[k]['mcpTool'] for k in
                          ('skill.list', 'skill.get', 'skill.set', 'skill.delete')],
                         ['guard_skill_list', 'guard_skill_get', 'guard_skill_set', 'guard_skill_delete'])
        self.assertTrue(caps['skill.list']['readOnly'] and caps['skill.get']['readOnly'])
        self.assertTrue(caps['skill.set']['sideEffects'] and caps['skill.delete']['sideEffects'])
        # 工具描述不得泄露存储位置
        for cap in (c for c in caps.values() if c['id'].startswith('skill.')):
            text = cap['summary'] + json.dumps(cap['schema'], ensure_ascii=False)
            self.assertNotIn('AI/skill', text)
            self.assertNotIn('SKILL_DIR', text)


if __name__ == '__main__':
    unittest.main()
