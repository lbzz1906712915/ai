"""迁移脚本的切块规则：导语不能丢、模板里的 ### 不算小节、泛标题不能撞 ID。"""
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location('claims_migrate', ROOT / 'scripts' / 'claims-migrate.py')
migrate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migrate)


class SplitTests(unittest.TestCase):
    def test_preface_kept(self):
        """首个 ### 之前的导语是正文，不能因为按小节切块就整段丢掉。"""
        body = '导语第一段：这是最重要的判断。\n\n导语第二段。\n\n### 小节甲\n甲正文\n'
        units = migrate.split_units(body)
        texts = [text for _title, text, _level in units]
        self.assertTrue(units[0][0].startswith('导语第一段'))
        self.assertIn('导语第二段。', texts[0] + texts[1])

    def test_heading_in_fence_is_not_section(self):
        body = '格式：\n\n```markdown\n### D-001 · 示例\n- 理由：\n```\n\n### 真小节\n正文\n'
        units = migrate.split_units(body)
        titles = [title for title, _text, _level in units]
        self.assertTrue(any(t.startswith('真小节') for t in titles))
        self.assertEqual(len(units), 3)          # 格式行、模板块、真小节各一条，模板不被 ### 切碎
        self.assertTrue(any('```markdown' in text for _t, text, _l in units))

    def test_generic_heading_gets_body_suffix(self):
        units = migrate.split_units('## 事实\n机器人板块 120 日缩量 0.7。\n')
        self.assertNotEqual(units[0][0], '事实')
        self.assertIn('缩量', units[0][0])

    def test_qualified_heading_keeps_its_parenthetical(self):
        """「事实（2026-11-18 复核；缩量口径＝5/20）」里的口径是正文，不能只留「事实」。"""
        units = migrate.split_units('## 事实（2026-11-18 复核；缩量口径＝5 日均量/20 日均量）\n正文。\n')
        self.assertIn('缩量口径', units[0][0])

    def test_separator_dropped(self):
        units = migrate.split_units('段落甲\n\n---\n\n段落乙\n')
        self.assertEqual(len(units), 2)

    def test_render_unique_ids_in_one_file(self):
        used = set()
        first = migrate.render('同名', '正文甲', 'judgment', '2026-10-01', used=used)
        second = migrate.render('同名', '正文乙', 'judgment', '2026-10-01', used=used)
        tb = migrate.claims.parse_blocks(first + second)
        self.assertEqual(len(tb), 2)
        self.assertNotEqual(tb[0]['id'], tb[1]['id'])

    def test_content_shrink_aborts(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / 'a.md').write_text('---\nname: a\ndescription: x\n---\n\n正文。\n', encoding='utf-8')
            old = migrate.ROOT
            migrate.ROOT = root
            try:
                out = migrate.migrate('a.md')
            finally:
                migrate.ROOT = old
            self.assertFalse(out.get('skipped', '').startswith('content-lost'))


if __name__ == '__main__':
    unittest.main()
