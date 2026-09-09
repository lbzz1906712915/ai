"""control 控制面测试：/help 结构（路由与 /openapi 契约一致）。"""
import unittest

from unified_daemon import config, control


class ControlHelpTest(unittest.TestCase):
    def test_help_structure(self):
        help_data = control.control_help()
        self.assertTrue(help_data['ok'])
        self.assertEqual(help_data['service'], config.GATEWAY_NAME)
        self.assertEqual(help_data['version'], config.GATEWAY_VERSION)
        # 路由数量随契约新增自动同步（openapi.yaml 管理 path 当前 16 条），
        # 具体路径一致性由下一条断言与 scripts/validate-contract.py 锁定。
        self.assertEqual(len(help_data['routes']), 16)
        self.assertEqual(len(help_data['services']), len(config.FIXED_SERVICES))
        self.assertIn('边界', help_data['conventions'])
        # 文件浏览必须出现在自述里：外部只能靠 /help 发现它
        routes = {r['path'] for r in help_data['routes']}
        self.assertIn('/api/v1/files', routes)
        self.assertIn('/api/v1/files/content', routes)
        # 改名与删除同样要在自述里可见，外部只能靠 /help 发现它们
        self.assertIn('/api/v1/files/rename', routes)
        self.assertIn('/api/v1/files/delete', routes)
        # 统一身份：faces 必须同时列出管理面与工具面
        self.assertEqual({f['id'] for f in help_data['faces']}, {'management', 'tools'})

    def test_help_matches_openapi_paths(self):
        try:
            import pathlib
            import yaml as _yaml
        except ImportError:
            self.skipTest('环境无 yaml 库，跳过契约一致性校验')
        project_root = pathlib.Path(__file__).resolve().parents[1]
        spec = _yaml.safe_load((project_root / 'openapi.yaml').read_text(encoding='utf-8'))
        api_paths = set(spec['paths'].keys())
        help_paths = {r['path'] for r in control.control_help()['routes']}
        # openapi 用 {id}/{operation} 占位，help 返回的就是该路径；应完全一致
        self.assertEqual(api_paths, help_paths)

    def test_service_control_ids_present(self):
        help_data = control.control_help()
        for service in help_data['services']:
            self.assertTrue(service['control_ids'], f"{service['id']} 缺少控制别名")


if __name__ == '__main__':
    unittest.main()
