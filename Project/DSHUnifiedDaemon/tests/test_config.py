"""config 配置测试：默认值与 DSH_* 环境变量覆盖。"""
import importlib
import os
import tempfile
import unittest
from unittest import mock

import unified_daemon.config as config


class ConfigDefaultsTest(unittest.TestCase):
    def test_defaults_match_this_machine(self):
        self.assertEqual(config.CONTROL_PORT, 8888)
        self.assertEqual(config.CONTROL_HOST, '0.0.0.0')
        self.assertEqual(config.TMP_MAX_AGE_DAYS, 7)
        self.assertEqual(config.HARNESS_TUNNEL_PORT, 10585)
        # 四个受管服务槽位齐全
        for sid in ('practice', 'harness', 'tool-service', 'tunnel'):
            self.assertIn(sid, config.FIXED_SERVICES)
        # 控制别名都映射到真实服务 id
        for alias, target in config.CONTROL_IDS.items():
            self.assertIn(target, config.FIXED_SERVICES)

    def test_env_override(self):
        with mock.patch.dict(os.environ, {'DSH_TMP_DIR': '/tmp/custom-tmp', 'DSH_CONTROL_PORT': '9999'}):
            mod = importlib.reload(config)
            self.assertEqual(str(mod.TMP_DIR), '/tmp/custom-tmp')
            self.assertEqual(mod.CONTROL_PORT, 9999)
        # 恢复后回落默认值
        mod = importlib.reload(config)
        self.assertEqual(mod.CONTROL_PORT, 8888)


if __name__ == '__main__':
    unittest.main()
