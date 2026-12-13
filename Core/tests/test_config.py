"""config 配置测试：默认值与 GUARD_* 环境变量覆盖。"""
import importlib
import os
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


class ManagedServicesTest(unittest.TestCase):
    def test_service_order_and_logs_dir(self):
        order = [sid for sid, meta in config.FIXED_SERVICES.items() if not meta.get('alias_of')]
        self.assertEqual(order, ['tunnel', 'bridge', 'websearch', 'opencode-serve', 'mcp-hub'])
        self.assertEqual(config.LOGS, config.STATE_DIR / 'logs')
        self.assertTrue(config.LOGS.is_dir())


if __name__ == '__main__':
    unittest.main()
