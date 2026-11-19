"""config 配置测试：默认值与 GUARD_* 环境变量覆盖。"""
import importlib
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import guard.config as config


class ConfigDefaultsTest(unittest.TestCase):
    def test_defaults_match_this_machine(self):
        self.assertEqual(config.CONTROL_PORT, 8888)
        self.assertEqual(config.CONTROL_HOST, '0.0.0.0')
        # 临时目录保留 1 个自然日：每天清掉隔夜及更早的中间产物
        self.assertEqual(config.TMP_MAX_AGE_DAYS, 1)
        self.assertEqual(config.TUNNEL_LOG_PORT, 10585)
        # 受管服务与内置服务槽位齐全（Harness 槽位随 macOS 应用卸载已删除）
        for sid in config.MANAGED_SERVICES + config.BUILTIN_SERVICES:
            self.assertIn(sid, config.FIXED_SERVICES)
        # 控制别名都映射到真实服务 id
        for alias, target in config.CONTROL_IDS.items():
            self.assertIn(target, config.FIXED_SERVICES)

    def test_env_override(self):
        with mock.patch.dict(os.environ, {'GUARD_TMP_DIR': '/tmp/custom-tmp', 'GUARD_CONTROL_PORT': '9999'}):
            mod = importlib.reload(config)
            self.assertEqual(str(mod.TMP_DIR), '/tmp/custom-tmp')
            self.assertEqual(mod.CONTROL_PORT, 9999)
        # 恢复后回落默认值
        mod = importlib.reload(config)
        self.assertEqual(mod.CONTROL_PORT, 8888)


class ServiceDeclarationTest(unittest.TestCase):
    """被管项目的内部布局由它自己的 service.json 声明，守护不写死对方路径。"""

    def _reload_with_root(self, root):
        with mock.patch.dict(os.environ, {'GUARD_PRACTICE_ROOT': str(root)}):
            return importlib.reload(config)

    def test_command_follows_declaration(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / 'bin' / 'run.py').parent.mkdir(parents=True)
            (root / 'bin' / 'run.py').write_text('', encoding='utf-8')
            (root / 'service.json').write_text(json.dumps({
                'interpreter': '/usr/bin/env', 'entry': 'bin/run.py',
                'runtime_dir': 'var', 'logs_dir': 'var/log', 'health_path': '/ping',
            }), encoding='utf-8')
            mod = self._reload_with_root(root)
            try:
                self.assertEqual(mod.COMMANDS['practice'], ['/usr/bin/env', str(root / 'bin' / 'run.py')])
                self.assertEqual(mod.RUNTIME, root / 'var')
                self.assertEqual(mod.LOGS, root / 'var' / 'log')
                self.assertEqual(mod.FIXED_SERVICES['practice']['health_path'], '/ping')
                self.assertTrue(mod.LOGS.is_dir(), '声明的日志目录应被自动建出')
            finally:
                importlib.reload(config)

    def test_missing_declaration_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            mod = self._reload_with_root(pathlib.Path(d))
            try:
                self.assertEqual(mod.COMMANDS['practice'][1],
                                 str(pathlib.Path(d) / 'runtime' / 'practice_backend.py'))
                self.assertEqual(mod.COMMANDS['practice'][0], mod.PYTHON_BIN)
                self.assertEqual(mod.FIXED_SERVICES['practice']['health_path'], '/api/v1/health')
            finally:
                importlib.reload(config)

    def test_broken_declaration_does_not_break_startup(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / 'service.json').write_text('{ 这不是合法 JSON', encoding='utf-8')
            mod = self._reload_with_root(root)
            try:
                self.assertEqual(mod.COMMANDS['practice'][0], mod.PYTHON_BIN)
            finally:
                importlib.reload(config)

    def test_alias_service_does_not_take_a_display_row(self):
        """同一进程的兼容别名（practice-front）不进展示顺序；服务清单不出现重复行。"""
        aliases = {sid: meta['alias_of'] for sid, meta in config.FIXED_SERVICES.items()
                   if meta.get('alias_of')}
        self.assertEqual(aliases, {'practice-front': 'practice'})
        order = [sid for sid, meta in config.FIXED_SERVICES.items() if not meta.get('alias_of')]
        self.assertNotIn('practice-front', order)
        # 6 个托管/外部服务 + 无线设备保活（常驻能力型，2026-11-13 用户定从定时任务挪进服务）
        self.assertEqual(order, ['practice', 'tunnel', 'bridge', 'websearch',
                                 'android-keepalive', 'opencode-serve', 'mcp-hub'])
        self.assertIn('practice-front', config.FIXED_SERVICES, '别名槽位仍保留给旧调用方')

    def test_practice_declaration_matches_reality(self):
        """真相：practice 声明的入口必须真的存在，否则守护会拉空。"""
        self.assertTrue(config.PRACTICE_ROOT.is_dir(), f'practice 项目根缺失：{config.PRACTICE_ROOT}')
        entry = config.PRACTICE_ROOT / config.PRACTICE_DECL['entry']
        self.assertTrue(entry.is_file(), f'声明的入口不存在：{entry}')
        self.assertEqual(config.COMMANDS['practice'][1], str(entry))


if __name__ == '__main__':
    unittest.main()
