"""守护侧模型库：只测库的状态变换。

2026-10-04 定案：守护配置的模型清单独立成库——本模块不许读写任何外部应用，
所以这里不起 RPC 桩；上游同样是禁区：清单只由库决定，urllib.request.urlopen
换成报错即可拦住。
2026-10-28：Goose 删除，投影层移除；清单改动只落库，不再产生任何外部文件。
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from guard import config, model_catalog, model_store

_NO_UPSTREAM = mock.patch('urllib.request.urlopen',
                          side_effect=AssertionError('模型清单不许访问供应商上游'))


class ModelsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.db_patch = mock.patch.object(config, 'MODELS_DB_PATH', root / 'models.db')
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        model_store.reset_connection()
        self.addCleanup(model_store.reset_connection)
        model_store.replace_provider('opencode-zen', [
            {'id': 'glm-5.3', 'name': 'glm', 'contextWindow': 524288, 'maxTokens': 131072},
            {'id': 'qwen3.8', 'name': 'Qwen', 'contextWindow': 128000, 'maxTokens': 65536},
        ])

    def _run(self, fn, *args, **kwargs):
        with _NO_UPSTREAM:
            return fn(*args, **kwargs)

    def _models(self, payload):
        return {m['id']: m for p in payload['providers'] if p['id'] == 'opencode-zen'
                for m in p['models']}

    # ---- 读取 ----

    def test_list_reads_the_store_only(self):
        """清单来自库：不打上游，供应商名取内置展示名表。"""
        payload = self._run(model_catalog.list_models)
        self.assertEqual(self._models(payload),
                         {'glm-5.3': {'id': 'glm-5.3', 'name': 'glm', 'enabled': True},
                          'qwen3.8': {'id': 'qwen3.8', 'name': 'Qwen', 'enabled': True}})
        self.assertEqual(payload['providers'][0]['name'], 'OpenCode')
        self.assertTrue(payload['providers'][0]['configured'])

    def test_module_has_no_external_projection_surface_left(self):
        """斩断得彻底：模块里不再有任何外部应用的读写/投影入口。"""
        for name in ('_rpc', '_provider_entries', '_project_harness', '_absorb',
                     '_reconcile', '_seed_if_empty', '_default_selection',
                     '_goose_path', '_goose_document', '_restart_goose',
                     '_project_goose', 'goose_provider_name'):
            self.assertFalse(hasattr(model_catalog, name), f'{name} 还留在模块里')

    def test_provider_name_falls_back_to_built_in_map(self):
        """库里新出现的供应商：展示名用内置表，不依赖任何外部应用。"""
        model_store.upsert_model('deepseek-official', 'deepseek-v4-flash', name='DeepSeek-V4-Flash')
        payload = self._run(model_catalog.list_models)
        names = {p['id']: p['name'] for p in payload['providers']}
        self.assertEqual(names['deepseek-official'], 'DeepSeek')

    # ---- 开关只动库 ----

    def test_disable_and_enable_toggle_the_store_flag(self):
        out = self._run(model_catalog.set_enabled, 'opencode-zen', 'qwen3.8', False)
        self.assertFalse(self._models(out)['qwen3.8']['enabled'])
        self.assertFalse(model_store.get_model('opencode-zen', 'qwen3.8')['enabled'])
        out = self._run(model_catalog.set_enabled, 'opencode-zen', 'qwen3.8', True)
        self.assertTrue(self._models(out)['qwen3.8']['enabled'])

    def test_change_payload_has_no_projection_key(self):
        """回包只有清单本身：投影层移除后不许再冒出 projection 字段。"""
        out = self._run(model_catalog.set_enabled, 'opencode-zen', 'qwen3.8', False)
        self.assertNotIn('projection', out)

    # ---- 增删改与硬线 ----

    def test_upsert_adds_model_with_params(self):
        out = self._run(model_catalog.upsert_model, 'opencode-zen', 'deepseek-v4.1-flash',
                        name='DeepSeek-Flash', context_window=524288, max_tokens=131072)
        self.assertTrue(self._models(out)['deepseek-v4.1-flash']['enabled'])
        stored = model_store.get_model('opencode-zen', 'deepseek-v4.1-flash')
        self.assertEqual((stored['name'], stored['contextWindow'], stored['maxTokens']),
                         ('DeepSeek-Flash', 524288, 131072))

    def test_upsert_for_static_provider_not_in_store_is_allowed(self):
        """静态表里的供应商（如 deepseek-official）库里没有模型也能 upsert：删光后还能加回来。"""
        self._run(model_catalog.upsert_model, 'deepseek-official', 'deepseek-v4',
                  name='DeepSeek V4', context_window=1048576, max_tokens=131072)
        stored = model_store.get_model('deepseek-official', 'deepseek-v4')
        self.assertEqual((stored['name'], stored['contextWindow'], stored['maxTokens']),
                         ('DeepSeek V4', 1048576, 131072))
        # 元衡、b.ai 分组已删除：再按这些 provider 写模型必须被拒，不会被偷偷加回来
        with self.assertRaises(ValueError):
            model_catalog.upsert_model('meta', 'gpt-6.1-sol', name='SOL')
        with self.assertRaises(ValueError):
            model_catalog.upsert_model('bai', 'deepseek-v4.1-flash', name='DeepSeek-Flash')

    def test_upsert_keeps_unspecified_fields_and_rejects_bad_params(self):
        self._run(model_catalog.upsert_model, 'opencode-zen', 'qwen3.8', max_tokens=32768)
        stored = model_store.get_model('opencode-zen', 'qwen3.8')
        self.assertEqual((stored['name'], stored['contextWindow'], stored['maxTokens']),
                         ('Qwen', 128000, 32768))
        for bad in ({'context_window': 0}, {'max_tokens': -1}, {'name': '  '}):
            with self.assertRaises(ValueError):
                self._run(model_catalog.upsert_model, 'opencode-zen', 'qwen3.8', **bad)

    def test_enable_unknown_model_is_rejected(self):
        """库里没有的模型不能靠开关凭空启用：不去上游问，要加就 upsert 带参数加。"""
        with self.assertRaisesRegex(ValueError, '新增模型请用 upsert'):
            self._run(model_catalog.set_enabled, 'opencode-zen', 'gpt-5.6-sol', True)
        self.assertIsNone(model_store.get_model('opencode-zen', 'gpt-5.6-sol'))

    def test_last_enabled_model_cannot_be_disabled(self):
        """每组至少留一个启用模型：关到最后一个就拦住。"""
        self._run(model_catalog.set_enabled, 'opencode-zen', 'qwen3.8', False)
        with self.assertRaisesRegex(ValueError, '至少保留一个'):
            self._run(model_catalog.set_enabled, 'opencode-zen', 'glm-5.3', False)
        self.assertTrue(model_store.get_model('opencode-zen', 'glm-5.3')['enabled'])

    def test_last_enabled_model_cannot_be_removed(self):
        self._run(model_catalog.set_enabled, 'opencode-zen', 'qwen3.8', False)
        with self.assertRaisesRegex(ValueError, '至少保留一个'):
            self._run(model_catalog.remove_model, 'opencode-zen', 'glm-5.3')

    def test_remove_drops_from_store(self):
        """删掉即从清单消失。"""
        out = self._run(model_catalog.remove_model, 'opencode-zen', 'qwen3.8')
        self.assertIsNone(model_store.get_model('opencode-zen', 'qwen3.8'))
        self.assertEqual(sorted(self._models(out)), ['glm-5.3'])
        self.assertEqual(self._run(model_catalog.list_models)['providers'][0]['models'],
                         [{'id': 'glm-5.3', 'name': 'glm', 'enabled': True}])

    def test_unknown_provider_is_rejected(self):
        with self.assertRaisesRegex(ValueError, '未知或未配置的供应商'):
            self._run(model_catalog.set_enabled, 'nope', 'x', True)

    # ---- 内置免费目录：Free 分组（2026-11-08 定案） ----

    def test_free_group_keeps_only_domestic_three_vendors(self):
        """免费目录单独成 Free 组：只收国产三家前缀命中的模型，未知前缀不进组、不猜。"""
        from guard import bridge, opengo_catalog
        fake_bridge = mock.Mock()
        fake_bridge.alive.return_value = True
        fake_snap = {'connected': ['opencode-go', 'opencode'],
                     'providers': [{'id': 'opencode', 'models': [
                         {'id': 'deepseek-v4.1-flash-free', 'name': 'DeepSeek V4.1 Flash Free'},
                         {'id': 'glm-5.3-flash-free', 'name': 'GLM-5.3-Flash Free'},
                         {'id': 'mimo-v2.6-flash-free', 'name': 'MiMo Free'},
                         {'id': 'iceman-free', 'name': 'Iceman Free'},
                         {'id': 'qwen3.8-flash', 'name': 'Qwen3.8 Flash'},
                     ]}]}
        fake_groups = ([{'vendor': 'alibaba', 'name': '阿里 Qwen',
                         'models': [{'id': 'qwen3.8-flash', 'name': 'Qwen3.8 Flash'}]}], '')
        with mock.patch.object(bridge, '_bridge', fake_bridge), \
                mock.patch.object(bridge, 'provider_catalog', return_value=fake_snap), \
                mock.patch.object(opengo_catalog, 'catalog', return_value=fake_groups):
            payload = model_catalog.list_models()
        groups = {p['id']: p for p in payload['providers']}
        free = groups.get('opencode-free')
        self.assertIsNotNone(free)
        self.assertEqual(free['name'], 'Free')
        self.assertEqual(free['group'], 'Free')
        self.assertEqual(free['bridgeProvider'], 'opencode')
        self.assertEqual([m['id'] for m in free['models']],
                         ['deepseek-v4.1-flash-free', 'glm-5.3-flash-free'])
        # 收费同 id（无 -free 后缀）与非国产免费（mimo/iceman）都不进组
        self.assertTrue(all(m['enabled'] for m in free['models']))
        # OpenGo 组照旧在前；不在可见名单里的厂商（2026-11-14 起只剩 deepseek）整组不出
        self.assertNotIn('opengo-alibaba', groups)

    def test_free_group_hidden_when_engine_free_catalog_empty(self):
        """引擎没起来或免费目录为空：Free 组不出，也不报错。"""
        from guard import bridge
        fake_bridge = mock.Mock()
        fake_bridge.alive.return_value = False
        payload = self._run(model_catalog.list_models)
        self.assertNotIn('opencode-free', {p['id'] for p in payload['providers']})
        with mock.patch.object(bridge, '_bridge', fake_bridge):
            payload = model_catalog.list_models()
        self.assertNotIn('opencode-free', {p['id'] for p in payload['providers']})


if __name__ == '__main__':
    unittest.main()
