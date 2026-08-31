"""tools 工具面测试：插件预设根可沙箱化 + 插件形状告警。"""
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from unified_daemon import config, tools


class PresetRootSandboxTest(unittest.TestCase):
    def test_env_moves_preset_root(self):
        """DSH_PRESET_ROOT 必须决定预设根，演练实例才不会写线上预设。"""
        probe = ('import os; os.environ["DSH_PRESET_ROOT"] = "/tmp/dsh-drill-root"; '
                 'import sys; sys.path.insert(0, os.getcwd()); '
                 'from unified_daemon import config; print(config.PRESET_ROOT)')
        project = pathlib.Path(tools.__file__).resolve().parent.parent
        out = subprocess.run([sys.executable, '-c', probe], capture_output=True, text=True, cwd=str(project))
        self.assertEqual(out.stdout.strip(), '/tmp/dsh-drill-root', out.stderr[-300:])

    def test_persist_writes_only_into_given_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            preset = root / 'ai-agent'
            preset.mkdir()
            (preset / 'agent.cordis.yml').write_text('plugins:\n', encoding='utf-8')
            with mock.patch.object(tools, 'PRESETS_ROOT', root):
                payload = tools.persist_plugin({'toolId': 'drill-case',
                                                'source': 'export function apply(ctx) {}\n'})
            self.assertTrue(payload['created'])
            self.assertTrue((preset / 'drill-case.mjs').exists())
            self.assertIn('drill-case', (preset / 'agent.cordis.yml').read_text(encoding='utf-8'))
            # 线上预设绝不能被演练产物污染
            self.assertFalse((config.PRESET_ROOT / 'ai-agent' / 'drill-case.mjs').exists())


class PluginShapeWarningTest(unittest.TestCase):
    def test_missing_apply_export_warns(self):
        warnings = tools.plugin_shape_warnings('export const x=1\n')
        self.assertEqual(len(warnings), 1)
        item = warnings[0]
        # Envelope 约定 warnings[] 条目恒为 {code, message} 对象，不得是裸字符串
        self.assertIsInstance(item, dict)
        self.assertEqual(item['code'], 'PLUGIN_MISSING_APPLY')
        self.assertIn('apply', item['message'])

    def test_accepted_shapes_are_silent(self):
        for source in ('export function apply(ctx) {}',
                       'export async function apply(ctx) {}',
                       'export const apply = (ctx) => {}',
                       'export { apply } from "./inner.mjs"',
                       'export default { apply() {} }'):
            self.assertEqual(tools.plugin_shape_warnings(source), [], source)

    def test_empty_source_is_silent_because_persist_rejects_it(self):
        self.assertEqual(tools.plugin_shape_warnings(None), [])
        with self.assertRaises(tools.ToolError):
            tools.persist_plugin({'toolId': 'x', 'source': '   '})


class EnvelopeShapeTest(unittest.TestCase):
    """契约一致性：Envelope 保留键不得被上游 payload 覆盖（schema 里是 const "1.1"）。"""

    def test_payload_cannot_override_reserved_fields(self):
        body = tools.envelope('market.quote', 'rid-1', {
            'schemaVersion': '2.0', 'fetchedAt': '2020-01-01T00:00:00+08:00', 'ok': False, 'price': 1})
        self.assertEqual(body['schemaVersion'], tools.SCHEMA_VERSION)
        self.assertIs(body['ok'], True)
        self.assertTrue(body['fetchedAt'].endswith('Z'), 'fetchedAt 必须是 now_iso() 的 UTC 口径')
        self.assertEqual(body['data']['schemaVersion'], '2.0', '上游原值仍需在 data 里可取')
        self.assertEqual(body['price'], 1, '非保留键照常平铺到顶层')

    def test_warnings_entries_are_objects_with_code_and_message(self):
        for item in tools.plugin_shape_warnings('export const x=1\n'):
            self.assertIsInstance(item, dict)
            self.assertTrue({'code', 'message'} <= set(item))


if __name__ == '__main__':
    unittest.main()
